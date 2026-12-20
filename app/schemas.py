from __future__ import annotations

import re
from datetime import date
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
ISO2_REGEX = re.compile(r"^[A-Za-z]{2}$")
CURRENCY_REGEX = re.compile(r"^[A-Za-z]{3}$")

TourStatus = Literal["active", "sold_out", "archived"]
BookingStatus = Literal["pending", "confirmed", "cancelled"]
SortOrder = Literal["asc", "desc"]
TourSortBy = Literal["price", "start_date", "title", "available_seats", "duration_days", "created_at", "id"]

T = TypeVar("T")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not EMAIL_REGEX.match(cleaned):
        raise ValueError("Укажите корректный адрес электронной почты (например, client@example.ru).")
    return cleaned


def _validate_iso2(value: str) -> str:
    cleaned = value.strip().upper()
    if not ISO2_REGEX.match(cleaned):
        raise ValueError("ISO-код страны должен состоять ровно из 2 латинских букв (например, TR, IT, JP).")
    return cleaned


def _validate_currency(value: str) -> str:
    cleaned = value.strip().upper()
    if not CURRENCY_REGEX.match(cleaned):
        raise ValueError("Код валюты должен состоять ровно из 3 латинских букв (например, EUR, USD, TRY).")
    return cleaned


def _validate_non_empty(value: str, field_label: str, min_len: int = 2) -> str:
    cleaned = value.strip()
    if len(cleaned) < min_len:
        raise ValueError(f"Поле «{field_label}» должно содержать минимум {min_len} симв.")
    return cleaned


class PaginatedResponse(BaseModel, Generic[T]):

    items: list[T] = Field(..., description="Список записей на текущей странице")
    total: int = Field(..., ge=0, description="Общее количество записей, удовлетворяющих фильтру")
    page: int = Field(..., ge=1, description="Номер текущей страницы")
    limit: int = Field(..., ge=1, description="Размер страницы")
    pages: int = Field(..., ge=1, description="Общее число страниц")


class MessageResponse(BaseModel):

    message: str = Field(..., description="Описание выполненного действия")
    id: int | None = Field(default=None, description="Идентификатор затронутой записи")


# страны

class CountryBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=100, description="Название страны", examples=["Испания"])
    iso_code: str = Field(..., min_length=2, max_length=2, description="Двухбуквенный код ISO 3166-1 alpha-2", examples=["ES"])
    region: str = Field(..., min_length=2, max_length=100, description="Географический регион", examples=["Европа"])
    visa_required: bool = Field(default=False, description="Требуется ли виза гражданам РФ", examples=[True])
    currency: str = Field(..., min_length=3, max_length=3, description="Код национальной валюты ISO 4217", examples=["EUR"])
    description: str = Field(default="", max_length=2000, description="Краткое описание направления")

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return _validate_non_empty(v, "Название страны", 2)

    @field_validator("region")
    @classmethod
    def check_region(cls, v: str) -> str:
        return _validate_non_empty(v, "Регион", 2)

    @field_validator("iso_code")
    @classmethod
    def check_iso_code(cls, v: str) -> str:
        return _validate_iso2(v)

    @field_validator("currency")
    @classmethod
    def check_currency(cls, v: str) -> str:
        return _validate_currency(v)

    @field_validator("description")
    @classmethod
    def check_description(cls, v: str) -> str:
        return v.strip()


class CountryCreate(CountryBase):

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Испания",
                "iso_code": "ES",
                "region": "Европа",
                "visa_required": True,
                "currency": "EUR",
                "description": "Средиземноморское побережье, архитектура Гауди и тёплый климат.",
            }
        }
    )


