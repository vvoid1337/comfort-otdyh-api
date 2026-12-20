-- Схема БД «КомфортОтдых» (SQLite 3, PRAGMA foreign_keys = ON)
-- Для переноса на PostgreSQL:
--   INTEGER PRIMARY KEY AUTOINCREMENT -> SERIAL / IDENTITY
--   INTEGER (0/1)                     -> BOOLEAN
--   TEXT (ISO-8601)                   -> DATE / TIMESTAMPTZ
--   datetime('now')                   -> CURRENT_TIMESTAMP

PRAGMA foreign_keys = ON;

-- 1. Страны
CREATE TABLE IF NOT EXISTS countries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL UNIQUE,
    iso_code        TEXT    NOT NULL UNIQUE
                            CHECK (length(iso_code) = 2 AND iso_code = upper(iso_code)),
    region          TEXT    NOT NULL,
    visa_required   INTEGER NOT NULL DEFAULT 0
                            CHECK (visa_required IN (0, 1)),
    currency        TEXT    NOT NULL
                            CHECK (length(currency) = 3 AND currency = upper(currency)),
    description     TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_countries_region ON countries(region);
CREATE INDEX IF NOT EXISTS idx_countries_visa ON countries(visa_required);

-- 2. Клиенты
CREATE TABLE IF NOT EXISTS clients (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name       TEXT    NOT NULL CHECK (length(trim(full_name)) >= 2),
    phone           TEXT    NOT NULL CHECK (length(trim(phone)) >= 6),
    email           TEXT    NOT NULL UNIQUE CHECK (instr(email, '@') > 1),
    passport_number TEXT    NOT NULL UNIQUE CHECK (length(trim(passport_number)) >= 5),
    birth_date      TEXT,
    notes           TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_clients_full_name ON clients(full_name);
CREATE INDEX IF NOT EXISTS idx_clients_phone ON clients(phone);

-- 3. Туры (N:1 к countries)
CREATE TABLE IF NOT EXISTS tours (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    title           TEXT    NOT NULL CHECK (length(trim(title)) >= 3),
    country_id      INTEGER NOT NULL,
    city            TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    start_date      TEXT    NOT NULL,
    end_date        TEXT    NOT NULL,
    duration_days   INTEGER NOT NULL CHECK (duration_days >= 1),
    price           NUMERIC(12, 2) NOT NULL CHECK (price > 0),
    total_seats     INTEGER NOT NULL CHECK (total_seats >= 1),
    available_seats INTEGER NOT NULL CHECK (available_seats >= 0),
    status          TEXT    NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'sold_out', 'archived')),
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    CHECK (end_date >= start_date),
    CHECK (available_seats <= total_seats),
    FOREIGN KEY (country_id) REFERENCES countries(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_tours_country_id ON tours(country_id);
CREATE INDEX IF NOT EXISTS idx_tours_status ON tours(status);
CREATE INDEX IF NOT EXISTS idx_tours_price ON tours(price);
CREATE INDEX IF NOT EXISTS idx_tours_dates ON tours(start_date, end_date);

-- 4. Бронирования (связь клиент <-> тур)
-- Пересчёт available_seats, статуса тура и total_price идёт в транзакции BEGIN IMMEDIATE в коде API
CREATE TABLE IF NOT EXISTS bookings (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id       INTEGER NOT NULL,
    tour_id         INTEGER NOT NULL,
    travelers_count INTEGER NOT NULL CHECK (travelers_count >= 1),
    total_price     NUMERIC(12, 2) NOT NULL CHECK (total_price >= 0),
    status          TEXT    NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending', 'confirmed', 'cancelled')),
    notes           TEXT    NOT NULL DEFAULT '',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (client_id) REFERENCES clients(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT,
    FOREIGN KEY (tour_id) REFERENCES tours(id)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_bookings_client_id ON bookings(client_id);
CREATE INDEX IF NOT EXISTS idx_bookings_tour_id ON bookings(tour_id);
CREATE INDEX IF NOT EXISTS idx_bookings_status ON bookings(status);
CREATE INDEX IF NOT EXISTS idx_bookings_created_at ON bookings(created_at);

-- Сводка по турам для выборок
CREATE VIEW IF NOT EXISTS v_tour_summary AS
SELECT
    t.id,
    t.title,
    c.name AS country_name,
    c.iso_code AS country_iso_code,
    t.city,
    t.start_date,
    t.end_date,
    t.duration_days,
    t.price,
    t.total_seats,
    t.available_seats,
    (t.total_seats - t.available_seats) AS reserved_seats,
    t.status
FROM tours t
JOIN countries c ON c.id = t.country_id;
