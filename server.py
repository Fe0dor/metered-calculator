import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

DB = Path(os.environ.get("DATABASE_PATH", "data/calculator.db"))
STATIC = Path(__file__).parent / "static"
ASSETS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/cat.jpeg": ("cat.jpeg", "image/jpeg"),
}
NUMBER = re.compile(r"-?[0-9]{1,14}(?:\.[0-9]{1,10})?")
STARTING_CREDITS = 10
PRICE = 1
TOP_UP_PACKAGES = (10, 25, 50)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def connect():
    db = sqlite3.connect(DB, timeout=3)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS wallets (
                token TEXT PRIMARY KEY,
                balance INTEGER NOT NULL CHECK (balance >= 0)
            );
            CREATE TABLE IF NOT EXISTS receipts (
                token TEXT REFERENCES wallets(token),
                request_id TEXT NOT NULL,
                expression TEXT NOT NULL,
                result TEXT NOT NULL,
                balance INTEGER NOT NULL,
                PRIMARY KEY (token, request_id)
            );
            CREATE TABLE IF NOT EXISTS top_ups (
                token TEXT NOT NULL REFERENCES wallets(token),
                request_id TEXT NOT NULL,
                credits INTEGER NOT NULL,
                balance INTEGER NOT NULL,
                PRIMARY KEY (token, request_id)
            );
        """)
        db.execute("UPDATE wallets SET balance=? WHERE balance=0", (STARTING_CREDITS,))


def balance(db, token):
    row = db.execute("SELECT balance FROM wallets WHERE token = ?", (token,)).fetchone()
    if row is None:
        raise ApiError(401, "Кошелёк не найден.")
    return row[0]


def expression(body):
    values = [body.get(key) for key in ("left", "right")]
    if not all(isinstance(v, str) and NUMBER.fullmatch(v) for v in values):
        raise ApiError(400, "Введите два числа: до 14 цифр перед точкой и до 10 после.")
    left, right = map(Decimal, values)
    op = body.get("operator")
    if op == "+":
        result = left + right
    elif op == "-":
        result = left - right
    elif op == "*":
        result = left * right
    elif op == "/":
        if right == 0:
            raise ApiError(400, "На ноль делить нельзя.")
        result = left / right
    else:
        raise ApiError(400, "Выберите операцию +, -, * или /.")
    rendered = format(result, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return json.dumps([*values, op]), rendered if result else "0"


def idempotency_key(request_id):
    try:
        return str(UUID(request_id or ""))
    except ValueError:
        raise ApiError(400, "В заголовке Idempotency-Key нужен UUID.") from None


def calculate(db, token, body, request_id):
    key = idempotency_key(request_id)
    signature, result = expression(body)
    db.execute("BEGIN IMMEDIATE")
    available = balance(db, token)
    receipt = db.execute(
        "SELECT expression, result, balance FROM receipts WHERE token=? AND request_id=?",
        (token, key),
    ).fetchone()
    if receipt:
        if signature != receipt[0]:
            raise ApiError(409, "Этот ключ уже использован для другого расчёта.")
        return {"result": receipt[1], "balance": receipt[2], "cost": PRICE}
    if available < PRICE:
        raise ApiError(402, "Кредиты закончились.")
    remaining = available - PRICE
    db.execute("UPDATE wallets SET balance=? WHERE token=?", (remaining, token))
    db.execute("INSERT INTO receipts VALUES (?, ?, ?, ?, ?)", (token, key, signature, result, remaining))
    return {"result": result, "balance": remaining, "cost": PRICE}


def top_up(db, token, request_id, credits):
    key = idempotency_key(request_id)
    if type(credits) is not int or credits not in TOP_UP_PACKAGES:
        raise ApiError(400, "Выберите пакет на 10, 25 или 50 кредитов.")
    db.execute("BEGIN IMMEDIATE")
    available = balance(db, token)
    receipt = db.execute(
        "SELECT credits, balance FROM top_ups WHERE token=? AND request_id=?",
        (token, key),
    ).fetchone()
    if receipt is not None:
        if receipt[0] != credits:
            raise ApiError(409, "Этот ключ уже использован для другого пакета.")
        return {"credits": receipt[0], "balance": receipt[1]}
    if available != 0:
        raise ApiError(409, "Пополнение доступно, когда кредиты закончились.")
    db.execute("UPDATE wallets SET balance=? WHERE token=?", (credits, token))
    db.execute("INSERT INTO top_ups VALUES (?, ?, ?, ?)", (token, key, credits, credits))
    return {"credits": credits, "balance": credits}


class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, payload, mime="application/json"):
        if mime == "application/json":
            payload = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime if mime.startswith("image/") else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def json_body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ApiError(400, "Требуется JSON до 2048 байт.")
            body = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            raise ApiError(400, "Проверьте формат JSON.") from None
        if not isinstance(body, dict):
            raise ApiError(400, "Требуется JSON-объект.")
        return body

    def dispatch(self):
        path = urlsplit(self.path).path
        if self.command == "GET" and path in ASSETS:
            name, mime = ASSETS[path]
            self.send_data(200, (STATIC / name).read_bytes(), mime)
            return
        with closing(connect()) as db:
            with db:
                status, payload = self.api(db, path)
        self.send_data(status, payload)

    def api(self, db, path):
        route = self.command, path
        if route == ("GET", "/health"):
            # Probe both schema and write access without retaining a wallet.
            db.execute("INSERT INTO wallets VALUES (?, 0)", (secrets.token_urlsafe(32),))
            db.execute("SELECT result FROM receipts LIMIT 0")
            db.execute("SELECT credits FROM top_ups LIMIT 0")
            db.rollback()
            return 200, {"status": "ready"}
        if route == ("POST", "/wallets"):
            token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO wallets VALUES (?, ?)", (token, STARTING_CREDITS))
            return 201, {"token": token, "balance": STARTING_CREDITS}
        auth = self.headers.get("Authorization", "")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        if route == ("GET", "/wallet"):
            return 200, {"balance": balance(db, token)}
        if route == ("POST", "/wallet/top-up"):
            # Older clients omit the body for the original 10-credit package.
            credits = 10
            if self.headers.get("Transfer-Encoding"):
                raise ApiError(400, "Передайте JSON с выбранным пакетом.")
            if self.headers.get("Content-Length", "0") != "0":
                body = self.json_body()
                if body.keys() != {"credits"}:
                    raise ApiError(400, "Передайте только размер пакета в поле credits.")
                credits = body["credits"]
            return 200, top_up(db, token, self.headers.get("Idempotency-Key"), credits)
        if route == ("POST", "/calculate"):
            return 200, calculate(db, token, self.json_body(), self.headers.get("Idempotency-Key"))
        raise ApiError(404, "Адрес не найден.")

    def do_GET(self):
        try:
            self.dispatch()
        except ApiError as exc:
            self.send_data(exc.status, {"error": str(exc)})
        except sqlite3.Error:
            self.log_error("SQLite unavailable")
            self.send_data(503, {"error": "Хранилище временно недоступно."})

    do_POST = do_GET


if __name__ == "__main__":
    initialize()
    port = int(os.environ.get("PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
