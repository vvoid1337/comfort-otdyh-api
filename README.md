# КомфортОтдых API

Бэкенд и простая админка для учёта работы турагентства «КомфортОтдых»: страны, клиенты, туры и бронирования. Написано на FastAPI, Pydantic v2 и SQLite. Фронт админки на обычных HTML/CSS/JS без сборщиков и CDN.

## Запуск

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
```

После запуска:
- Админка: `http://127.0.0.1:8002/`
- Swagger UI: `http://127.0.0.1:8002/docs`
- ReDoc: `http://127.0.0.1:8002/redoc`
- Healthcheck: `http://127.0.0.1:8002/api/v1/health`

БД SQLite (`data/comfort_otdyh.db`) создаётся сама при первом старте и заполняется тестовыми данными из `seed.sql` (8 стран, 10 клиентов, 12 туров, 10 броней).

## База данных

Схема в `schema.sql` приведена к 3НФ, в начале файла есть короткие заметки, что поменять для переноса на PostgreSQL. Внешние ключи включены (`PRAGMA foreign_keys = ON`).

Четыре таблицы:
- `countries` — страны (`name`, уникальный `iso_code`, регион, визовый режим `0/1`, валюта).
- `clients` — клиенты (ФИО, телефон, уникальные `email` и `passport_number`, дата рождения).
- `tours` — туры со ссылкой на `countries.id` (`ON DELETE RESTRICT`), даты, длительность, цена, всего мест, свободные места, статус (`active`, `sold_out`, `archived`).
- `bookings` — брони со ссылками на клиента и тур (`ON DELETE RESTRICT`), число туристов, итоговая цена, статус (`pending`, `confirmed`, `cancelled`).

Удалить страну, клиента или тур нельзя, пока на них есть связанные записи (вернётся `409`).

## API (`/api/v1`)

| Метод | Путь | Что делает |
| --- | --- | --- |
| `GET` | `/health` | Проверка работы сервера и SQLite |
| `GET` | `/stats` | Выручка, активные туры, средний чек, ближайшие вылеты, топ стран |
| `GET / POST` | `/countries` | Список стран с фильтрами и добавление (`409` на дубликат, `422` на неверный ISO) |
| `GET / PUT / DELETE` | `/countries/{id}` | Чтение, обновление, удаление страны |
| `GET` | `/countries/{id}/tours` | Туры по стране |
| `GET / POST` | `/clients` | Список клиентов с поиском и создание |
| `GET / PUT / DELETE` | `/clients/{id}` | Чтение, обновление, удаление клиента |
| `GET` | `/clients/{id}/bookings` | Брони клиента |
| `GET / POST` | `/tours` | Каталог с фильтрами (страна, цены, даты, статус, поиск, сортировка) и создание |
| `GET / PUT / DELETE` | `/tours/{id}` | Чтение, обновление (с пересчётом мест и `active`/`sold_out`), удаление |
| `GET / POST` | `/bookings` | Список броней и оформление (в транзакции списываются места и считается сумма) |
| `GET / PUT / DELETE` | `/bookings/{id}` | Чтение, изменение с пересчётом мест, удаление с возвратом мест |
| `POST` | `/bookings/{id}/confirm` | Перевести бронь из `pending` в `confirmed` |
| `POST` | `/bookings/{id}/cancel` | Отменить бронь и вернуть места в тур |

Пример запроса:

```bash
curl "http://127.0.0.1:8002/api/v1/tours?status=active&max_price=150000&sort_by=price&order=asc"

curl -X POST http://127.0.0.1:8002/api/v1/bookings \
  -H "Content-Type: application/json" \
  -d '{"client_id":1,"tour_id":1,"travelers_count":2,"status":"confirmed","notes":"Оплата картой"}'
```

## Файлы

- `schema.sql`, `seed.sql` — схема и стартовые данные
- `app/main.py`, `app/database.py`, `app/schemas.py` — приложение FastAPI, подключение к SQLite и Pydantic-схемы
- `app/routers/` — `countries.py`, `clients.py`, `tours.py`, `bookings.py`, `stats.py`
- `static/` — админка (`index.html`, `styles.css`, `app.js`)
- `tests/verify_api.py` — проверка API

## Проверка

```bash
python tests/verify_api.py
```

Скрипт копирует базу во временную папку и прогоняет CRUD, транзакции по местам, коды `404`/`409`/`422`, фильтры и статику. Основную `data/comfort_otdyh.db` не трогает.
