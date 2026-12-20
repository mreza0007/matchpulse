"""Authenticated Mini App requests. Never log the signed query string."""
import hashlib
import hmac
import json
import os
import threading
import time
from collections import OrderedDict
from urllib.parse import parse_qsl

from fastapi import HTTPException, Request, Response

_LOCK = threading.Lock()
_BUCKETS = OrderedDict()


def verified_user(raw, token, now):
    if not raw or len(raw) > 8192 or not token:
        raise ValueError("Missing credentials")
    fields = parse_qsl(raw, keep_blank_values=True, strict_parsing=True,
                       max_num_fields=40, errors="strict")
    values = dict(fields)
    if len(fields) != len(values) or any("\n" in k or "=" in k for k in values):
        raise ValueError("Invalid fields")
    signature = values.pop("hash", "")
    check = "\n".join(f"{key}={values[key]}" for key in sorted(values))
    secret = hmac.digest(b"WebAppData", token.encode(), hashlib.sha256)
    if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), signature):
        raise ValueError("Invalid signature")
    if not -30 <= now - int(values["auth_date"]) <= 21600:
        raise ValueError("Expired session")
    user = json.loads(values["user"])
    if type(user["id"]) is not int or not 0 < user["id"] < 2**53:
        raise ValueError("Invalid user")
    return user


def principal(request):
    try:
        return verified_user(request.headers.get("X-Telegram-Init-Data"), os.getenv("BOT_TOKEN"), time.time())
    except (ValueError, KeyError, TypeError, RecursionError):
        raise HTTPException(401, "Reopen the Mini App in Telegram") from None


def admin(uid):
    return str(uid) in os.getenv("MATCHPULSE_ADMIN_IDS", "").replace(" ", "").split(",")


def limit(key, maximum):
    now = time.monotonic()
    with _LOCK:
        start, count = _BUCKETS.pop(key, (now, 0))
        if now - start >= 60:
            start, count = now, 0
        _BUCKETS[key] = (start, count + 1)
        if len(_BUCKETS) > 10000:
            _BUCKETS.popitem(last=False)
        if count >= maximum:
            raise HTTPException(429, "Too many requests", headers={"Retry-After": "60"})


async def authorize(request: Request, response: Response):
    path = request.scope["route"].path
    if path == "/users" or path.startswith("/test-"):
        raise HTTPException(404)
    if not (path.startswith(("/user", "/favorite", "/reminder", "/prediction", "/news/favorites"))
            and path != "/prediction-leaderboard"):
        return
    user = principal(request)
    uid = user["id"]
    request.state.user = user
    response.headers["Cache-Control"] = "private, no-store"
    supplied = request.path_params.get("telegram_id")
    if request.method in {"POST", "DELETE", "PUT", "PATCH"}:
        try:
            payload = await request.json()
        except ValueError:
            raise HTTPException(422, "Invalid JSON") from None
        if isinstance(payload, dict):
            supplied = payload.get("telegram_id", supplied)
    if supplied is not None and str(supplied) != str(uid):
        raise HTTPException(403, "User mismatch")
    if path.startswith("/user/admin") and not admin(uid):
        raise HTTPException(403, "Admin required")
    write = request.method != "GET"
    limit((uid, write), 45 if write else 180)
