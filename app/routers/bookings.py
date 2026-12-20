from __future__ import annotations

import math
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db, row_to_dict, rows_to_list
from app.schemas import (
    BookingCreate,
    BookingResponse,
    BookingStatus,
    BookingUpdate,
    MessageResponse,
    PaginatedResponse,
)

router = APIRouter(prefix="/bookings", tags=["Бронирования"])


# одна бронь вместе с полями клиента, тура и страны
def _fetch_booking(conn: sqlite3.Connection, booking_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            b.*,
            cl.full_name AS client_name,
            cl.email AS client_email,
            t.title AS tour_title,
            t.price AS tour_price,
            t.start_date AS tour_start_date,
            t.status AS tour_status,
            c.name AS country_name
        FROM bookings b
        JOIN clients cl ON cl.id = b.client_id
        JOIN tours t ON t.id = b.tour_id
        JOIN countries c ON c.id = t.country_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()
    if row is None:
        return None
    data = row_to_dict(row)
    data["total_price"] = float(data["total_price"])
    data["tour_price"] = float(data["tour_price"])
    return data


# архивный тур не трогаем, иначе active / sold_out по остатку мест
def _compute_tour_status(current_status: str, available_seats: int) -> str:
    if current_status == "archived":
        return "archived"
    return "sold_out" if available_seats == 0 else "active"


@router.get(
    "",
    response_model=PaginatedResponse[BookingResponse],
    summary="Получить список бронирований",
    description="Поддерживает фильтрацию по клиенту, туру, статусу, текстовый поиск и пагинацию.",
)
def list_bookings(
    client_id: int | None = Query(default=None, ge=1, description="Фильтр по ID клиента"),
    tour_id: int | None = Query(default=None, ge=1, description="Фильтр по ID тура"),
    booking_status: BookingStatus | None = Query(default=None, alias="status", description="Статус: pending, confirmed, cancelled"),
    search: str | None = Query(default=None, description="Поиск по ФИО клиента, названию тура или стране"),
    page: int = Query(default=1, ge=1, description="Номер страницы"),
    limit: int = Query(default=20, ge=1, le=100, description="Записей на странице"),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    conditions: list[str] = []
    params: list = []

    if client_id is not None:
        conditions.append("b.client_id = ?")
        params.append(client_id)

    if tour_id is not None:
        conditions.append("b.tour_id = ?")
        params.append(tour_id)

    if booking_status is not None:
        conditions.append("b.status = ?")
        params.append(booking_status)

    if search and search.strip():
        needle = f"%{search.strip().lower()}%"
        conditions.append(
            "(lower_ru(cl.full_name) LIKE ? OR lower_ru(cl.email) LIKE ? OR lower_ru(t.title) LIKE ? OR lower_ru(c.name) LIKE ?)"
        )
        params.extend([needle, needle, needle, needle])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    total = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM bookings b
        JOIN clients cl ON cl.id = b.client_id
        JOIN tours t ON t.id = b.tour_id
        JOIN countries c ON c.id = t.country_id
        {where_sql}
        """,
        params,
    ).fetchone()[0]
    pages = max(1, math.ceil(total / limit))
    offset = (page - 1) * limit

    rows = conn.execute(
        f"""
        SELECT
            b.*,
            cl.full_name AS client_name,
            cl.email AS client_email,
            t.title AS tour_title,
            t.price AS tour_price,
            t.start_date AS tour_start_date,
            t.status AS tour_status,
            c.name AS country_name
        FROM bookings b
        JOIN clients cl ON cl.id = b.client_id
        JOIN tours t ON t.id = b.tour_id
        JOIN countries c ON c.id = t.country_id
        {where_sql}
        ORDER BY b.created_at DESC, b.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    items = []
    for item in rows_to_list(rows):
        item["total_price"] = float(item["total_price"])
        item["tour_price"] = float(item["tour_price"])
        items.append(item)

    return {"items": items, "total": total, "page": page, "limit": limit, "pages": pages}


@router.get(
    "/{booking_id}",
    response_model=BookingResponse,
    summary="Получить бронирование по ID",
)
def get_booking(booking_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    booking = _fetch_booking(conn, booking_id)
    if booking is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Бронирование с ID={booking_id} не найдено.",
        )
    return booking


# BEGIN IMMEDIATE: атомарно проверяем места, считаем total_price и списываем остаток
@router.post(
    "",
    response_model=BookingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать бронирование",
    description="Атомарно проверяет наличие свободных мест, рассчитывает total_price = price * travelers_count, уменьшает available_seats и при 0 переводит тур в sold_out.",
)
def create_booking(payload: BookingCreate, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    try:
        conn.execute("BEGIN IMMEDIATE")

        client = conn.execute("SELECT id FROM clients WHERE id = ?", (payload.client_id,)).fetchone()
        if client is None:
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Клиент с ID={payload.client_id} не найден.",
            )

        tour = conn.execute(
            "SELECT id, title, price, available_seats, status FROM tours WHERE id = ?",
            (payload.tour_id,),
        ).fetchone()
        if tour is None:
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Тур с ID={payload.tour_id} не найден.",
            )

        if tour["status"] == "archived":
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Нельзя забронировать архивный тур «{tour['title']}».",
            )

        if tour["status"] == "sold_out" or tour["available_seats"] == 0:
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"На тур «{tour['title']}» нет свободных мест (распродан).",
            )

        if tour["available_seats"] < payload.travelers_count:
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Недостаточно свободных мест на тур «{tour['title']}»: доступно {tour['available_seats']}, запрошено {payload.travelers_count}.",
            )

        total_price = round(float(tour["price"]) * payload.travelers_count, 2)
        new_available = tour["available_seats"] - payload.travelers_count
        new_tour_status = _compute_tour_status(tour["status"], new_available)

        cursor = conn.execute(
            """
            INSERT INTO bookings (client_id, tour_id, travelers_count, total_price, status, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.client_id,
                payload.tour_id,
                payload.travelers_count,
                total_price,
                payload.status,
                payload.notes,
            ),
        )
        new_id = cursor.lastrowid

        conn.execute(
            "UPDATE tours SET available_seats = ?, status = ? WHERE id = ?",
            (new_available, new_tour_status, tour["id"]),
        )
        conn.execute("COMMIT")
    except HTTPException:
        raise
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Не удалось создать бронирование из-за ограничений целостности данных.",
        ) from exc

    return _fetch_booking(conn, new_id)


# пересчёт мест и стоимости при смене статуса или числа туристов в одной транзакции
def _apply_booking_update(
    conn: sqlite3.Connection,
    booking_id: int,
    updates: dict,
) -> dict:
    try:
        conn.execute("BEGIN IMMEDIATE")

        existing = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if existing is None:
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Бронирование с ID={booking_id} не найдено.",
            )

        tour = conn.execute(
            "SELECT id, title, price, available_seats, total_seats, status FROM tours WHERE id = ?",
            (existing["tour_id"],),
        ).fetchone()

        old_status = existing["status"]
        old_count = existing["travelers_count"]
        new_status = updates.get("status", old_status)
        new_count = updates.get("travelers_count", old_count)
        new_notes = updates.get("notes", existing["notes"])

        old_held = 0 if old_status == "cancelled" else old_count
        new_held = 0 if new_status == "cancelled" else new_count
        seat_delta = new_held - old_held  # > 0 нужно доп. резервирование, < 0 возврат мест

        if seat_delta > 0:
            if tour["status"] == "archived":
                conn.execute("ROLLBACK")
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Нельзя увеличить резерв или восстановить бронь: тур «{tour['title']}» в архиве.",
                )
            if tour["available_seats"] < seat_delta:
                conn.execute("ROLLBACK")
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Недостаточно мест на тур «{tour['title']}»: свободно {tour['available_seats']}, требуется дополнительно {seat_delta}.",
                )

        new_available = tour["available_seats"] - seat_delta
        new_tour_status = _compute_tour_status(tour["status"], new_available)
        new_total_price = (
            round(float(tour["price"]) * new_count, 2)
            if new_count != old_count
            else float(existing["total_price"])
        )

        conn.execute(
            """
            UPDATE bookings
            SET travelers_count = ?, total_price = ?, status = ?, notes = ?
            WHERE id = ?
            """,
            (new_count, new_total_price, new_status, new_notes, booking_id),
        )
        conn.execute(
            "UPDATE tours SET available_seats = ?, status = ? WHERE id = ?",
            (new_available, new_tour_status, tour["id"]),
        )
        conn.execute("COMMIT")
    except HTTPException:
        raise
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ошибка целостности данных при обновлении бронирования.",
        ) from exc

    return _fetch_booking(conn, booking_id)


@router.put(
    "/{booking_id}",
    response_model=BookingResponse,
    summary="Обновить бронирование",
    description="Атомарно пересчитывает остаток мест при отмене, восстановлении или изменении числа туристов.",
)
def update_booking(
    booking_id: int,
    payload: BookingUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        booking = _fetch_booking(conn, booking_id)
        if booking is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Бронирование с ID={booking_id} не найдено.",
            )
        return booking
    return _apply_booking_update(conn, booking_id, updates)


@router.post(
    "/{booking_id}/confirm",
    response_model=BookingResponse,
    summary="Подтвердить бронирование",
)
def confirm_booking(booking_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return _apply_booking_update(conn, booking_id, {"status": "confirmed"})


@router.post(
    "/{booking_id}/cancel",
    response_model=BookingResponse,
    summary="Отменить бронирование и вернуть места",
)
def cancel_booking(booking_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    return _apply_booking_update(conn, booking_id, {"status": "cancelled"})


# если бронь не была отменена - возвращаем её места в тур перед удалением
@router.delete(
    "/{booking_id}",
    response_model=MessageResponse,
    summary="Удалить бронирование",
    description="Если бронирование не было отменено, освобождает зарезервированные места и возвращает распроданный тур в статус active.",
)
def delete_booking(booking_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
        if existing is None:
            conn.execute("ROLLBACK")
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Бронирование с ID={booking_id} не найдено.",
            )

        if existing["status"] != "cancelled":
            tour = conn.execute(
                "SELECT id, available_seats, total_seats, status FROM tours WHERE id = ?",
                (existing["tour_id"],),
            ).fetchone()
            restored_seats = min(tour["total_seats"], tour["available_seats"] + existing["travelers_count"])
            new_tour_status = _compute_tour_status(tour["status"], restored_seats)
            conn.execute(
                "UPDATE tours SET available_seats = ?, status = ? WHERE id = ?",
                (restored_seats, new_tour_status, tour["id"]),
            )

        conn.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
        conn.execute("COMMIT")
    except HTTPException:
        raise
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Не удалось удалить бронирование из-за ограничений базы данных.",
        ) from exc

    return {"message": f"Бронирование №{booking_id} успешно удалено.", "id": booking_id}
