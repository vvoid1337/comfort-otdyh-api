from __future__ import annotations

import math
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db, row_to_dict, rows_to_list
from app.schemas import (
    BookingResponse,
    ClientCreate,
    ClientResponse,
    ClientUpdate,
    MessageResponse,
    PaginatedResponse,
)

router = APIRouter(prefix="/clients", tags=["Клиенты"])


# клиент + число его бронирований
def _fetch_client_with_count(conn: sqlite3.Connection, client_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            cl.*,
            (SELECT COUNT(*) FROM bookings b WHERE b.client_id = cl.id) AS bookings_count
        FROM clients cl
        WHERE cl.id = ?
        """,
        (client_id,),
    ).fetchone()
    return row_to_dict(row)


# понятное сообщение 409 при дубликате email или паспорта
def _client_conflict_detail(exc: sqlite3.IntegrityError) -> str:
    text = str(exc).lower()
    if "email" in text:
        return "Клиент с таким адресом электронной почты уже зарегистрирован."
    if "passport" in text:
        return "Клиент с таким номером паспорта уже зарегистрирован."
    return "Конфликт уникальности: проверьте email и номер паспорта клиента."


@router.get(
    "",
    response_model=PaginatedResponse[ClientResponse],
    summary="Получить список клиентов",
    description="Поддерживает поиск по ФИО, email, телефону и номеру паспорта, а также пагинацию.",
)
def list_clients(
    search: str | None = Query(default=None, description="Поиск по ФИО, email, телефону или паспорту"),
    page: int = Query(default=1, ge=1, description="Номер страницы"),
    limit: int = Query(default=20, ge=1, le=100, description="Записей на странице"),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    conditions: list[str] = []
    params: list = []

    if search and search.strip():
        needle = f"%{search.strip().lower()}%"
        conditions.append(
            "(lower_ru(cl.full_name) LIKE ? OR lower_ru(cl.email) LIKE ? OR lower_ru(cl.phone) LIKE ? OR lower_ru(cl.passport_number) LIKE ?)"
        )
        params.extend([needle, needle, needle, needle])

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    total = conn.execute(f"SELECT COUNT(*) FROM clients cl {where_sql}", params).fetchone()[0]
    pages = max(1, math.ceil(total / limit))
    offset = (page - 1) * limit

    rows = conn.execute(
        f"""
        SELECT
            cl.*,
            (SELECT COUNT(*) FROM bookings b WHERE b.client_id = cl.id) AS bookings_count
        FROM clients cl
        {where_sql}
        ORDER BY cl.full_name ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    return {"items": rows_to_list(rows), "total": total, "page": page, "limit": limit, "pages": pages}


@router.get(
    "/{client_id}",
    response_model=ClientResponse,
    summary="Получить клиента по ID",
)
def get_client(client_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    client = _fetch_client_with_count(conn, client_id)
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Клиент с ID={client_id} не найден.",
        )
    return client


@router.get(
    "/{client_id}/bookings",
    response_model=list[BookingResponse],
    summary="Получить историю бронирований клиента",
)
def get_client_bookings(client_id: int, conn: sqlite3.Connection = Depends(get_db)) -> list[dict]:
    exists = conn.execute("SELECT id FROM clients WHERE id = ?", (client_id,)).fetchone()
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Клиент с ID={client_id} не найден.",
        )

    rows = conn.execute(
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
        WHERE b.client_id = ?
        ORDER BY b.created_at DESC, b.id DESC
        """,
        (client_id,),
    ).fetchall()

    items = []
    for item in rows_to_list(rows):
        item["total_price"] = float(item["total_price"])
        item["tour_price"] = float(item["tour_price"])
        items.append(item)
    return items


@router.post(
    "",
    response_model=ClientResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Зарегистрировать нового клиента",
)
def create_client(payload: ClientCreate, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT INTO clients (full_name, phone, email, passport_number, birth_date, notes)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.full_name,
                payload.phone,
                payload.email,
                payload.passport_number,
                payload.birth_date.isoformat() if payload.birth_date else None,
                payload.notes,
            ),
        )
        new_id = cursor.lastrowid
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_client_conflict_detail(exc),
        ) from exc

    return _fetch_client_with_count(conn, new_id)


@router.put(
    "/{client_id}",
    response_model=ClientResponse,
    summary="Обновить данные клиента",
)
def update_client(
    client_id: int,
    payload: ClientUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    existing = _fetch_client_with_count(conn, client_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Клиент с ID={client_id} не найден.",
        )

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return existing

    full_name = updates.get("full_name", existing["full_name"])
    phone = updates.get("phone", existing["phone"])
    email = updates.get("email", existing["email"])
    passport_number = updates.get("passport_number", existing["passport_number"])
    birth_date_val = updates["birth_date"] if "birth_date" in updates else existing["birth_date"]
    birth_date_str = (
        birth_date_val.isoformat()
        if hasattr(birth_date_val, "isoformat")
        else birth_date_val
    )
    notes = updates.get("notes", existing["notes"])

    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE clients
            SET full_name = ?, phone = ?, email = ?, passport_number = ?, birth_date = ?, notes = ?
            WHERE id = ?
            """,
            (full_name, phone, email, passport_number, birth_date_str, notes, client_id),
        )
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_client_conflict_detail(exc),
        ) from exc

    return _fetch_client_with_count(conn, client_id)


# запрещаем удалять клиента, если есть связанные брони (ON DELETE RESTRICT)
@router.delete(
    "/{client_id}",
    response_model=MessageResponse,
    summary="Удалить клиента",
)
def delete_client(client_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    existing = conn.execute("SELECT id, full_name FROM clients WHERE id = ?", (client_id,)).fetchone()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Клиент с ID={client_id} не найден.",
        )

    active_bookings = conn.execute(
        "SELECT COUNT(*) FROM bookings WHERE client_id = ? AND status IN ('pending', 'confirmed')",
        (client_id,),
    ).fetchone()[0]
    if active_bookings > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Нельзя удалить клиента «{existing['full_name']}»: у него есть активные бронирования ({active_bookings} шт.).",
        )

    all_bookings = conn.execute(
        "SELECT COUNT(*) FROM bookings WHERE client_id = ?",
        (client_id,),
    ).fetchone()[0]
    if all_bookings > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Нельзя удалить клиента «{existing['full_name']}»: в истории сохранены связанные бронирования ({all_bookings} шт.).",
        )

    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя удалить клиента из-за связанных бронирований.",
        ) from exc

    return {"message": f"Клиент «{existing['full_name']}» успешно удалён.", "id": client_id}
