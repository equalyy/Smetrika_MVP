"""Хранение корзин посетителей Vercel в PostgreSQL.

В PostgreSQL у каждого браузера своя запись. Для расчёта на время запроса
восстанавливаем её таблицы в SQLite в памяти. Серверный диск не используется.
"""

import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit

import psycopg
from flask import Response, g, request, session
from psycopg.types.json import Jsonb

# Порядок учитывает внешние ключи. Имена таблиц задаёт только приложение.
TABLES = (
    "products",
    "stores",
    "baskets",
    "items",
    "prices",
    "exchange_rates",
    "orders",
    "order_lines",
    "metadata",
)
MAX_STATE_BYTES = 4 * 1024 * 1024


# Neon передаёт DATABASE_URL, Supabase может передать POSTGRES_URL.
# Секрет берётся из настроек проекта или получается из закрытой строки подключения.
# Один и тот же ключ нужен всем функциям для проверки cookie и подписей форм.
def online_settings():
    url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
    key = os.getenv("SECRET_KEY")
    if not key and url:
        key = hmac.digest(url.encode(), b"smetrika/flask-session/v1", "sha256")
    return {
        "ONLINE": True,
        "DATABASE_URL": url,
        "DATABASE": ":memory:",
        "SECRET_KEY": key or secrets.token_bytes(32),
        "SESSION_COOKIE_NAME": "__Host-smetrika",
        "SESSION_COOKIE_SECURE": True,
        "SESSION_COOKIE_HTTPONLY": True,
        "PERMANENT_SESSION_LIFETIME": timedelta(days=180),
        "MAX_CONTENT_LENGTH": 4 * 1024 * 1024,
    }


# Соединение живёт только во время чтения или записи. Подходит для пула Neon
# и транзакционного пула Supabase, который не поддерживает подготовленные запросы.
def connect(url):
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "pgbouncer"]
    dsn = parts._replace(query=urlencode(query)).geturl()
    # Локальный интеграционный тест использует Unix-сокет PostgreSQL.
    # Для удалённой базы сохраняем строгую проверку TLS, если её требует провайдер.
    ssl = dict(query).get("sslmode")
    if ssl not in {"verify-ca", "verify-full"}:
        ssl = "require" if parts.hostname else "disable"
    return psycopg.connect(dsn, connect_timeout=7, prepare_threshold=None, sslmode=ssl)


# Создаём закрытую схему один раз. Блокировка защищает от двух первых запросов
# одновременно. SQL-редактор в панели сервиса для установки не требуется.
def load_state(url, owner):
    with connect(url) as conn:
        try:
            row = conn.execute(
                "SELECT revision, payload FROM smetrika.workspaces WHERE owner = %s",
                (owner,),
            ).fetchone()
        except psycopg.errors.UndefinedTable:
            conn.rollback()
            conn.execute("SELECT pg_advisory_xact_lock(7359018175)")
            conn.execute("CREATE SCHEMA IF NOT EXISTS smetrika")
            conn.execute("REVOKE ALL ON SCHEMA smetrika FROM PUBLIC")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS smetrika.workspaces (
                    owner TEXT PRIMARY KEY,
                    revision BIGINT NOT NULL,
                    payload JSONB NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)
            row = conn.execute(
                "SELECT revision, payload FROM smetrika.workspaces WHERE owner = %s",
                (owner,),
            ).fetchone()
    return row or (0, None)


# Только один из параллельных запросов может заменить одну и ту же версию.
# При конфликте браузер получит 409 вместо потери более свежих данных.
def save_state(url, owner, revision, payload):
    with connect(url) as conn:
        if revision == 0:
            result = conn.execute(
                """INSERT INTO smetrika.workspaces (owner, revision, payload)
                   VALUES (%s, 1, %s) ON CONFLICT (owner) DO NOTHING""",
                (owner, Jsonb(payload)),
            )
        else:
            result = conn.execute(
                """UPDATE smetrika.workspaces
                   SET payload = %s, revision = revision + 1, updated_at = now()
                   WHERE owner = %s AND revision = %s""",
                (Jsonb(payload), owner, revision),
            )
        return result.rowcount == 1


# В базе сохраняем только значения строк, включая ID и служебную отметку
# подтверждения очистки. Входящие файлы по-прежнему проверяет data_transfer.py.
def restore(db, payload):
    if payload.get("version") != 1:
        raise ValueError("Неизвестная версия данных")
    with db:
        for table in TABLES:
            rows = payload[table]
            if rows:
                placeholders = ",".join("?" for _ in rows[0])
                db.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)


def snapshot(db):
    return {
        "version": 1,
        **{
            table: [tuple(row) for row in db.execute(f"SELECT * FROM {table}")]
            for table in TABLES
        },
    }


# Ошибки подключения не раскрывают пароль и не требуют повторного запроса
# к базе через общий шаблон. Не показываем прежнее сообщение об успехе.
def unavailable(text, status=503):
    session.pop("_flashes", None)
    return Response(
        f'<!doctype html><html lang="ru"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Сметрика</title><body style="background:#080808;color:#eee;'
        'font:18px/1.6 system-ui;max-width:38em;margin:12vh auto;padding:24px">'
        f'<h1>Сметрика</h1><p>{text}</p><a style="color:inherit" href="/">'
        "Вернуться на главную</a></body></html>",
        status=status,
        headers={"Cache-Control": "private, no-store"},
    )


# У каждого посетителя случайный идентификатор в подписанной cookie.
# Указание чужого номера корзины в URL не меняет выбранный набор данных.
def register_cloud(app, db, seed):
    url = app.config["DATABASE_URL"]
    app.config["DEMO_ONLY"] = not url

    @app.before_request
    def open_workspace():
        if request.endpoint in (None, "static", "health"):
            return
        if not url and request.method == "POST":
            return unavailable("Доступен просмотр примера. Сохранение отключено.", 403)
        if request.method == "POST" and "workspace" not in session:
            return unavailable(
                "Сеанс истёк. Обновите страницу и повторите действие.", 400
            )
        payload = None
        if url:
            if "workspace" not in session:
                session["workspace"] = secrets.token_hex(32)
                session.permanent = True
            g.owner = hashlib.sha256(session["workspace"].encode()).hexdigest()
            try:
                g.revision, payload = load_state(url, g.owner)
            except (psycopg.Error, ValueError):
                return unavailable("Нет связи с хранилищем. Попробуйте позже.")
        conn = db()
        if payload is None:
            seed(conn)
        else:
            restore(conn, payload)
        g.loaded_changes = conn.total_changes

    @app.after_request
    def persist_workspace(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "private, no-store"
        if not (
            url
            and request.method == "POST"
            and response.status_code < 400
            and "loaded_changes" in g
            and db().total_changes != g.loaded_changes
        ):
            return response
        payload = snapshot(db())
        if len(json.dumps(payload, ensure_ascii=False).encode()) > MAX_STATE_BYTES:
            return unavailable(
                "Превышен объём хранилища 4 МБ. Изменения не сохранены.", 413
            )
        try:
            if not save_state(url, g.owner, g.revision, payload):
                return unavailable(
                    "Данные изменились в другой вкладке. Обновите страницу и повторите действие.",
                    409,
                )
        except (psycopg.Error, ValueError):
            return unavailable(
                "Не удалось подтвердить запись. Проверьте данные после восстановления связи."
            )
        return response