class CountryUpdate(BaseModel):

    name: str | None = Field(default=None, min_length=2, max_length=100, description="Название страны")
    iso_code: str | None = Field(default=None, min_length=2, max_length=2, description="Код ISO (2 буквы)")
    region: str | None = Field(default=None, min_length=2, max_length=100, description="Регион")
    visa_required: bool | None = Field(default=None, description="Требуется ли виза")
    currency: str | None = Field(default=None, min_length=3, max_length=3, description="Код валюты (3 буквы)")
    description: str | None = Field(default=None, max_length=2000, description="Описание направления")

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str | None) -> str | None:
        return None if v is None else _validate_non_empty(v, "Название страны", 2)

    @field_validator("region")
    @classmethod
    def check_region(cls, v: str | None) -> str | None:
        return None if v is None else _validate_non_empty(v, "Регион", 2)

    @field_validator("iso_code")
    @classmethod
    def check_iso_code(cls, v: str | None) -> str | None:
        return None if v is None else _validate_iso2(v)

    @field_validator("currency")
    @classmethod
    def check_currency(cls, v: str | None) -> str | None:
        return None if v is None else _validate_currency(v)

    @field_validator("description")
    @classmethod
    def check_description(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()


class CountryResponse(CountryBase):

    id: int = Field(..., description="Идентификатор страны")
    tours_count: int = Field(default=0, description="Количество туров в эту страну")
    created_at: str = Field(..., description="Дата и время добавления записи")


# клиенты

class ClientBase(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150, description="ФИО клиента", examples=["Иванова Светлана Петровна"])
    phone: str = Field(..., min_length=6, max_length=40, description="Контактный телефон", examples=["+7 (916) 555-12-34"])
    email: str = Field(..., max_length=150, description="Адрес электронной почты", examples=["s.ivanova@example.ru"], json_schema_extra={"format": "email"})
    passport_number: str = Field(..., min_length=5, max_length=40, description="Серия и номер паспорта", examples=["4525 654321"])
    birth_date: date | None = Field(default=None, description="Дата рождения (YYYY-MM-DD)", examples=["1993-08-15"])
    notes: str = Field(default="", max_length=2000, description="Примечания и пожелания клиента")

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, v: str) -> str:
        return _validate_non_empty(v, "ФИО клиента", 2)

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str) -> str:
        cleaned = _validate_non_empty(v, "Телефон", 6)
        digits = re.sub(r"\D", "", cleaned)
        if len(digits) < 6:
            raise ValueError("Телефон должен содержать не менее 6 цифр.")
        return cleaned

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)

    @field_validator("passport_number")
    @classmethod
    def check_passport(cls, v: str) -> str:
        return _validate_non_empty(v, "Паспортные данные", 5)

    @field_validator("birth_date")
    @classmethod
    def check_birth_date(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Дата рождения не может быть в будущем.")
        return v

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: str) -> str:
        return v.strip()


class ClientCreate(ClientBase):

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "full_name": "Иванова Светлана Петровна",
                "phone": "+7 (916) 555-12-34",
                "email": "s.ivanova@example.ru",
                "passport_number": "4525 654321",
                "birth_date": "1993-08-15",
                "notes": "Предпочитает экскурсионные туры в Европе.",
            }
        }
    )


