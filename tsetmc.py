import asyncio
import os
from datetime import datetime, timezone

import httpx

from storage import get_cached, save_cached

BASES = [
    "https://cdn.tsetmc.com/api/",
    "https://www.tsetmc.com/api/",
]
TIMEOUT = float(os.getenv("TSETMC_TIMEOUT", "12"))
RETRIES = max(0, int(os.getenv("TSETMC_RETRIES", "2")))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; SmartTradeIran/2.0)",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tsetmc.com/",
}


class TSETMCError(RuntimeError):
    pass


async def get_json(client, path):
    errors = []
    for base in BASES:
        for attempt in range(RETRIES + 1):
            try:
                response = await client.get(
                    base + path.lstrip("/"),
                    headers=HEADERS,
                )
                response.raise_for_status()
                if not response.content:
                    raise ValueError("empty response")
                return response.json()
            except (httpx.HTTPError, ValueError) as exc:
                errors.append(f"{base}: {type(exc).__name__}: {exc}")
                if attempt < RETRIES:
                    await asyncio.sleep(min(1.5 * (attempt + 1), 4))
    raise TSETMCError("; ".join(errors[-6:]))


def _rows_from_search(payload):
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    for key in ("instrumentSearch", "instrumentSearchList", "instrument"):
        value = payload.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for nested in ("instrumentSearch", "instrumentSearchList", "rows"):
                if isinstance(value.get(nested), list):
                    return value[nested]
    return []


def _normalize_symbol(value):
    return str(value or "").replace("\u064a", "\u06cc").replace("\u0643", "\u06a9").strip()


async def lookup(symbol):
    symbol = _normalize_symbol(symbol)
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        payload = await get_json(
            client,
            f"Instrument/GetInstrumentSearch/{symbol}",
        )

    rows = _rows_from_search(payload)
    if not rows:
        raise TSETMCError(f"نماد {symbol} در پاسخ جست‌وجوی TSETMC پیدا نشد")

    # Never silently select the first search result: that can return another security.
    match = next(
        (
            row for row in rows
            if isinstance(row, dict)
            and symbol in {
                _normalize_symbol(row.get("lVal18AFC")),
                _normalize_symbol(row.get("lVal30")),
            }
        ),
        None,
    )
    if match is None:
        raise TSETMCError(
            f"نتیجه دقیق برای نماد {symbol} پیدا نشد؛ برای جلوگیری از گزارش نماد اشتباه، دریافت متوقف شد"
        )

    code = match.get("insCode") or match.get("instrumentCode")
    if not code:
        raise TSETMCError("کد معاملاتی نماد در پاسخ TSETMC موجود نیست")
    return {
        "insCode": str(code),
        "name": match.get("lVal30") or match.get("lVal18AFC") or symbol,
    }


def _daily_rows(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("closingPriceDaily", "ClosingPriceDaily", "closingPriceDailyList"):
            rows = payload.get(key)
            if isinstance(rows, list):
                return rows
    return []


def _latest_daily_row(rows):
    # TSETMC responses are not assumed to be chronologically ordered.
    dated = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_date = row.get("dEven") or row.get("date") or row.get("tradeDate")
        try:
            dated.append((int(raw_date), row))
        except (TypeError, ValueError):
            continue
    if dated:
        return max(dated, key=lambda item: item[0])[1]
    return rows[-1]


async def get_symbol_data(symbol):
    try:
        instrument = await lookup(symbol)
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            payload = await get_json(
                client,
                f"ClosingPrice/GetClosingPriceDaily/{instrument['insCode']}/0",
            )

        rows = _daily_rows(payload)
        if not rows:
            raise TSETMCError("فهرست قیمت‌های روزانه TSETMC خالی است")

        last = _latest_daily_row(rows)
        if not isinstance(last, dict):
            raise TSETMCError("ساختار آخرین رکورد قیمت معتبر نیست")

        price = last.get("pClosing") or last.get("priceYesterday") or last.get("priceFirst")
        try:
            price = int(price)
        except (TypeError, ValueError):
            price = None
        if not price or price <= 0:
            raise TSETMCError("قیمت پایانی معتبر در پاسخ TSETMC وجود ندارد")

        data = {
            "symbol": symbol,
            "insCode": instrument["insCode"],
            "name": instrument["name"],
            "price": price,
            "source": "TSETMC",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "daily_rows": len(rows),
            "raw_last": last,
        }
        save_cached(symbol, data)
        return {**data, "stale": False}

    except Exception as exc:
        cached = get_cached(symbol)
        if cached:
            return {**cached, "stale": True, "error": str(exc)}
        if isinstance(exc, TSETMCError):
            raise
        raise TSETMCError(str(exc)) from exc
