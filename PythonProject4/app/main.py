from __future__ import annotations

import logging

from .db import init_db
from .fedresurs_service import process_fedresurs_to_db
from .kad_service import process_kad_to_db
from .logging_config import configure_logging


def main() -> None:
    """
    Точка входа приложения.

    Последовательно выполняет:
    1) парсинг Федресурс по списку ИНН (Задача №1);
    2) парсинг kad.arbitr.ru по найденным делам (Задача №2).
    """
    configure_logging()
    logger = logging.getLogger(__name__)

    logger.info("Инициализация БД")
    init_db()

    logger.info("Запуск обработки Федресурс (Задача №1)")
    process_fedresurs_to_db()

    logger.info("Запуск обработки kad.arbitr.ru (Задача №2)")
    process_kad_to_db()

    logger.info("Работа завершена")


if __name__ == "__main__":
    main()

