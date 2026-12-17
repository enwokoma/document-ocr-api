"""Documents are read one at a time, so a burst of uploads can't exhaust memory."""

import threading
import time
from io import BytesIO

from PIL import Image

import src.api.routes as routes
from app import app


def test_simultaneous_uploads_wait_their_turn(monkeypatch):
    running, most = 0, 0

    def slow_read(*_args, **_kwargs):
        nonlocal running, most
        running += 1
        most = max(most, running)
        time.sleep(0.03)
        running -= 1
        return {"success": True}

    monkeypatch.setattr(routes, "extract_bank_statement_data", slow_read)
    image = BytesIO()
    Image.new("RGB", (20, 20)).save(image, "PNG")
    statuses = []

    def upload():
        body = {"file": (BytesIO(image.getvalue()), "statement.png")}
        statuses.append(app.test_client().post("/api/bank-statement", data=body).status_code)

    uploads = [threading.Thread(target=upload) for _ in range(4)]
    for thread in uploads:
        thread.start()
    for thread in uploads:
        thread.join()

    assert statuses == [200] * 4
    assert most == 1
