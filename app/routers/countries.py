from __future__ import annotations

import math
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db, row_to_dict, rows_to_list
from app.schemas import (
    CountryCreate,
    CountryResponse,
    CountryUpdate,
    MessageResponse,
    PaginatedResponse,
    TourResponse,
)

router = APIRouter(prefix="/countries", tags=["Страны"])


# страна + количество привязанных туров
def _fetch_country_with_count(conn: sqlite3.Connection, country_id: int) -> dict | None:
    row = conn.execute(
        """
        SELECT
            c.*,
            (SELECT COUNT(*) FROM tours t WHERE t.country_id = c.id) AS tours_count
        FROM countries c
        WHERE c.id = ?
        """,
        (country_id,),
    ).fetchone()
    if row is None:
        return None
    data = row_to_dict(row)
    data["visa_required"] = bool(data["visa_required"])
    return data


@router.get(
    "",
    response_model=PaginatedResponse[CountryResponse],
    summary="Получить список стран",
    description="Возвращает постраничный список стран с поиском по названию/ISO-коду/описанию и фильтрацией по региону и визовому режиму.",
)
def list_countries(
    search: str | None = Query(default=None, description="Поиск по названию, ISO-коду или описанию"),
    region: str | None = Query(default=None, description="Фильтр по региону"),
    visa_required: bool | None = Query(default=None, description="Фильтр по необходимости визы"),
    page: int = Query(default=1, ge=1, description="Номер страницы"),
    limit: int = Query(default=20, ge=1, le=100, description="Записей на странице"),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    conditions: list[str] = []
    params: list = []

    if search and search.strip():
        needle = f"%{search.strip().lower()}%"
        conditions.append(
            "(lower_ru(c.name) LIKE ? OR lower_ru(c.iso_code) LIKE ? OR lower_ru(c.description) LIKE ? OR lower_ru(c.region) LIKE ?)"
        )
        params.extend([needle, needle, needle, needle])

    if region and region.strip():
        conditions.append("lower_ru(c.region) = ?")
        params.append(region.strip().lower())

    if visa_required is not None:
        conditions.append("c.visa_required = ?")
        params.append(1 if visa_required else 0)

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    total = conn.execute(f"SELECT COUNT(*) FROM countries c {where_sql}", params).fetchone()[0]
    pages = max(1, math.ceil(total / limit))
    offset = (page - 1) * limit

    rows = conn.execute(
        f"""
        SELECT
            c.*,
            (SELECT COUNT(*) FROM tours t WHERE t.country_id = c.id) AS tours_count
        FROM countries c
        {where_sql}
        ORDER BY c.name ASC
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()

    items = []
    for item in rows_to_list(rows):
        item["visa_required"] = bool(item["visa_required"])
        items.append(item)

    return {"items": items, "total": total, "page": page, "limit": limit, "pages": pages}


@router.get(
    "/{country_id}",
    response_model=CountryResponse,
    summary="Получить страну по ID",
)
def get_country(country_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    country = _fetch_country_with_count(conn, country_id)
    if country is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Страна с ID={country_id} не найдена.",
        )
    return country


@router.get(
    "/{country_id}/tours",
    response_model=PaginatedResponse[TourResponse],
    summary="Получить туры выбранной страны",
)
def get_country_tours(
    country_id: int,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    exists = conn.execute("SELECT id FROM countries WHERE id = ?", (country_id,)).fetchone()
    if exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Страна с ID={country_id} не найдена.",
        )

    total = conn.execute("SELECT COUNT(*) FROM tours WHERE country_id = ?", (country_id,)).fetchone()[0]
    pages = max(1, math.ceil(total / limit))
    offset = (page - 1) * limit

    rows = conn.execute(
        """
        SELECT
            t.*,
            c.name AS country_name,
            c.iso_code AS country_iso_code,
            c.visa_required AS visa_required
        FROM tours t
        JOIN countries c ON c.id = t.country_id
        WHERE t.country_id = ?
        ORDER BY t.start_date ASC
        LIMIT ? OFFSET ?
        """,
        (country_id, limit, offset),
    ).fetchall()

    items = []
    for item in rows_to_list(rows):
        item["visa_required"] = bool(item["visa_required"])
        item["price"] = float(item["price"])
        items.append(item)

    return {"items": items, "total": total, "page": page, "limit": limit, "pages": pages}


@router.post(
    "",
    response_model=CountryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Добавить новую страну",
)
def create_country(payload: CountryCreate, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    try:
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT INTO countries (name, iso_code, region, visa_required, currency, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name,
                payload.iso_code,
                payload.region,
                1 if payload.visa_required else 0,
                payload.currency,
                payload.description,
            ),
        )
        new_id = cursor.lastrowid
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Страна с таким названием или ISO-кодом уже существует.",
        ) from exc

    return _fetch_country_with_count(conn, new_id)


@router.put(
    "/{country_id}",
    response_model=CountryResponse,
    summary="Обновить данные страны",
)
def update_country(
    country_id: int,
    payload: CountryUpdate,
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    existing = _fetch_country_with_count(conn, country_id)
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Страна с ID={country_id} не найдена.",
        )

    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return existing

    name = updates.get("name", existing["name"])
    iso_code = updates.get("iso_code", existing["iso_code"])
    region = updates.get("region", existing["region"])
    visa_required = updates.get("visa_required", existing["visa_required"])
    currency = updates.get("currency", existing["currency"])
    description = updates.get("description", existing["description"])

    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            """
            UPDATE countries
            SET name = ?, iso_code = ?, region = ?, visa_required = ?, currency = ?, description = ?
            WHERE id = ?
            """,
            (name, iso_code, region, 1 if visa_required else 0, currency, description, country_id),
        )
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Конфликт уникальности: страна с таким названием или ISO-кодом уже существует.",
        ) from exc

    return _fetch_country_with_count(conn, country_id)


# не даём удалить страну, пока к ней привязаны туры
@router.delete(
    "/{country_id}",
    response_model=MessageResponse,
    summary="Удалить страну",
)
def delete_country(country_id: int, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    existing = conn.execute("SELECT id, name FROM countries WHERE id = ?", (country_id,)).fetchone()
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Страна с ID={country_id} не найдена.",
        )

    linked_tours = conn.execute("SELECT COUNT(*) FROM tours WHERE country_id = ?", (country_id,)).fetchone()[0]
    if linked_tours > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Нельзя удалить страну «{existing['name']}»: к ней привязаны туры ({linked_tours} шт.). Сначала удалите или перенесите туры.",
        )

    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM countries WHERE id = ?", (country_id,))
        conn.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        conn.execute("ROLLBACK")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Нельзя удалить страну из-за связанных записей в базе данных.",
        ) from exc

    return {"message": f"Страна «{existing['name']}» успешно удалена.", "id": country_id}
