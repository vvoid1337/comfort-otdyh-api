from __future__ import annotations

import math
import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db, row_to_dict, rows_to_list
from app.schemas import (
    MessageResponse,
    PaginatedResponse,
    SortOrder,
    TourCreate,
    TourResponse,
    TourSortBy,
    TourStatus,
    TourUpdate,
)

router = APIRouter(prefix="/tours", tags=["Туры"])

SORT_COLUMN_MAP = {
    "id": "t.id",
    "price": "t.price",
    "start_date": "t.start_date",
    "title": "lower_ru(t.title)",
    "available_seats": "t.available_seats",
    "duration_days": "t.duration_days",
    "created_at": "t.created_at",
}


# тур вместе с названием страны и флагом визы
def _fetch_tour(conn: sqlite3.Connection, tour_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            t.*,
            c.name AS country_name,
            c.iso_code AS country_iso_code,
            c.visa_required AS visa_required
        FROM tours t
        JOIN countries c ON c.id = t.country_id
        WHERE t.id = ?
        """,
        (tour_id,),
    ).fetchone()
    if row is None:
        return None
    data = row_to_dict(row)
    data["visa_required"] = bool(data["visa_required"])
    data["price"] = float(data["price"])
    return data


@router.get(
    "",
    response_model=PaginatedResponse[TourResponse],
    summary="Получить каталог туров",
    description="Поддерживает фильтрацию по стране, диапазону цен, датам, статусу, текстовый поиск, сортировку и пагинацию.",
)
def list_tours(
    country_id: int | None = Query(default=None, ge=1, description="Фильтр по ID страны"),
    min_price: float | None = Query(default=None, ge=0, description="Минимальная цена, ₽"),
    max_price: float | None = Query(default=None, ge=0, description="Максимальная цена, ₽"),
    date_from: date | None = Query(default=None, description="Дата начала не ранее (YYYY-MM-DD)"),
    date_to: date | None = Query(default=None, description="Дата окончания не позднее (YYYY-MM-DD)"),
    tour_status: TourStatus | None = Query(default=None, alias="status", description="Статус тура: active, sold_out, archived"),
    search: str | None = Query(default=None, description="Поиск по названию, городу, описанию или стране"),
    sort_by: TourSortBy = Query(default="start_date", description="Поле сортировки"),
    order: SortOrder = Query(default="asc", description="Направление сортировки: asc или desc"),
    page: int = Query(default=1, ge=1, description="Номер страницы"),
    limit: int = Query(default=20, ge=1, le=100, description="Записей на странице"),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    conditions: list[str] = []
    params: list = []

    if country_id is not None:
        conditions.append("t.country_id = ?")
        params.append(country_id)

    if min_price is not None:
        conditions.append("t.price >= ?")
        params.append(min_price)

    if max_price is not None:
        conditions.append("t.price <= ?")
        params.append(max_price)

    if date_from is not None:
        conditions.append("t.start_date >= ?")
        params.append(date_from.isoformat())

    if date_to is not None:
        conditions.append("t.end_date <= ?")
        params.append(date_to.isoformat())

    if tour_status is not None:
        conditions.append("t.status = ?")
        params.append(tour_status)

    if search and search.strip():
        needle = f"%{search.strip().lower()}%"
        conditions.append(
            "(lower_ru(t.title) LIKE ? OR lower_ru(t.city) LIKE ? OR lower_ru(t.description) LIKE ? OR lower_ru(c.name) LIKE ?)"
        )
        params.extend([needle, needle, needle, needle])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    sort_col = SORT_COLUMN_MAP[sort_by]
    order_sql = "DESC" if order == "desc" else "ASC"

    total = conn.execute(
        f"""
        SELECT COUNT(*)
        FROM tours t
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
            t.*,
            c.name AS country_name,
            c.iso_code AS country_iso_code,
            c.visa_required AS visa_required
        FROM tours t
        JOIN countries c ON c.id = t.country_id
        {where_sql}
        ORDER BY {sort_col} {order_sql}, t.id ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    items = []
    for item in rows_to_list(rows):
        item["visa_required"] = bool(item["visa_required"])
        item["price"] = float(item["price"])
        items.append(item)

    return {"items": items, "total": total, "page": page, "limit": limit, "pages": pages}


@router.get(
    "/{tour_id}",
    response_model=TourResponse,
    summary="Получить тур по ID",
)
def get_tour(tour_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    tour = _fetch_tour(conn, tour_id)
    if tour is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тур с ID={tour_id} не найден.",
        )
    return tour


# duration_days и available_seats считаются автоматически при создании
@router.post(
    "",
    response_model=TourResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать новый тур",
)
def create_tour(payload: TourCreate, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    country = conn.execute("SELECT id FROM countries WHERE id = ?", (payload.country_id,)).fetchone()
    if country is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Страна с ID={payload.country_id} не найдена.",
        )

    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT INTO tours (
                title, country_id, city, description,
                start_date, end_date, duration_days,
                price, total_seats, available_seats, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.title,
                payload.country_id,
                payload.city,
                payload.description,
                payload.start_date.isoformat(),
                payload.end_date.isoformat(),
                payload.duration_days,
                payload.price,
                payload.total_seats,
                payload.available_seats,
                payload.status,
            ),
        )
        new_id = cursor.lastrowid
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ошибка целостности данных при создании тура. Проверьте даты, цену и количество мест.",
        ) from exc

    return _fetch_tour(conn, new_id)


