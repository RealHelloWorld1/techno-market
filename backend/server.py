#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TechnoMarket — backend (без сторонних библиотек, только стандартный Python).
Запуск:   py server.py
Открыть:  http://localhost:8800

Что это даёт (в отличие от версии в одном HTML-файле):
  • ОБЩАЯ база данных для всех посетителей (файл db.json), а не память браузера.
  • Реальные аккаунты: вход с любого устройства в сети по одному номеру.
  • Заказы, оставленные покупателем, видит владелец с ЛЮБОГО компьютера.
  • REST API, к которому может обращаться фронтенд (index.html) или мобильное приложение.

Чего здесь ПОКА нет (нужны сторонние сервисы и ключи — помечено TODO):
  • Настоящие SMS  → интеграция Eskiz.uz / Play Mobile (сейчас код возвращается в ответе, как демо).
  • Реальная оплата → интеграция Payme / Click / Uzum Bank (сейчас заглушка).
  • Хеширование паролей и HTTPS для продакшена.
"""

import json
import os
import http.server
import socketserver
import secrets
import time
import urllib.parse

PORT = 8800
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SITE_DIR = os.path.dirname(BASE_DIR)          # папка techno-market (где лежит index.html)
DB_PATH = os.path.join(BASE_DIR, "db.json")

# ──────────────────────────── База данных (JSON-файл) ────────────────────────────

def default_db():
    return {
        "users": [
            {"phone": "+998900000000", "name": "Владелец", "role": "owner", "coins": 0, "spent": 0},
        ],
        "products": [
            {"id": 1, "name": "Смартфон Samsung Galaxy S25 256 ГБ", "cat": "phones",
             "price": 12990000, "old": 14990000, "rating": 4.8, "qty": 30, "emoji": "📱"},
            {"id": 2, "name": "Смартфон iPhone 16 Pro 128 ГБ", "cat": "phones",
             "price": 16490000, "old": 17990000, "rating": 4.9, "qty": 18, "emoji": "📱"},
            {"id": 3, "name": "Наушники Apple AirPods Pro 2", "cat": "audio",
             "price": 2890000, "old": 3290000, "rating": 4.9, "qty": 40, "emoji": "🎧"},
        ],
        "orders": [],
        "codes": {},      # phone -> {"code": "1234", "exp": ts}
        "tokens": {},     # token -> phone
    }

def load_db():
    if not os.path.exists(DB_PATH):
        save_db(default_db())
    with open(DB_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_db(db):
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)

# ──────────────────────────── Помощники ────────────────────────────

def user_by_token(db, token):
    phone = db["tokens"].get(token or "")
    if not phone:
        return None
    return next((u for u in db["users"] if u["phone"] == phone), None)

def next_id(items):
    return (max((i.get("id", 0) for i in items), default=0)) + 1

# ──────────────────────────── HTTP-обработчик ────────────────────────────

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=SITE_DIR, **kwargs)

    # чтобы фронтенд с другого порта мог обращаться к API
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self._cors()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _token(self):
        auth = self.headers.get("Authorization", "")
        return auth.replace("Bearer ", "").strip()

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/api/"):
            return self.api("GET")
        # всё остальное — отдаём статические файлы сайта (index.html и т.д.)
        return super().do_GET()

    def do_POST(self):
        return self.api("POST")

    def do_PUT(self):
        return self.api("PUT")

    def do_DELETE(self):
        return self.api("DELETE")

    # ──────────────────────────── API-маршруты ────────────────────────────

    def api(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        db = load_db()
        body = self._body() if method in ("POST", "PUT", "DELETE") else {}
        me = user_by_token(db, self._token())

        # --- Авторизация по телефону ---
        if path == "/api/auth/request-code" and method == "POST":
            phone = (body.get("phone") or "").strip()
            if not phone:
                return self._json({"error": "Нужен номер телефона"}, 400)
            code = str(secrets.randbelow(9000) + 1000)
            db["codes"][phone] = {"code": code, "exp": time.time() + 300}
            save_db(db)
            # TODO: здесь отправить настоящий SMS через Eskiz.uz / Play Mobile.
            # Пока возвращаем код прямо в ответе (демо-режим).
            return self._json({"ok": True, "demo_code": code,
                               "note": "В демо код возвращается тут. В проде — приходит SMS."})

        if path == "/api/auth/verify" and method == "POST":
            phone = (body.get("phone") or "").strip()
            code = (body.get("code") or "").strip()
            rec = db["codes"].get(phone)
            if not rec or rec["code"] != code or rec["exp"] < time.time():
                return self._json({"error": "Неверный или просроченный код"}, 401)
            user = next((u for u in db["users"] if u["phone"] == phone), None)
            if not user:
                user = {"phone": phone, "name": (body.get("name") or "Покупатель"),
                        "role": "user", "coins": 0, "spent": 0}
                db["users"].append(user)
            token = secrets.token_hex(16)
            db["tokens"][token] = phone
            db["codes"].pop(phone, None)
            save_db(db)
            return self._json({"token": token, "user": user})

        # --- Товары ---
        if path == "/api/products" and method == "GET":
            return self._json(db["products"])

        if path == "/api/products" and method == "POST":
            if not me or me["role"] not in ("owner", "sadmin", "seller"):
                return self._json({"error": "Только для персонала"}, 403)
            p = body
            p["id"] = next_id(db["products"])
            db["products"].append(p)
            save_db(db)
            return self._json(p, 201)

        # --- Заказы ---
        if path == "/api/orders" and method == "GET":
            if not me:
                return self._json({"error": "Нужен вход"}, 401)
            if me["role"] in ("owner", "sadmin", "jadmin"):
                return self._json(db["orders"])          # персонал видит все заказы
            return self._json([o for o in db["orders"] if o.get("user") == me["phone"]])

        if path == "/api/orders" and method == "POST":
            if not me:
                return self._json({"error": "Нужен вход"}, 401)
            order = {
                "id": int(time.time()) % 1000000,
                "user": me["phone"],
                "items": body.get("items", []),
                "total": body.get("total", 0),
                "addr": body.get("addr", ""),
                "status": "Новый",
                "ts": time.time(),
            }
            db["orders"].insert(0, order)
            # кэшбек 1% + учёт потраченного
            me["spent"] = me.get("spent", 0) + order["total"]
            me["coins"] = me.get("coins", 0) + order["total"] // 100
            save_db(db)
            # TODO: здесь инициировать оплату через Payme / Click.
            return self._json(order, 201)

        if path.startswith("/api/orders/") and method == "PUT":
            if not me or me["role"] not in ("owner", "sadmin", "jadmin"):
                return self._json({"error": "Только для персонала"}, 403)
            oid = int(path.rsplit("/", 1)[-1])
            order = next((o for o in db["orders"] if o["id"] == oid), None)
            if not order:
                return self._json({"error": "Заказ не найден"}, 404)
            order["status"] = body.get("status", order["status"])
            save_db(db)
            return self._json(order)

        # --- Оплата (заглушка) ---
        if path == "/api/pay" and method == "POST":
            # TODO: интеграция с Payme (payme.uz) или Click (click.uz):
            #   1) создать транзакцию в их API,
            #   2) вернуть ссылку на оплату,
            #   3) обработать вебхук о статусе платежа.
            return self._json({"ok": True, "status": "demo",
                               "note": "Заглушка. Для реальной оплаты нужен договор с Payme/Click."})

        return self._json({"error": "Неизвестный маршрут: " + path}, 404)


def main():
    load_db()  # создаст db.json, если его нет
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("", PORT), Handler) as httpd:
        print("=" * 56)
        print("  TechnoMarket backend запущен")
        print("  Открой сайт:   http://localhost:%d" % PORT)
        print("  API товаров:   http://localhost:%d/api/products" % PORT)
        print("  База данных:   %s" % DB_PATH)
        print("  Остановить:    Ctrl+C")
        print("=" * 56)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nОстановлено.")


if __name__ == "__main__":
    main()
