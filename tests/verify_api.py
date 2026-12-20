from __future__ import annotations

# автотесты API: копируют БД во временную папку, поднимают uvicorn и гоняют сценарии
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ApiTester:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.passed = 0

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | str]:
        url = f"{self.base_url}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8")
                ctype = resp.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return resp.status, json.loads(raw)
                return resp.status, raw
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8")
            ctype = err.headers.get("Content-Type", "")
            if "application/json" in ctype:
                return err.code, json.loads(raw)
            return err.code, raw

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        if not condition:
            raise AssertionError(f"ПРОВЕРКА ПРОВАЛЕНА: {name} | {detail}")
        self.passed += 1
        print(f"  [OK] {name}")


def run_tests() -> None:
    import uvicorn

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_db = Path(tmp_dir) / "test_comfort_otdyh.db"
        os.environ["COMFORT_OTDYH_DB_PATH"] = str(tmp_db)

        from app.database import create_connection, init_db
        from app.main import app

        init_db(tmp_db, seed_if_empty=True)

        # Проверяем математическую согласованность seed.sql
        conn = create_connection(tmp_db)
        try:
            rows = conn.execute(
                """
                SELECT
                    t.id,
                    t.total_seats,
                    t.available_seats,
                    t.status,
                    COALESCE(SUM(CASE WHEN b.status != 'cancelled' THEN b.travelers_count ELSE 0 END), 0) AS used
                FROM tours t
                LEFT JOIN bookings b ON b.tour_id = t.id
                GROUP BY t.id
                """
            ).fetchall()
            for row in rows:
                expected = row["total_seats"] - row["used"]
                assert row["available_seats"] == expected, (
                    f"Тур {row['id']}: available_seats={row['available_seats']}, ожидалось {expected}"
                )
            price_rows = conn.execute(
                """
                SELECT b.id, b.total_price, ROUND(t.price * b.travelers_count, 2) AS expected
                FROM bookings b JOIN tours t ON t.id = b.tour_id
                """
            ).fetchall()
            for row in price_rows:
                assert abs(float(row["total_price"]) - float(row["expected"])) < 0.01, (
                    f"Бронь {row['id']}: total_price={row['total_price']}, ожидалось {row['expected']}"
                )
            print("  [OK] Согласованность seed.sql (available_seats и total_price)")
        finally:
            conn.close()

        port = find_free_port()
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        # Ждём готовности сервера
        t = ApiTester(f"http://127.0.0.1:{port}")
        for _ in range(40):
            try:
                st, _ = t.request("GET", "/api/v1/health")
                if st == 200:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise RuntimeError("Тестовый сервер uvicorn не запустился.")

        try:
            # 1. Статика и OpenAPI
            st, html = t.request("GET", "/")
            t.check("Главная страница / отдаёт HTML", st == 200 and "КомфортОтдых" in str(html))
            st, css = t.request("GET", "/static/styles.css")
            t.check("Статика /static/styles.css доступна", st == 200 and "--primary" in str(css))
            st, js = t.request("GET", "/static/app.js")
            t.check("Статика /static/app.js доступна", st == 200 and "API_BASE" in str(js))
            st, docs = t.request("GET", "/docs")
            t.check("Swagger UI /docs доступен", st == 200)
            st, openapi = t.request("GET", "/openapi.json")
            t.check("OpenAPI JSON доступен", st == 200 and openapi["info"]["title"] == "КомфортОтдых API")

            # 2. Аналитика (seed)
            st, stats = t.request("GET", "/api/v1/stats")
            t.check("Stats totals совпадают с seed", st == 200 and stats["totals"]["countries"] == 8 and stats["totals"]["clients"] == 10 and stats["totals"]["tours"] == 12 and stats["totals"]["bookings"] == 10, str(stats))
            t.check("Stats confirmed revenue точна", stats["revenue_confirmed"] == 2621000.0, str(stats["revenue_confirmed"]))
            t.check("Stats содержит top_countries и upcoming_tours", len(stats["top_countries"]) > 0 and len(stats["upcoming_tours"]) > 0)

            # 3. Countries CRUD + поиск + фильтр + пагинация + 409/422/404
            st, data = t.request("GET", "/api/v1/countries?visa_required=false&limit=3&page=1")
            t.check("Countries фильтр по визе и пагинация", st == 200 and data["total"] == 4 and len(data["items"]) == 3 and data["pages"] == 2, str(data))

            st, data = t.request("GET", "/api/v1/countries?search=" + urllib.parse.quote("турц"))
            t.check("Countries поиск без учёта регистра (кириллица)", st == 200 and data["total"] == 1 and data["items"][0]["iso_code"] == "TR", str(data))

            st, created_country = t.request("POST", "/api/v1/countries", {
                "name": "Испания",
                "iso_code": "es",
                "region": "Европа",
                "visa_required": True,
                "currency": "eur",
                "description": "Тестовое направление",
            })
            t.check("Countries POST нормализует ISO/currency и возвращает 201", st == 201 and created_country["iso_code"] == "ES" and created_country["currency"] == "EUR", str(created_country))
            cid = created_country["id"]

            st, _ = t.request("POST", "/api/v1/countries", {
                "name": "Испания Дубль",
                "iso_code": "ES",
                "region": "Европа",
                "visa_required": True,
                "currency": "EUR",
            })
            t.check("Countries POST дубликат ISO -> 409", st == 409, str(st))

            st, _ = t.request("POST", "/api/v1/countries", {
                "name": "Невалидная",
                "iso_code": "ESP",
                "region": "Европа",
                "visa_required": False,
                "currency": "EUR",
            })
            t.check("Countries POST невалидный ISO -> 422", st == 422, str(st))

            st, updated_country = t.request("PUT", f"/api/v1/countries/{cid}", {"description": "Обновлённое описание"})
            t.check("Countries PUT обновляет запись", st == 200 and updated_country["description"] == "Обновлённое описание")

            st, ctours = t.request("GET", "/api/v1/countries/1/tours")
            t.check("Countries /{id}/tours возвращает туры Турции", st == 200 and ctours["total"] == 2)

            st, _ = t.request("DELETE", "/api/v1/countries/1")
            t.check("Countries DELETE с привязанными турами -> 409", st == 409, str(st))

            st, _ = t.request("GET", "/api/v1/countries/9999")
            t.check("Countries GET несуществующий -> 404", st == 404)

            # 4. Clients CRUD + поиск + 409/422 + bookings history
            st, data = t.request("GET", "/api/v1/clients?search=" + urllib.parse.quote("смирнов"))
            t.check("Clients поиск по ФИО (кириллица)", st == 200 and data["total"] == 1)

            st, cl_bookings = t.request("GET", "/api/v1/clients/1/bookings")
            t.check("Clients /{id}/bookings возвращает историю", st == 200 and len(cl_bookings) == 1)

            st, created_client = t.request("POST", "/api/v1/clients", {
                "full_name": "Тестовый Клиент Петрович",
                "phone": "+7 (999) 111-22-33",
                "email": "Test.Client@Example.RU",
                "passport_number": "9900 123456",
                "birth_date": "1994-05-10",
                "notes": "VIP",
            })
            t.check("Clients POST создаёт клиента и нормализует email", st == 201 and created_client["email"] == "test.client@example.ru", str(created_client))
            clid = created_client["id"]

            st, _ = t.request("POST", "/api/v1/clients", {
                "full_name": "Дубликат Email",
                "phone": "+7 (999) 000-00-00",
                "email": "test.client@example.ru",
                "passport_number": "9900 654321",
            })
            t.check("Clients POST дубликат email -> 409", st == 409, str(st))

            st, _ = t.request("POST", "/api/v1/clients", {
                "full_name": "Дубликат Паспорт",
                "phone": "+7 (999) 000-00-01",
                "email": "unique2@example.ru",
                "passport_number": "9900 123456",
            })
            t.check("Clients POST дубликат паспорта -> 409", st == 409, str(st))

            st, _ = t.request("POST", "/api/v1/clients", {
                "full_name": "Плохой Email",
                "phone": "+7 (999) 000-00-02",
                "email": "not-an-email",
                "passport_number": "9900 999999",
            })
            t.check("Clients POST невалидный email -> 422", st == 422, str(st))

            st, _ = t.request("DELETE", "/api/v1/clients/1")
            t.check("Clients DELETE с активными бронями -> 409", st == 409, str(st))

            st, _ = t.request("PUT", f"/api/v1/clients/{clid}", {"notes": "Обновлено"})
            t.check("Clients PUT обновляет запись", st == 200)

            # 5. Tours CRUD + фильтры + валидация
            st, filtered_tours = t.request("GET", "/api/v1/tours?min_price=100000&max_price=170000&status=active&sort_by=price&order=desc")
            t.check(
                "Tours фильтр по цене/статусу и сортировка DESC",
                st == 200 and filtered_tours["total"] >= 3 and filtered_tours["items"][0]["price"] >= filtered_tours["items"][-1]["price"],
                str(filtered_tours),
            )

            st, _ = t.request("POST", "/api/v1/tours", {
                "title": "Плохие даты",
                "country_id": cid,
                "city": "Барселона",
                "start_date": "2027-07-10",
                "end_date": "2027-07-01",
                "price": 100000,
                "total_seats": 5,
            })
            t.check("Tours POST end_date < start_date -> 422", st == 422, str(st))

            st, _ = t.request("POST", "/api/v1/tours", {
                "title": "Отрицательная цена",
                "country_id": cid,
                "city": "Барселона",
                "start_date": "2027-07-01",
                "end_date": "2027-07-08",
                "price": -500,
                "total_seats": 5,
            })
            t.check("Tours POST price <= 0 -> 422", st == 422, str(st))

            st, _ = t.request("POST", "/api/v1/tours", {
                "title": "Лишние свободные места",
                "country_id": cid,
                "city": "Барселона",
                "start_date": "2027-07-01",
                "end_date": "2027-07-08",
                "price": 90000,
                "total_seats": 5,
                "available_seats": 8,
            })
            t.check("Tours POST available_seats > total_seats -> 422", st == 422, str(st))

            st, created_tour = t.request("POST", "/api/v1/tours", {
                "title": "Барселона: тестовый тур",
                "country_id": cid,
                "city": "Барселона",
                "description": "Тест транзакций бронирования",
                "start_date": "2027-07-01",
                "end_date": "2027-07-08",
                "price": 100000,
                "total_seats": 3,
            })
            t.check(
                "Tours POST создаёт тур с авторасчётом длительности и мест",
                st == 201 and created_tour["duration_days"] == 7 and created_tour["available_seats"] == 3 and created_tour["status"] == "active",
                str(created_tour),
            )
            tid = created_tour["id"]

            # 6. Транзакционные бронирования: резерв, sold_out, переполнение, отмена, восстановление, удаление
            st, b1 = t.request("POST", "/api/v1/bookings", {
                "client_id": clid,
                "tour_id": tid,
                "travelers_count": 2,
                "status": "pending",
            })
            t.check("Bookings POST рассчитывает total_price = 200000", st == 201 and b1["total_price"] == 200000.0, str(b1))
            b1_id = b1["id"]

            st, tour_after_b1 = t.request("GET", f"/api/v1/tours/{tid}")
            t.check("Bookings POST уменьшает available_seats до 1", tour_after_b1["available_seats"] == 1 and tour_after_b1["status"] == "active")

            st, _ = t.request("PUT", f"/api/v1/tours/{tid}", {"total_seats": 1})
            t.check("Tours PUT total_seats < reserved -> 409", st == 409, str(st))

            st, _ = t.request("POST", "/api/v1/bookings", {
                "client_id": clid,
                "tour_id": tid,
                "travelers_count": 2,
            })
            t.check("Bookings POST превышение мест -> 409", st == 409, str(st))

            st, b2 = t.request("POST", "/api/v1/bookings", {
                "client_id": clid,
                "tour_id": tid,
                "travelers_count": 1,
                "status": "confirmed",
            })
            t.check("Bookings POST забирает последнее место", st == 201 and b2["total_price"] == 100000.0)
            b2_id = b2["id"]

            st, tour_full = t.request("GET", f"/api/v1/tours/{tid}")
            t.check("Тур автоматически переходит в sold_out при 0 местах", tour_full["available_seats"] == 0 and tour_full["status"] == "sold_out")

            st, _ = t.request("POST", "/api/v1/bookings", {
                "client_id": clid,
                "tour_id": tid,
                "travelers_count": 1,
            })
            t.check("Bookings POST на распроданный тур -> 409", st == 409)

            st, _ = t.request("POST", "/api/v1/bookings", {
                "client_id": clid,
                "tour_id": 11,  # archived tour
                "travelers_count": 1,
            })
            t.check("Bookings POST на архивный тур -> 409", st == 409)

            st, confirmed = t.request("POST", f"/api/v1/bookings/{b1_id}/confirm")
            t.check("Bookings /confirm переводит в confirmed", st == 200 and confirmed["status"] == "confirmed")

            st, cancelled = t.request("POST", f"/api/v1/bookings/{b1_id}/cancel")
            t.check("Bookings /cancel переводит в cancelled", st == 200 and cancelled["status"] == "cancelled")

            st, tour_restored = t.request("GET", f"/api/v1/tours/{tid}")
            t.check("Отмена возвращает места и статус active", tour_restored["available_seats"] == 2 and tour_restored["status"] == "active", str(tour_restored))

            st, _ = t.request("DELETE", f"/api/v1/tours/{tid}")
            t.check("Tours DELETE со связанными бронями -> 409", st == 409)

            st, _ = t.request("DELETE", f"/api/v1/bookings/{b2_id}")
            t.check("Bookings DELETE активной брони возвращает место", st == 200)
            st, tour_after_del = t.request("GET", f"/api/v1/tours/{tid}")
            t.check("После удаления b2 все 3 места снова свободны", tour_after_del["available_seats"] == 3)

            st, _ = t.request("DELETE", f"/api/v1/bookings/{b1_id}")
            t.check("Bookings DELETE отменённой брони не добавляет лишние места", st == 200)
            st, tour_final = t.request("GET", f"/api/v1/tours/{tid}")
            t.check("Места не превысили total_seats (3)", tour_final["available_seats"] == 3)

            # Очистка созданных сущностей в правильном порядке FK
            st, _ = t.request("DELETE", f"/api/v1/tours/{tid}")
            t.check("Tours DELETE без броней -> 200", st == 200)
            st, _ = t.request("DELETE", f"/api/v1/clients/{clid}")
            t.check("Clients DELETE без броней -> 200", st == 200)
            st, _ = t.request("DELETE", f"/api/v1/countries/{cid}")
            t.check("Countries DELETE без туров -> 200", st == 200)

            print(f"\nУСПЕШНО: все {t.passed} проверок пройдены без ошибок!")
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    run_tests()
