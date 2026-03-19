from __future__ import annotations

import logging
from datetime import datetime, date
from time import sleep
from typing import List, Tuple

from selenium import webdriver
from selenium.common.exceptions import WebDriverException, TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from .db import get_session
from .models import InnBankruptcy, CaseDocument


logger = logging.getLogger(__name__)


def _init_driver() -> webdriver.Chrome:
    """
    Инициализация Selenium WebDriver для работы с https://kad.arbitr.ru/.
    """
    chrome_options = Options()
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=chrome_options)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver


def _parse_case_last_document(driver: webdriver.Chrome, case_number: str) -> Tuple[date | None, str | None, bool]:
    """
    Для одного номера дела получает последнюю дату документа,
    наименование документа и признак наличия подписи на вкладке
    «Электронное дело» на сайте https://kad.arbitr.ru/.
    """
    wait = WebDriverWait(driver, 15)

    driver.get("https://kad.arbitr.ru")
    sleep(2)

    input_field = wait.until(
        EC.presence_of_element_located((By.CSS_SELECTOR, "input[placeholder*='например']"))
    )
    input_field.clear()
    input_field.send_keys(case_number)

    search_button = wait.until(
        EC.element_to_be_clickable((By.XPATH, "//button[contains(text(), 'Найти')]"))
    )
    driver.execute_script("arguments[0].click();", search_button)
    sleep(2)

    case_link = wait.until(
        EC.element_to_be_clickable((By.XPATH, f"//a[contains(text(), '{case_number}')]"))
    )
    driver.execute_script("arguments[0].click();", case_link)
    sleep(2)

    driver.switch_to.window(driver.window_handles[-1])
    sleep(2)

    electron_case_button = wait.until(
        EC.element_to_be_clickable((By.XPATH, "//div[contains(text(), 'Электронное дело')]"))
    )
    driver.execute_script("arguments[0].click();", electron_case_button)
    sleep(3)

    doc_items = driver.find_elements(By.CSS_SELECTOR, "li.b-case-chrono-ed-item")
    if not doc_items:
        return None, None, False

    last_doc_date: date | None = None
    last_doc_title: str | None = None
    last_doc_signed: bool = False

    for item in doc_items:
        try:
            date_elem = item.find_element(By.CSS_SELECTOR, "p.b-case-chrono-ed-item-date")
            raw_date = date_elem.text.strip()
            parsed_date = None
            try:
                parsed_date = datetime.strptime(raw_date, "%d.%m.%Y").date()
            except Exception:
                parsed_date = None

            link_elem = item.find_element(By.CSS_SELECTOR, "a.b-case-chrono-ed-item-link")
            full_title = link_elem.text.strip()
            has_signature = "[Подписано]" in full_title
            title_clean = full_title.replace("[Подписано]", "").strip()

            if parsed_date is None:
                continue

            if last_doc_date is None or parsed_date > last_doc_date:
                last_doc_date = parsed_date
                last_doc_title = title_clean
                last_doc_signed = has_signature
        except Exception:
            continue

    if len(driver.window_handles) > 1:
        driver.close()
        driver.switch_to.window(driver.window_handles[0])

    return last_doc_date, last_doc_title, last_doc_signed


def process_kad_to_db() -> None:
    """
    Основной пайплайн для Задачи №2:
    - берёт дела о банкротстве из таблицы InnBankruptcy;
    - для каждого дела получает последнюю дату и наименование документа
      на сайте https://kad.arbitr.ru/;
    - сохраняет результат в таблицу CaseDocument.

    Для простой "докачки" обрабатываются только те дела, по которым
    ещё нет записей в CaseDocument.
    """
    with get_session() as db:
        pending_cases: List[InnBankruptcy] = (
            db.query(InnBankruptcy)
            .outerjoin(CaseDocument, CaseDocument.inn_bankruptcy_id == InnBankruptcy.id)
            .filter(CaseDocument.id.is_(None))
            .all()
        )

    if not pending_cases:
        logger.info("Для обработки kad.arbitr.ru дел не найдено (все уже обработаны)")
        return

    logger.info("Дел для обработки на kad.arbitr.ru: %s", len(pending_cases))

    driver: webdriver.Chrome | None = None
    try:
        driver = _init_driver()

        for idx, case_entry in enumerate(pending_cases, start=1):
            case_number = case_entry.case_number
            logger.info("Дело %s/%s: %s", idx, len(pending_cases), case_number)

            try:
                last_date, title, has_signature = _parse_case_last_document(driver, case_number)
            except (WebDriverException, TimeoutException) as exc:
                logger.warning("Ошибка Selenium при обработке дела %s: %s", case_number, exc)
                sleep(3)
                continue

            if last_date is None or title is None:
                logger.warning("Не удалось получить данные по делу %s", case_number)
                sleep(2)
                continue

            with get_session() as db:
                record = CaseDocument(
                    inn_bankruptcy_id=case_entry.id,
                    case_number=case_number,
                    document_date=last_date,
                    document_title=title,
                    has_signature=has_signature,
                )
                db.add(record)
                logger.info(
                    "Сохранён документ по делу %s: дата %s, наименование '%s', подпись=%s",
                    case_number,
                    last_date,
                    title,
                    has_signature,
                )

            # Ограничение нагрузки
            sleep(2)
    finally:
        if driver is not None:
            driver.quit()
            logger.info("Браузер закрыт")

