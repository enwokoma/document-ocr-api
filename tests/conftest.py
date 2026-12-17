"""Extraction tests call the endpoints unsigned; test_auth.py covers signing."""

import os

os.environ.setdefault("OCR_AUTH_DISABLED", "1")