# при изменении total_seats пересчитываем остаток и статус active / sold_out
@router.put(
    "/{tour_id}",
    response_model=TourResponse,
    summary="Обновить данные тура",
    description="При изменении total_seats автоматически пересчитывает available_seats и обновляет статус active/sold_out.",
)
def update_tour(
    tour_id: int,
    payload: TourUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    existing = conn.execute("SELECT * FROM tours WHERE id = ?", (tour_id,)).fetchone()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тур с ID={tour_id} не найден.",
        )
    existing_dict = dict(existing)

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return _fetch_tour(conn, tour_id)

    country_id = updates.get("country_id", existing_dict["country_id"])
    if "country_id" in updates:
        country = conn.execute("SELECT id FROM countries WHERE id = ?", (country_id,)).fetchone()
        if country is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Страна с ID={country_id} не найдена.",
            )

    start_date_obj = (
        updates["start_date"]
        if "start_date" in updates and updates["start_date"] is not None
        else date.fromisoformat(existing_dict["start_date"])
    )
    end_date_obj = (
        updates["end_date"]
        if "end_date" in updates and updates["end_date"] is not None
        else date.fromisoformat(existing_dict["end_date"])
    )
    if end_date_obj < start_date_obj:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Дата окончания тура не может быть раньше даты начала.",
        )

    if "duration_days" in updates and updates["duration_days"] is not None:
        duration_days = updates["duration_days"]
    elif "start_date" in updates or "end_date" in updates:
        duration_days = max(1, (end_date_obj - start_date_obj).days)
    else:
        duration_days = existing_dict["duration_days"]

    old_total = existing_dict["total_seats"]
    old_available = existing_dict["available_seats"]
    reserved_seats = old_total - old_available

    new_total = updates.get("total_seats", old_total)
    if new_total < reserved_seats:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Нельзя уменьшить вместимость до {new_total}: уже забронировано {reserved_seats} мест.",
        )
    new_available = new_total - reserved_seats

    requested_status = updates.get("status", existing_dict["status"])
    if requested_status == "archived":
        new_status = "archived"
    elif new_available == 0:
        new_status = "sold_out"
    else:
        new_status = "active"

    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE tours
            SET
                title = ?,
                country_id = ?,
                city = ?,
                description = ?,
                start_date = ?,
                end_date = ?,
                duration_days = ?,
                price = ?,
                total_seats = ?,
                available_seats = ?,
                status = ?
            WHERE id = ?
            """,
            (
                updates.get("title", existing_dict["title"]),
                country_id,
                updates.get("city", existing_dict["city"]),
                updates.get("description", existing_dict["description"]),
                start_date_obj.isoformat(),
                end_date_obj.isoformat(),
                duration_days,
                updates.get("price", existing_dict["price"]),
                new_total,
                new_available,
                new_status,
                tour_id,
            ),
        )
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ошибка целостности данных при обновлении тура.",
        ) from exc

    return _fetch_tour(conn, tour_id)


# нельзя удалить тур, если по нему уже есть бронирования
@router.delete(
    "/{tour_id}",
    response_model=MessageResponse,
    summary="Удалить тур",
)
def delete_tour(tour_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    existing = conn.execute("SELECT id, title FROM tours WHERE id = ?", (tour_id,)).fetchone()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Тур с ID={tour_id} не найден.",
        )

    linked_bookings = conn.execute("SELECT COUNT(*) FROM bookings WHERE tour_id = ?", (tour_id,)).fetchone()[0]
    if linked_bookings > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Нельзя удалить тур «{existing['title']}»: с ним связаны бронирования ({linked_bookings} шт.). Переведите тур в архив.",
        )

    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM tours WHERE id = ?", (tour_id,))
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя удалить тур из-за связанных бронирований.",
        ) from exc

    return {"message": f"Тур «{existing['title']}» успешно удалён.", "id": tour_id}
