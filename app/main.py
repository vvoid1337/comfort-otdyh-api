from __future__ import annotations

import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.database import BASE_DIR, create_connection, init_db
from app.routers import bookings, clients, countries, stats, tours

logger = logging.getLogger("comfort_otdyh")
STATIC_DIR = BASE_DIR / "static"

TAGS_METADATA = [
    {
        "name": "Аналитика",
        "description": "Сводные показатели бизнеса (KPI), выручка, ближайшие вылеты и популярные страны.",
    },
    {
        "name": "Страны",
        "description": "Справочник направлений: CRUD-операции, поиск, фильтр по визовому режиму и список туров страны.",
    },
    {
        "name": "Клиенты",
        "description": "Клиентская база: учёт контактов и паспортов, поиск и просмотр истории бронирований.",
    },
    {
        "name": "Туры",
        "description": "Каталог туров: гибкая фильтрация по стране, цене, датам и статусу, контроль вместимости.",
    },
    {
        "name": "Бронирования",
        "description": "Оформление и сопровождение заявок с атомарным резервированием и возвратом мест.",
    },
    {
        "name": "Система",
        "description": "Служебные маршруты проверки работоспособности сервиса.",
    },
]

DESCRIPTION = """
REST API и админ-панель туристической компании «КомфортОтдых».

- `countries` - справочник стран, регионы, визовый режим, валюта.
- `clients` - клиентская база, уникальные email и паспорт, история броней.
- `tours` - каталог туров с фильтрами по стране, цене, датам и статусу.
- `bookings` - бронирования с пересчётом стоимости, резервом и возвратом мест.
- `stats` - сводная статистика для дашборда.

Веб-интерфейс доступен по адресу `/`.
""".strip()


# при старте поднимаем схему и демо-данные, если БД ещё пуста
@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db(seed_if_empty=True)
    yield


app = FastAPI(
    title="КомфортОтдых API",
    description=DESCRIPTION,
    version="1.0.0",
    openapi_tags=TAGS_METADATA,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(sqlite3.IntegrityError)
async def sqlite_integrity_handler(_: Request, exc: sqlite3.IntegrityError) -> JSONResponse:
    logger.warning("SQLite integrity error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": "Нарушено ограничение целостности базы данных (дубликат или связанная запись)."},
    )


@app.exception_handler(sqlite3.OperationalError)
async def sqlite_operational_handler(_: Request, exc: sqlite3.OperationalError) -> JSONResponse:
    logger.error("SQLite operational error: %s", exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Ошибка обращения к базе данных. Повторите попытку позже."},
    )


API_PREFIX = "/api/v1"
app.include_router(stats.router, prefix=API_PREFIX)
app.include_router(countries.router, prefix=API_PREFIX)
app.include_router(clients.router, prefix=API_PREFIX)
app.include_router(tours.router, prefix=API_PREFIX)
app.include_router(bookings.router, prefix=API_PREFIX)


# проверка, что API и SQLite отвечают
@app.get(f"{API_PREFIX}/health", tags=["Система"], summary="Проверка состояния сервиса")
def health_check() -> dict:
    conn = create_connection()
    try:
        conn.execute("SELECT 1").fetchone()
    finally:
        conn.close()
    return {
        "status": "ok",
        "service": "КомфортОтдых API",
        "version": "1.0.0",
        "database": "ok",
    }


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# главная страница встроенной админки
@app.get("/", include_in_schema=False)
def serve_admin_ui():
    index_file: Path = STATIC_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "Веб-интерфейс администратора не найден."},
        )
    return FileResponse(str(index_file), media_type="text/html; charset=utf-8")
