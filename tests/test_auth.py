"""Request signing is enforced unless a developer turns it off."""

import hashlib
import hmac
import time

import pytest

from app import app

SECRET = "a-test-only-secret"
PATH = "/api/utility-bill"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("OCR_AUTH_DISABLED", raising=False)
    monkeypatch.setenv("OCR_SECRET_KEY", SECRET)
    return app.test_client()


def signed(timestamp=None, *, secret=SECRET, path=PATH):
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    signature = hmac.new(secret.encode(), f"{stamp}.{path}".encode(), hashlib.sha256).hexdigest()
    return {"X-Timestamp": stamp, "X-Signature": signature}


def test_unsigned_requests_are_refused(client):
    assert client.post(PATH).status_code == 401


def test_signed_requests_reach_the_reader(client):
    assert client.post(PATH, headers=signed()).status_code == 400


@pytest.mark.parametrize(
    "headers",
    [
        signed(secret="wrong"),
        signed(path="/api/passport"),
        signed(time.time().__int__() - 3600),
        {"X-Timestamp": "x", "X-Signature": "y"},
    ],
)
def test_bad_signatures_are_refused(client, headers):
    assert client.post(PATH, headers=headers).status_code == 401


@pytest.mark.parametrize(
    "secret",
    ["", "dev-secret-change-in-production", "change-this-in-production", "your-ocr-secret-key-here-change-in-production"],
)
def test_a_missing_or_published_secret_refuses_everything(client, monkeypatch, secret):
    monkeypatch.setenv("OCR_SECRET_KEY", secret)
    assert client.post(PATH, headers=signed(secret=secret)).status_code == 503


def test_health_check_needs_no_signature(client):
    assert client.get("/").status_code == 200
