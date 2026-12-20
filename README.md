# КомфортОтдых (БД, REST API и админ-панель)

Система для учёта работы туристической компании «КомфортОтдых»: страны, клиенты, туры и бронирования. Стек: FastAPI, Pydantic v2, SQLite. Админ-панель написана на чистом HTML/CSS/JS без CDN и сборщиков.

## Структура

```text
comfort-otdyh-api/
├── schema.sql               # Схема БД (3НФ, SQLite + заметки по PostgreSQL)
├── seed.sql                 # Тестовые данные (8 стран, 10 клиентов, 12 туров, 10 броней)
├── requirements.txt         # Зависимости Python
├── README.md
├── data/
│   └── comfort_otdyh.db     # БД SQLite (создаётся и заполняется при старте)
├── app/
│   ├── main.py              # Приложение FastAPI, CORS, раздача статики
│   ├── database.py          # Подключение SQLite (PRAGMA foreign_keys = ON), инициализация
│   ├── schemas.py           # Pydantic-схемы и валидация
│   └── routers/
│       ├── countries.py     # CRUD и фильтрация стран
│       ├── clients.py       # CRUD клиентов и история броней
│       ├── tours.py         # CRUD туров, фильтры, сортировка, остаток мест
│       ├── bookings.py      # Бронирования с транзакционным резервом/возвратом мест
│       └── stats.py         # Сводная статистика для дашборда
├── static/
│   ├── index.html           # Админ-панель
│   ├── styles.css
│   └── app.js
└── tests/
    └── verify_api.py        # Автопроверка сценариев API
```

## Запуск

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload
```

Адреса после запуска:
- Админ-панель: `http://127.0.0.1:8002/`
- Swagger UI: `http://127.0.0.1:8002/docs`
- ReDoc: `http://127.0.0.1:8002/redoc`
- OpenAPI JSON: `http://127.0.0.1:8002/openapi.json`
- Health-check: `http://127.0.0.1:8002/api/v1/health`

## База данных (3НФ)

Схема лежит в [schema.sql](schema.sql). В шапке файла перечислены замены типов для переноса на PostgreSQL.

```mermaid
erDiagram
    COUNTRIES ||--o{ TOURS : "принимает"
    CLIENTS ||--o{ BOOKINGS : "оформляет"
    TOURS ||--o{ BOOKINGS : "включает"

    COUNTRIES {
        int id PK
        text name UK "Название страны"
        text iso_code UK "ISO 3166-1 alpha-2"
        text region "Регион"
        int visa_required "0/1"
        text currency "ISO 4217 (3 буквы)"
        text description "Описание"
        text created_at "Дата создания"
    }

    CLIENTS {
        int id PK
        text full_name "ФИО"
        text phone "Телефон"
        text email UK "Email"
        text passport_number UK "Паспорт"
        text birth_date "Дата рождения"
        text notes "Примечания"
        text created_at "Дата создания"
    }

    TOURS {
        int id PK
        text title "Название тура"
        int country_id FK "countries.id"
        text city "Город / курорт"
        text description "Описание"
        text start_date "Дата начала"
        text end_date "Дата окончания (>= start_date)"
        int duration_days "Длительность (>= 1)"
        numeric price "Цена за 1 туриста (> 0)"
        int total_seats "Всего мест (>= 1)"
        int available_seats "Свободных мест (0..total_seats)"
        text status "active | sold_out | archived"
        text created_at "Дата создания"
    }

    BOOKINGS {
        int id PK
        int client_id FK "clients.id"
        int tour_id FK "tours.id"
        int travelers_count "Число туристов (>= 1)"
        numeric total_price "Итоговая стоимость"
        text status "pending | confirmed | cancelled"
        text notes "Комментарий"
        text created_at "Дата создания"
    }
```

