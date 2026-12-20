from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends

from app.database import get_db, rows_to_list
from app.schemas import StatsResponse

router = APIRouter(prefix="/stats", tags=["Аналитика"])


# сводка для дашборда: счётчики, выручка, ближайшие вылеты и топ стран
@router.get(
    "",
    response_model=StatsResponse,
    summary="Получить сводные показатели компании",
    description="Возвращает KPI для панели администратора: количество сущностей, выручку по подтверждённым бронированиям, средний чек тура, ближайшие вылеты и топ направлений.",
)
def get_stats(conn: sqlite3.Connection = Depends(get_db)) -> dict:
    countries_count = conn.execute("SELECT COUNT(*) FROM countries").fetchone()[0]
    clients_count = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]

    tour_row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END), 0) AS active,
            COALESCE(SUM(CASE WHEN status = 'sold_out' THEN 1 ELSE 0 END), 0) AS sold_out,
            COALESCE(SUM(CASE WHEN status = 'archived' THEN 1 ELSE 0 END), 0) AS archived,
            COALESCE(AVG(price), 0) AS avg_price,
            COALESCE(SUM(CASE WHEN status = 'active' THEN available_seats ELSE 0 END), 0) AS total_available_seats
        FROM tours
        """
    ).fetchone()

    booking_row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END), 0) AS confirmed,
            COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END), 0) AS cancelled,
            COALESCE(SUM(CASE WHEN status = 'confirmed' THEN total_price ELSE 0 END), 0) AS revenue_confirmed,
            COALESCE(SUM(CASE WHEN status = 'pending' THEN total_price ELSE 0 END), 0) AS revenue_pending,
            COALESCE(SUM(CASE WHEN status = 'confirmed' THEN travelers_count ELSE 0 END), 0) AS travelers_confirmed
        FROM bookings
        """
    ).fetchone()

    upcoming_rows = conn.execute(
        """
        SELECT
            t.id,
            t.title,
            c.name AS country_name,
            c.iso_code AS country_iso_code,
            t.city,
            t.start_date,
            t.end_date,
            t.price,
            t.available_seats,
            t.total_seats,
            t.status
        FROM tours t
        JOIN countries c ON c.id = t.country_id
        WHERE t.status IN ('active', 'sold_out') AND t.start_date >= date('now')
        ORDER BY t.start_date ASC
        LIMIT 5
        """
    ).fetchall()

    top_country_rows = conn.execute(
        """
        SELECT
            c.id,
            c.name,
            c.iso_code,
            COUNT(DISTINCT t.id) AS tours_count,
            COUNT(DISTINCT b.id) AS bookings_count,
            COALESCE(SUM(CASE WHEN b.status = 'confirmed' THEN b.total_price ELSE 0 END), 0) AS confirmed_revenue
        FROM countries c
        LEFT JOIN tours t ON t.country_id = c.id
        LEFT JOIN bookings b ON b.tour_id = t.id
        GROUP BY c.id, c.name, c.iso_code
        ORDER BY confirmed_revenue DESC, bookings_count DESC, tours_count DESC, c.name ASC
        LIMIT 6
        """
    ).fetchall()

    upcoming_tours = []
    for item in rows_to_list(upcoming_rows):
        item["price"] = float(item["price"])
        upcoming_tours.append(item)

    top_countries = []
    for item in rows_to_list(top_country_rows):
        item["confirmed_revenue"] = round(float(item["confirmed_revenue"]), 2)
        top_countries.append(item)

    return {
        "totals": {
            "countries": countries_count,
            "clients": clients_count,
            "tours": tour_row["total"],
            "active_tours": tour_row["active"],
            "sold_out_tours": tour_row["sold_out"],
            "archived_tours": tour_row["archived"],
            "bookings": booking_row["total"],
            "confirmed_bookings": booking_row["confirmed"],
            "pending_bookings": booking_row["pending"],
            "cancelled_bookings": booking_row["cancelled"],
        },
        "revenue_confirmed": round(float(booking_row["revenue_confirmed"]), 2),
        "revenue_pending": round(float(booking_row["revenue_pending"]), 2),
        "average_tour_price": round(float(tour_row["avg_price"]), 2),
        "total_travelers_confirmed": booking_row["travelers_confirmed"],
        "total_available_seats": tour_row["total_available_seats"],
        "upcoming_tours": upcoming_tours,
        "top_countries": top_countries,
    }
