"""Gunicorn settings for the container.

One process, so the OCR models are in memory once. Pages are read one at a
time; the extra threads keep the health check answering meanwhile.
"""

bind = "0.0.0.0:5005"
workers = 1
threads = 4
timeout = 120
# /dev/shm, so the container can run with a read-only filesystem.
worker_tmp_dir = "/dev/shm"


def post_worker_init(_worker):
    """Load the OCR models before the first customer waits for them."""
    from src.core.ocr_engine import get_document_engine

    get_document_engine().warmup()