Ключевые ограничения:
- `countries`: `name UNIQUE`, `iso_code UNIQUE`, проверка длины `iso_code` (2) и `currency` (3), `visa_required IN (0, 1)`.
- `clients`: `email UNIQUE`, `passport_number UNIQUE`, базовая проверка формата email и длины полей.
- `tours`: `FK country_id -> countries(id) ON DELETE RESTRICT`, `end_date >= start_date`, `available_seats <= total_seats`, `price > 0`.
- `bookings`: `FK` на `clients` и `tours` с `ON DELETE RESTRICT`, `travelers_count >= 1`, статус из `('pending','confirmed','cancelled')`.

## Эндпоинты (`/api/v1`)

| Метод | Путь | Описание |
| --- | --- | --- |
| `GET` | `/health` | Проверка сервиса и SQLite |
| `GET` | `/stats` | Выручка, активные туры, средний чек, ближайшие вылеты, топ стран |
| `GET` | `/countries` | Список стран (`search`, `region`, `visa_required`, `page`, `limit`) |
| `GET` | `/countries/{id}` | Страна по id |
| `GET` | `/countries/{id}/tours` | Туры страны |
| `POST` | `/countries` | Создать страну (`409` при дубликате, `422` при кривом ISO) |
| `PUT` | `/countries/{id}` | Обновить страну |
| `DELETE` | `/countries/{id}` | Удалить страну (`409`, если есть туры) |
| `GET` | `/clients` | Список клиентов (`search`, `page`, `limit`) |
| `GET` | `/clients/{id}` | Клиент по id |
| `GET` | `/clients/{id}/bookings` | Бронирования клиента |
| `POST` | `/clients` | Создать клиента (`409` при дубликате email/паспорта) |
| `PUT` | `/clients/{id}` | Обновить клиента |
| `DELETE` | `/clients/{id}` | Удалить клиента (`409`, если есть брони) |
| `GET` | `/tours` | Каталог (`country_id`, `min_price`, `max_price`, `date_from`, `date_to`, `status`, `search`, `sort_by`, `order`, `page`, `limit`) |
| `GET` | `/tours/{id}` | Тур с данными страны |
| `POST` | `/tours` | Создать тур (считает `duration_days`, ставит `available_seats = total_seats`) |
| `PUT` | `/tours/{id}` | Обновить тур (пересчитывает остаток мест и `active <-> sold_out`) |
| `DELETE` | `/tours/{id}` | Удалить тур (`409`, если есть брони) |
| `GET` | `/bookings` | Список броней (`client_id`, `tour_id`, `status`, `search`, `page`, `limit`) |
| `GET` | `/bookings/{id}` | Бронь с данными клиента и тура |
| `POST` | `/bookings` | Оформить бронь (транзакционно списывает места и считает `total_price`) |
| `PUT` | `/bookings/{id}` | Изменить бронь (пересчитывает места и стоимость) |
| `POST` | `/bookings/{id}/confirm` | Перевести `pending -> confirmed` |
| `POST` | `/bookings/{id}/cancel` | Отменить и вернуть места (`sold_out -> active`) |
| `DELETE` | `/bookings/{id}` | Удалить (если не отменена, возвращает места в тур) |

## Примеры `curl`

```bash
curl http://127.0.0.1:8002/api/v1/stats
curl "http://127.0.0.1:8002/api/v1/countries?visa_required=false"
curl "http://127.0.0.1:8002/api/v1/tours?status=active&max_price=150000&sort_by=price&order=asc"

curl -X POST http://127.0.0.1:8002/api/v1/bookings \
  -H "Content-Type: application/json" \
  -d '{"client_id":1,"tour_id":1,"travelers_count":2,"status":"confirmed","notes":"Оплата картой"}'
```

## Тесты

```bash
python tests/verify_api.py
```

Скрипт копирует БД во временную папку, поднимает тестовый сервер на свободном порту и проверяет CRUD, транзакции по местам, коды `404`/`409`/`422`, фильтры, пагинацию и раздачу статики. Рабочую `data/comfort_otdyh.db` не трогает.
