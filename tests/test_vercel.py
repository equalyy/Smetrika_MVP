"""Проверка точки входа Vercel, разделения данных и отказов хранилища."""

import hashlib
import json
import os

import psycopg
import pytest
from flask import Flask

import cloud_storage
from app import app, create_app
from cloud_storage import online_settings


def online(monkeypatch, url=None):
    """Настройки независимы от переменных окружения рабочей базы."""
    for name in ("DATABASE_URL", "POSTGRES_URL", "SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    if url:
        monkeypatch.setenv("DATABASE_URL", url)
    return create_app({**online_settings(), "TESTING": True})


def post(client, route, **fields):
    with client.session_transaction() as state:
        csrf = state["csrf"]
    return client.post(route, data={"csrf": csrf, **fields})


def test_vercel_entrypoint_and_demo(monkeypatch, tmp_path):
    assert isinstance(app, Flask)
    monkeypatch.setenv("BASKET_DATABASE", str(tmp_path / "never-created.sqlite3"))
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", "1234abcd" * 5)
    client = online(monkeypatch).test_client()
    page = client.get("/")
    assert not list(tmp_path.iterdir())
    assert page.status_code == 200 and "Только просмотр" in page.text
    assert "1\u202f819,00" in page.text
    assert "no-store" in page.headers["Cache-Control"]
    health = client.get("/health").json
    assert health == {"application": "smetrika", "mode": "demo", "revision": "1234abc"}
    assert client.get("/static/images/smetrika-hero.webp").status_code == 200
    assert client.get("/dynamics").status_code == 200
    assert len(json.loads(client.get("/transfer/export/json").data)["prices"]) == 145
    assert post(client, "/prices", action="store", name="Новый").status_code == 403
    assert post(client, "/data/reset/prepare").status_code == 403


def test_storage_failure_is_not_an_empty_basket(monkeypatch):
    def offline(*args):
        raise psycopg.OperationalError("private connection details")

    monkeypatch.setattr(cloud_storage, "load_state", offline)
    client = online(monkeypatch, "postgresql://test:test@invalid/db").test_client()
    r = client.get("/")
    assert r.status_code == 503
    assert "private connection details" not in r.text
    assert "no-store" in r.headers["Cache-Control"]
    assert client.get("/static/style.css").status_code == 200


def test_no_success_message_on_failed_save(monkeypatch):
    monkeypatch.setattr(cloud_storage, "load_state", lambda *args: (0, None))
    monkeypatch.setattr(cloud_storage, "save_state", lambda *args: False)
    client = online(monkeypatch, "postgresql://test:test@invalid/db").test_client()
    client.get("/")
    assert client.post("/baskets", data={"action": "create"}).status_code == 400
    r = post(client, "/baskets", action="create", name="На неделю")
    assert r.status_code == 409
    assert "Корзина создана" not in client.get("/baskets").text
    monkeypatch.setattr(cloud_storage, "MAX_STATE_BYTES", 10)
    r = post(client, "/baskets", action="create", name="На месяц")
    assert r.status_code == 413


# Проверка с настоящим PostgreSQL запускается только при явном указании тестовой БД.
@pytest.mark.skipif(
    not os.getenv("SMETRIKA_TEST_DATABASE_URL"), reason="Нужна тестовая PostgreSQL"
)
def test_postgres_isolation_and_restart(monkeypatch):
    url = os.environ["SMETRIKA_TEST_DATABASE_URL"]
    site = online(monkeypatch, url)
    first, other = site.test_client(), site.test_client()
    page = first.get("/")
    assert page.status_code == 200
    assert "Только просмотр" not in page.text
    assert all(
        flag in page.headers["Set-Cookie"]
        for flag in ("Secure", "HttpOnly", "SameSite=Lax")
    )
    assert (
        post(first, "/baskets", action="create", name="Моя корзина").status_code == 302
    )
    assert "Моя корзина" in first.get("/baskets").text
    assert "Моя корзина" not in other.get("/baskets").text
    assert (
        post(other, "/baskets", action="create", name="Другая корзина").status_code
        == 302
    )
    # Новый процесс с тем же ключом загружает изменения после закрытия сервера.
    new = online(monkeypatch, url).test_client()
    cookie = site.config["SESSION_COOKIE_NAME"]
    new.set_cookie(cookie, first.get_cookie(cookie).value)
    assert "Моя корзина" in new.get("/baskets").text
    assert "Другая корзина" not in new.get("/baskets").text
    assert post(new, "/baskets", action="delete", basket_id="1").status_code == 302
    assert "Корзина для графиков" not in first.get("/baskets").text
    assert "Корзина для графиков" in other.get("/baskets").text
    # Проверяем конфликт двух записей одного посетителя на старой версии.
    with new.session_transaction() as session:
        owner = hashlib.sha256(session["workspace"].encode()).hexdigest()
    revision, payload = cloud_storage.load_state(url, owner)
    assert revision == 2 and payload["baskets"] == [[2, "Моя корзина"]]
    assert not cloud_storage.save_state(url, owner, revision - 1, payload)
    assert not cloud_storage.save_state(url, owner, 0, payload)
