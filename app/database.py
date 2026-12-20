from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "comfort_otdyh.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"
SEED_PATH = BASE_DIR / "seed.sql"


# путь к файлу БД, можно переопределить через COMFORT_OTDYH_DB_PATH (нужно тестам)
def get_db_path() -> Path:
    env_path = os.getenv("COMFORT_OTDYH_DB_PATH")
    if env_path:
        return Path(env_path).resolve()
    return DEFAULT_DB_PATH


# соединение с foreign_keys, WAL и lower_ru() для поиска по кириллице без учёта регистра
def create_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target_path = db_path or get_db_path()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(target_path),
        timeout=15.0,
        check_same_thread=False,
        isolation_level=None,  # Явное управление транзакциями (BEGIN / COMMIT / ROLLBACK)
    )
    conn.row_factory = sqlite3.Row
    conn.create_function("lower_ru", 1, lambda value: value.lower() if isinstance(value, str) else value)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


# применяем schema.sql и заполняем seed.sql, если таблицы пустые
def init_db(db_path: Path | None = None, seed_if_empty: bool = True) -> None:
    target_path = db_path or get_db_path()
    conn = create_connection(target_path)
    try:
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        conn.executescript(schema_sql)
        conn.execute("PRAGMA foreign_keys = ON;")

        if seed_if_empty:
            countries_count = conn.execute("SELECT COUNT(*) FROM countries").fetchone()[0]
            clients_count = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]
            tours_count = conn.execute("SELECT COUNT(*) FROM tours").fetchone()[0]
            bookings_count = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
            if countries_count == 0 and clients_count == 0 and tours_count == 0 and bookings_count == 0:
                seed_sql = SEED_PATH.read_text(encoding="utf-8")
                conn.executescript(seed_sql)
                conn.execute("PRAGMA foreign_keys = ON;")
    finally:
        conn.close()


# выдача соединения SQLite на время запроса
def get_db() -> Iterator[sqlite3.Connection]:
    conn = create_connection()
    try:
        yield conn
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row | None) -> dict | None:
    if row is None:
        return None
    return dict(row)


def rows_to_list(rows: list[sqlite3.Row]) -> list[dict]:
    return [dict(r) for r in rows]
