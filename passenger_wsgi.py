"""Passenger WSGI adapter for python-telegram-bot webhook delivery.

Configure BOT_TOKEN, AUTHORIZED_USER_IDS, WEBHOOK_URL and WEBHOOK_SECRET
in the hosting control panel. WEBHOOK_URL must be the full public HTTPS URL
ending in the configured WEBHOOK_PATH (default: /telegram).
"""
import asyncio
import hmac
import json
import logging
import os
import threading
from wsgiref.util import setup_testing_defaults

from telegram import Update
from telegram.ext import Application

from main import (
    add,
    portfolio,
    remove,
    scan,
    start,
    status,
    symbol,
    tsetmc_test,
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("smarttrade.passenger")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
AUTHORIZED_USER_IDS = os.getenv("AUTHORIZED_USER_IDS", "").strip()
WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
WEBHOOK_PATH = os.getenv("WEBHOOK_PATH", "/telegram").strip() or "/telegram"
if not WEBHOOK_PATH.startswith("/"):
    WEBHOOK_PATH = "/" + WEBHOOK_PATH

_application = None
_loop = None
_ready = threading.Event()
_start_error = None
_start_lock = threading.Lock()


def _build_application():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is not configured")
    if not AUTHORIZED_USER_IDS:
        raise RuntimeError("AUTHORIZED_USER_IDS is not configured")
    if not WEBHOOK_URL.startswith("https://"):
        raise RuntimeError("WEBHOOK_URL must be a public HTTPS URL")
    if not WEBHOOK_SECRET or len(WEBHOOK_SECRET) < 16:
        raise RuntimeError("WEBHOOK_SECRET must contain at least 16 characters")

    app = Application.builder().token(BOT_TOKEN).build()
    for command, handler in (
        ("start", start),
        ("status", status),
        ("tsetmc_test", tsetmc_test),
        ("add", add),
        ("remove", remove),
        ("portfolio", portfolio),
        ("symbol", symbol),
        ("scan", scan),
    ):
        from telegram.ext import CommandHandler
        app.add_handler(CommandHandler(command, handler))
    return app


async def _initialize():
    global _application
    app = _build_application()
    await app.initialize()
    await app.start()
    await app.bot.set_webhook(
        url=WEBHOOK_URL,
        secret_token=WEBHOOK_SECRET,
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
    )
    _application = app
    log.info("SmartTrade Iran V2 webhook initialized; automatic reports disabled")


def _loop_worker():
    global _loop, _start_error
    try:
        _loop = asyncio.new_event_loop()
        asyncio.set_event_loop(_loop)
        _loop.run_until_complete(_initialize())
        _ready.set()
        _loop.run_forever()
    except Exception as exc:
        _start_error = exc
        log.exception("Passenger webhook startup failed")
        _ready.set()


def _ensure_started():
    with _start_lock:
        if not _ready.is_set() and (_loop is None or not _loop.is_running()):
            thread = threading.Thread(
                target=_loop_worker,
                name="smarttrade-telegram",
                daemon=True,
            )
            thread.start()
    if not _ready.wait(timeout=25):
        raise RuntimeError("Telegram application startup timed out")
    if _start_error:
        raise RuntimeError(f"Telegram application startup failed: {_start_error}")
    if _application is None or _loop is None or not _loop.is_running():
        raise RuntimeError("Telegram application is not running")


def application(environ, start_response):
    setup_testing_defaults(environ)
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/").rstrip("/") or "/"

    if method == "GET" and path != WEBHOOK_PATH:
        body = b"SmartTrade Iran V2 is running"
        start_response("200 OK", [("Content-Type", "text/plain; charset=utf-8"),
                                  ("Content-Length", str(len(body)))])
        return [body]

    if method != "POST" or path != WEBHOOK_PATH:
        body = b"Not found"
        start_response("404 Not Found", [("Content-Type", "text/plain"),
                                         ("Content-Length", str(len(body)))])
        return [body]

    try:
        _ensure_started()
        supplied = environ.get("HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN", "")
        if not hmac.compare_digest(supplied, WEBHOOK_SECRET):
            body = b"Forbidden"
            start_response("403 Forbidden", [("Content-Type", "text/plain"),
                                             ("Content-Length", str(len(body)))])
            return [body]

        length = int(environ.get("CONTENT_LENGTH") or "0")
        if length <= 0 or length > 1024 * 1024:
            body = b"Invalid payload size"
            start_response("400 Bad Request", [("Content-Type", "text/plain"),
                                               ("Content-Length", str(len(body)))])
            return [body]
        raw = environ["wsgi.input"].read(length)
        payload = json.loads(raw.decode("utf-8"))
        update = Update.de_json(payload, _application.bot)
        future = asyncio.run_coroutine_threadsafe(
            _application.update_queue.put(update), _loop
        )
        future.result(timeout=5)
        body = b"OK"
        start_response("200 OK", [("Content-Type", "text/plain"),
                                  ("Content-Length", str(len(body)))])
        return [body]
    except Exception:
        log.exception("Webhook request failed")
        body = b"Webhook error"
        start_response("500 Internal Server Error",
                       [("Content-Type", "text/plain"),
                        ("Content-Length", str(len(body)))])
        return [body]
