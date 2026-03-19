from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


def get_database_url() -> str:
    """
    Возвращает строку подключения к БД.

    По умолчанию используется SQLite-файл в каталоге data,
    но при наличии переменной окружения DATABASE_URL
    используется она (для переключения на внешнюю БД).
    """
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return env_url

    # ЯВНЫЙ ПРИМЕР ПЕРЕКЛЮЧЕНИЯ НА ВНЕШНЮЮ БД :
    # Например, чтобы всегда использовать PostgreSQL, можно раскомментировать строку ниже
    # и закомментировать блок с SQLite.
    #
    # return "postgresql+psycopg2://parser:parser@localhost:5432/parser"

    data_dir = BASE_DIR / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{data_dir / 'parser.db'}"


def get_input_excel_path() -> Path:
    """
    Путь к входному .xlsx с ИНН.

    По умолчанию использует файл input.xlsx в корне проекта.
    """
    env_path = os.getenv("INPUT_XLSX_PATH")
    return Path(env_path) if env_path else BASE_DIR / "input.xlsx"


def get_log_path() -> Path:
    """
    Путь к лог-файлу.
    """
    logs_dir = BASE_DIR / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    return logs_dir / "parser.log"

