from __future__ import annotations

import logging
from datetime import datetime, date
from pathlib import Path
from time import sleep
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
from requests import Response

from .config import get_input_excel_path
from .db import get_session
from .models import InnBankruptcy


logger = logging.getLogger(__name__)


FEDRESURS_BASE_URL = "https://fedresurs.ru"


def _read_inn_list() -> List[str]:
    """
    Читает ИНН из входного .xlsx файла.

    Файл по умолчанию: input.xlsx в корне проекта,
    но может быть переопределён переменной окружения INPUT_XLSX_PATH.
    """
    excel_path: Path = get_input_excel_path()
    df = pd.read_excel(excel_path)
    if "inn" not in df.columns:
        raise ValueError("В входном файле ожидается колонка 'inn'")
    return df["inn"].astype(str).tolist()


def _with_retries(request_func, max_attempts: int = 3, base_delay: float = 1.0) -> Optional[Response]:
    """
    Выполняет HTTP-запрос с повторными попытками и экспоненциальной задержкой.
    """
    attempt = 0
    while attempt < max_attempts:
        attempt += 1
        try:
            response: Response = request_func()
            if response.status_code >= 500:
                raise requests.RequestException(f"Server error: {response.status_code}")
            return response
        except requests.RequestException as exc:
            delay = base_delay * (2 ** (attempt - 1))
            logger.warning("Ошибка сети (%s), попытка %s/%s, пауза %.1f c", exc, attempt, max_attempts, delay)
            sleep(delay)
    logger.error("Не удалось выполнить запрос после %s попыток", max_attempts)
    return None


def _extract_case_info(bankruptcy_data: Dict[str, Any]) -> List[Tuple[str, Optional[date]]]:
    """
    Извлекает список (номер дела, последняя дата) из структуры банкротства.

    Для даты используется максимальное значение по всем полям с подстрокой 'date'.
    Если даты не найдены, возвращается None.
    """
    cases: List[Tuple[str, Optional[date]]] = []

    legal_cases = bankruptcy_data.get("legalCases") or []
    for case in legal_cases:
        number = case.get("number")
        if not number:
            continue

        collected_dates: List[date] = []

        def _collect_dates(obj: Any) -> None:
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if "date" in key.lower() and isinstance(value, str):
                        try:
                            parsed = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
                            collected_dates.append(parsed)
                        except Exception:
                            continue
                    else:
                        _collect_dates(value)
            elif isinstance(obj, list):
                for item in obj:
                    _collect_dates(item)

        _collect_dates(case)
        last_date = max(collected_dates) if collected_dates else None
        cases.append((number, last_date))

    return cases


def process_fedresurs_to_db() -> None:
    """
    Основной пайплайн для Задачи №1:
    - читает ИНН из Excel;
    - получает данные о банкротстве с сайта https://fedresurs.ru/;
    - извлекает номер дела и последнюю дату;
    - сохраняет результат в БД (таблица InnBankruptcy).
    """
    headers = {
        "sec-ch-ua-platform": '"Windows"',
        "Cache-Control": "no-cache",
        "Referer": FEDRESURS_BASE_URL + "/",
        "Pragma": "no-cache",
        "sec-ch-ua": '"Not(A:Brand";v="8", "Chromium";v="144", "YaBrowser";v="26.3", "Yowser";v="2.5"',
        "sec-ch-ua-mobile": "?0",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/144.0.0.0 YaBrowser/26.3.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
    }

    session = requests.Session()
    session.headers.update(headers)

    logger.info("Инициализация сессии Федресурс")
    _with_retries(lambda: session.get(FEDRESURS_BASE_URL + "/", timeout=30))

    inn_list = _read_inn_list()
    logger.info("Всего ИНН к обработке: %s", len(inn_list))

    with get_session() as db:
        for idx, inn in enumerate(inn_list, start=1):
            logger.info("ИНН %s/%s: %s", idx, len(inn_list), inn)

            all_data: Dict[str, Any] = {
                "inn": inn,
                "search_results": {},
                "bankruptcy_data": {},
                "guid": None,
                "person_type": None,
            }

            # Поиск как физлицо
            resp_persons = _with_retries(
                lambda: session.get(
                    FEDRESURS_BASE_URL + "/backend/persons/fast",
                    params={"searchString": inn},
                    timeout=30,
                )
            )
            if resp_persons and resp_persons.status_code == 200:
                data_persons = resp_persons.json()
                all_data["search_results"]["persons"] = data_persons
                page_data = data_persons.get("pageData") or []
                if page_data:
                    all_data["guid"] = page_data[0].get("guid")
                    all_data["person_type"] = "person"

            # Поиск как юрлицо
            resp_companies = _with_retries(
                lambda: session.get(
                    FEDRESURS_BASE_URL + "/backend/companies/fast",
                    params={"searchString": inn},
                    timeout=30,
                )
            )
            if resp_companies and resp_companies.status_code == 200:
                data_companies = resp_companies.json()
                all_data["search_results"]["companies"] = data_companies
                page_data = data_companies.get("pageData") or []
                if not all_data["guid"] and page_data:
                    all_data["guid"] = page_data[0].get("guid")
                    all_data["person_type"] = "company"

            if not all_data["guid"]:
                logger.warning("GUID для ИНН %s не найден, пропуск", inn)
                continue

            if all_data["person_type"] == "person":
                bankruptcy_url = f"{FEDRESURS_BASE_URL}/backend/persons/{all_data['guid']}/bankruptcy"
            else:
                bankruptcy_url = f"{FEDRESURS_BASE_URL}/backend/companies/{all_data['guid']}/bankruptcy"

            resp_bankruptcy = _with_retries(lambda: session.get(bankruptcy_url, timeout=30))
            if not resp_bankruptcy or resp_bankruptcy.status_code != 200:
                logger.error("Ошибка получения данных о банкротстве по ИНН %s", inn)
                continue

            bankruptcy_data = resp_bankruptcy.json()
            all_data["bankruptcy_data"] = bankruptcy_data

            cases = _extract_case_info(bankruptcy_data)
            if not cases:
                logger.warning("По ИНН %s дела о банкротстве не найдены", inn)
                continue

            for case_number, last_date in cases:
                existing = (
                    db.query(InnBankruptcy)
                    .filter(
                        InnBankruptcy.inn == inn,
                        InnBankruptcy.case_number == case_number,
                    )
                    .order_by(InnBankruptcy.parsed_at.desc())
                    .first()
                )

                if existing and existing.last_date == last_date:
                    logger.info(
                        "Запись для ИНН %s, дела %s уже существует с той же датой, пропуск",
                        inn,
                        case_number,
                    )
                    continue

                record = InnBankruptcy(
                    inn=inn,
                    case_number=case_number,
                    last_date=last_date,
                )
                db.add(record)
                logger.info(
                    "Сохранено дело по ИНН %s: номер %s, последняя дата %s",
                    inn,
                    case_number,
                    last_date,
                )

            # Ограничение нагрузки: небольшая пауза между ИНН
            sleep(2)

