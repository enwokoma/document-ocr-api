"""Request authentication helpers.

Every document endpoint needs a signed, recent request. `OCR_AUTH_DISABLED=1`
turns that off for local development only; nothing else does, so a deployment
that forgets its secret refuses requests instead of serving everyone.
"""

import hashlib
import hmac
import os
import time
from functools import wraps

from flask import jsonify, request

REQUEST_EXPIRY_SECONDS = 60
# Values published in this repository are not secrets.
_PUBLISHED_SECRETS = {
    "",
    "dev-secret-change-in-production",
    "change-this-in-production",
    "your-ocr-secret-key-here-change-in-production",
}


def _refuse(message: str, status: int):
    return jsonify({"success": False, "message": message}), status


def verify_hmac(f):
    """Decorate a Flask route with timestamped HMAC verification."""

    @wraps(f)
    def decorated(*args, **kwargs):
        """Run the route after authentication succeeds."""
        if os.environ.get("OCR_AUTH_DISABLED") == "1":
            return f(*args, **kwargs)

        secret = os.environ.get("OCR_SECRET_KEY", "").strip()
        if secret in _PUBLISHED_SECRETS:
            return _refuse("Service is not configured: set OCR_SECRET_KEY", 503)

        timestamp = request.headers.get("X-Timestamp")
        signature = request.headers.get("X-Signature")
        if not timestamp or not signature:
            return _refuse("Unauthorized: Missing authentication headers", 401)

        try:
            request_time = int(timestamp)
        except ValueError:
            return _refuse("Unauthorized: Invalid timestamp", 401)
        if abs(time.time() - request_time) > REQUEST_EXPIRY_SECONDS:
            return _refuse("Unauthorized: Request expired", 401)

        payload = f"{timestamp}.{request.path}"
        expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature.encode("utf-8"), expected.encode("utf-8")):
            return _refuse("Unauthorized: Invalid signature", 401)

        return f(*args, **kwargs)

    return decorated