class ClientUpdate(BaseModel):

    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, min_length=6, max_length=40)
    email: str | None = Field(default=None, max_length=150, json_schema_extra={"format": "email"})
    passport_number: str | None = Field(default=None, min_length=5, max_length=40)
    birth_date: date | None = Field(default=None)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("full_name")
    @classmethod
    def check_full_name(cls, v: str | None) -> str | None:
        return None if v is None else _validate_non_empty(v, "ФИО клиента", 2)

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = _validate_non_empty(v, "Телефон", 6)
        if len(re.sub(r"\D", "", cleaned)) < 6:
            raise ValueError("Телефон должен содержать не менее 6 цифр.")
        return cleaned

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str | None) -> str | None:
        return None if v is None else _validate_email(v)

    @field_validator("passport_number")
    @classmethod
    def check_passport(cls, v: str | None) -> str | None:
        return None if v is None else _validate_non_empty(v, "Паспортные данные", 5)

    @field_validator("birth_date")
    @classmethod
    def check_birth_date(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Дата рождения не может быть в будущем.")
        return v

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()


class ClientResponse(BaseModel):

    id: int
    full_name: str
    phone: str
    email: str
    passport_number: str
    birth_date: str | None = None
    notes: str = ""
    bookings_count: int = Field(default=0, description="Общее число бронирований клиента")
    created_at: str


# туры

class TourCreate(BaseModel):

    title: str = Field(..., min_length=3, max_length=200, description="Название тура", examples=["Барселона и побережье Коста-Брава"])
    country_id: int = Field(..., ge=1, description="ID страны назначения", examples=[1])
    city: str = Field(..., min_length=2, max_length=100, description="Основной город / курорт", examples=["Барселона"])
    description: str = Field(default="", max_length=4000, description="Программа и описание тура")
    start_date: date = Field(..., description="Дата начала (YYYY-MM-DD)", examples=["2027-06-10"])
    end_date: date = Field(..., description="Дата окончания (YYYY-MM-DD)", examples=["2027-06-17"])
    duration_days: int | None = Field(default=None, ge=1, le=365, description="Длительность в днях (если не указана, рассчитывается автоматически)")
    price: float = Field(..., gt=0, description="Стоимость за одного туриста, ₽", examples=[135000.0])
    total_seats: int = Field(..., ge=1, le=500, description="Общая вместимость группы", examples=[16])
    available_seats: int | None = Field(default=None, ge=0, le=500, description="Доступно мест (по умолчанию равно total_seats)")
    status: TourStatus = Field(default="active", description="Статус тура: active, sold_out, archived")

    @field_validator("title")
    @classmethod
    def check_title(cls, v: str) -> str:
        return _validate_non_empty(v, "Название тура", 3)

    @field_validator("city")
    @classmethod
    def check_city(cls, v: str) -> str:
        return _validate_non_empty(v, "Город", 2)

    @field_validator("price")
    @classmethod
    def round_price(cls, v: float) -> float:
        return round(float(v), 2)

    @field_validator("description")
    @classmethod
    def check_description(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def validate_tour_invariants(self) -> "TourCreate":
        if self.end_date < self.start_date:
            raise ValueError("Дата окончания тура не может быть раньше даты начала.")
        if self.duration_days is None:
            computed = (self.end_date - self.start_date).days
            self.duration_days = max(1, computed)
        if self.available_seats is None:
            self.available_seats = self.total_seats
        if self.available_seats > self.total_seats:
            raise ValueError("Количество свободных мест не может превышать общую вместимость тура.")
        if self.available_seats == 0 and self.status == "active":
            self.status = "sold_out"
        return self


class TourUpdate(BaseModel):

    title: str | None = Field(default=None, min_length=3, max_length=200)
    country_id: int | None = Field(default=None, ge=1)
    city: str | None = Field(default=None, min_length=2, max_length=100)
    description: str | None = Field(default=None, max_length=4000)
    start_date: date | None = Field(default=None)
    end_date: date | None = Field(default=None)
    duration_days: int | None = Field(default=None, ge=1, le=365)
    price: float | None = Field(default=None, gt=0)
    total_seats: int | None = Field(default=None, ge=1, le=500)
    status: TourStatus | None = Field(default=None)

    @field_validator("title")
    @classmethod
    def check_title(cls, v: str | None) -> str | None:
        return None if v is None else _validate_non_empty(v, "Название тура", 3)

    @field_validator("city")
    @classmethod
    def check_city(cls, v: str | None) -> str | None:
        return None if v is None else _validate_non_empty(v, "Город", 2)

    @field_validator("price")
    @classmethod
    def round_price(cls, v: float | None) -> float | None:
        return None if v is None else round(float(v), 2)

    @field_validator("description")
    @classmethod
    def check_description(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()


class TourResponse(BaseModel):

    id: int
    title: str
    country_id: int
    country_name: str | None = None
    country_iso_code: str | None = None
    visa_required: bool | None = None
    city: str
    description: str = ""
    start_date: str
    end_date: str
    duration_days: int
    price: float
    total_seats: int
    available_seats: int
    status: TourStatus
    created_at: str


# бронирования

class BookingCreate(BaseModel):

    client_id: int = Field(..., ge=1, description="ID клиента", examples=[1])
    tour_id: int = Field(..., ge=1, description="ID тура", examples=[1])
    travelers_count: int = Field(..., ge=1, le=50, description="Количество туристов", examples=[2])
    status: Literal["pending", "confirmed"] = Field(
        default="pending",
        description="Начальный статус бронирования: pending или confirmed",
    )
    notes: str = Field(default="", max_length=2000, description="Комментарий к бронированию")

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: str) -> str:
        return v.strip()


class BookingUpdate(BaseModel):

    travelers_count: int | None = Field(default=None, ge=1, le=50, description="Новое количество туристов")
    status: BookingStatus | None = Field(default=None, description="Новый статус: pending, confirmed, cancelled")
    notes: str | None = Field(default=None, max_length=2000, description="Комментарий к бронированию")

    @field_validator("notes")
    @classmethod
    def check_notes(cls, v: str | None) -> str | None:
        return None if v is None else v.strip()


class BookingResponse(BaseModel):

    id: int
    client_id: int
    client_name: str | None = None
    client_email: str | None = None
    tour_id: int
    tour_title: str | None = None
    tour_price: float | None = None
    tour_start_date: str | None = None
    tour_status: TourStatus | None = None
    country_name: str | None = None
    travelers_count: int
    total_price: float
    status: BookingStatus
    notes: str = ""
    created_at: str


# статистика

class StatsTotals(BaseModel):
    countries: int
    clients: int
    tours: int
    active_tours: int
    sold_out_tours: int
    archived_tours: int
    bookings: int
    confirmed_bookings: int
    pending_bookings: int
    cancelled_bookings: int


class TopCountryStat(BaseModel):
    id: int
    name: str
    iso_code: str
    tours_count: int
    bookings_count: int
    confirmed_revenue: float


class UpcomingTourStat(BaseModel):
    id: int
    title: str
    country_name: str
    country_iso_code: str
    city: str
    start_date: str
    end_date: str
    price: float
    available_seats: int
    total_seats: int
    status: TourStatus


class StatsResponse(BaseModel):

    totals: StatsTotals
    revenue_confirmed: float
    revenue_pending: float
    average_tour_price: float
    total_travelers_confirmed: int
    total_available_seats: int
    upcoming_tours: list[UpcomingTourStat]
    top_countries: list[TopCountryStat]
