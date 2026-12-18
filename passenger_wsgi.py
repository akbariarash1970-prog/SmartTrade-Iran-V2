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

from telegram import Update
from telegram.ext import Application, CommandHandler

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
WEBHOOK_PATH = WEBHOOK_PATH.rstrip("/") or "/telegram"

_application = None
_loop = None
_ready = threading.Event()
_start_error = None
_start_lock = threading.Lock()
_start_thread = None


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
    loop = asyncio.new_event_loop()
    _loop = loop
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(_initialize())
        _ready.set()
        loop.run_forever()
    except Exception as exc:
        _start_error = exc
        log.exception("Passenger webhook startup failed")
        _ready.set()
    finally:
        if _application is not None and _application.running:
            try:
                loop.run_until_complete(_application.stop())
                loop.run_until_complete(_application.shutdown())
            except Exception:
                log.exception("Error while shutting down Telegram application")
        if not loop.is_closed():
            loop.close()


def _ensure_started():
    global _start_thread
    with _start_lock:
        if _start_thread is None:
            _start_thread = threading.Thread(
                target=_loop_worker,
                name="smarttrade-telegram",
                daemon=True,
            )
            _start_thread.start()

    if not _ready.wait(timeout=25):
        raise RuntimeError("Telegram application startup timed out")
    if _start_error:
        raise RuntimeError(f"Telegram application startup failed: {_start_error}")
    if _application is None or _loop is None or not _loop.is_running():
        raise RuntimeError("Telegram application is not running")


def _response(start_response, status, body):
    payload = body.encode("utf-8")
    start_response(
        status,
        [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(payload))),
            ("Cache-Control", "no-store"),
        ],
    )
    return [payload]


def application(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET").upper()
    path = environ.get("PATH_INFO", "/").rstrip("/") or "/"

    # A normal browser GET must initialize the Telegram application and
    # register the webhook. Otherwise Telegram has no reason to POST updates.
    if method == "GET" and path != WEBHOOK_PATH:
        try:
            _ensure_started()
            return _response(start_response, "200 OK", "SmartTrade Iran V2 is running")
        except Exception:
            log.exception("Health check could not start Telegram application")
            return _response(start_response, "503 Service Unavailable", "Telegram runtime unavailable")

    if method != "POST" or path != WEBHOOK_PATH:
        return _response(start_response, "404 Not Found", "Not found")

    try:
        _ensure_started()
        supplied = environ.get("HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN", "")
        if not hmac.compare_digest(supplied, WEBHOOK_SECRET):
            return _response(start_response, "403 Forbidden", "Forbidden")

        length = int(environ.get("CONTENT_LENGTH") or "0")
        if length <= 0 or length > 1024 * 1024:
            return _response(start_response, "400 Bad Request", "Invalid payload size")
        raw = environ["wsgi.input"].read(length)
        payload = json.loads(raw.decode("utf-8"))
        update = Update.de_json(payload, _application.bot)
        future = asyncio.run_coroutine_threadsafe(
            _application.update_queue.put(update), _loop
        )
        future.result(timeout=5)
        return _response(start_response, "200 OK", "OK")
    except Exception:
        log.exception("Webhook request failed")
        return _response(start_response, "500 Internal Server Error", "Webhook error")
