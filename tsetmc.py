import asyncio
import os
from datetime import datetime, timezone

import httpx

from storage import get_cached, save_cached

BASES = ["https://cdn.tsetmc.com/api/"]
TIMEOUT = float(os.getenv("TSETMC_TIMEOUT", "12"))
RETRIES = max(0, int(os.getenv("TSETMC_RETRIES", "2")))
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://www.tsetmc.com",
    "Referer": "https://www.tsetmc.com/",
}
MARKETS = {"بورس": 1, "فرابورس": 2, "بازار پایه": 4}


class TSETMCError(RuntimeError):
    pass


async def get_json(client, path, *, params=None):
    errors = []
    for base in BASES:
        for attempt in range(RETRIES + 1):
            try:
                response = await client.get(
                    base + path.lstrip("/"),
                    params=params,
                    headers=HEADERS,
                )
                response.raise_for_status()
                if not response.content:
                    raise ValueError("empty response")
                try:
                    return response.json()
                except ValueError as exc:
                    preview = response.text[:100].replace("\n", " ")
                    raise ValueError(f"non-JSON response: {preview}") from exc
            except (httpx.HTTPError, ValueError) as exc:
                errors.append(f"{base}: {type(exc).__name__}: {exc}")
                if attempt < RETRIES:
                    await asyncio.sleep(min(1.5 * (attempt + 1), 4))
    raise TSETMCError("; ".join(errors[-6:]))


async def _legacy_text(url, *, params=None):
    """Legacy TSETMC text/CSV transport used only when the JSON CDN fails."""
    errors = []
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        try:
            response = await client.get(url, params=params, headers=HEADERS)
            response.raise_for_status()
            body = response.text.strip()
            if not body or "<html" in body[:300].lower():
                raise ValueError("legacy endpoint returned empty/HTML content")
            return body
        except (httpx.HTTPError, ValueError) as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
    raise TSETMCError("مسیر جایگزین TSETMC ناموفق بود: " + "; ".join(errors))


async def _legacy_lookup(symbol):
    body = await _legacy_text(
        "http://old.tsetmc.com/tsev2/data/search.aspx",
        params={"skey": symbol},
    )
    for raw in body.replace("\\r", "").split(";"):
        fields = [part.strip() for part in raw.split(",")]
        if len(fields) < 3:
            continue
        short_name, long_name, ins_code = fields[:3]
        if _normalize_symbol(short_name) == _normalize_symbol(symbol) and ins_code.isdigit():
            return {
                "insCode": ins_code,
                "name": long_name or short_name or symbol,
                "flow": None,
                "raw": {"lVal18AFC": short_name, "lVal30": long_name},
                "legacy": True,
            }
    raise TSETMCError(f"نماد {symbol} در جست‌وجوی جایگزین TSETMC پیدا نشد")


async def _legacy_daily_history(ins_code, count):
    body = await _legacy_text(
        "https://members.tsetmc.com/tsev2/chart/data/Financial.aspx",
        params={"i": ins_code, "t": "ph", "a": 0},
    )
    rows = []
    for raw in body.replace("\\r", "").split(";"):
        fields = [part.strip() for part in raw.split(",")]
        if len(fields) < 7:
            continue
        try:
            rows.append({
                "dEven": int(fields[0]),
                "priceMax": float(fields[1]) if fields[1] else None,
                "priceMin": float(fields[2]) if fields[2] else None,
                "priceFirst": float(fields[3]) if fields[3] else None,
                "pDrCotVal": float(fields[4]) if fields[4] else None,
                "qTotTran5J": float(fields[5]) if fields[5] else None,
                "pClosing": float(fields[6]) if fields[6] else None,
                "source": "TSETMC legacy chart",
            })
        except (TypeError, ValueError):
            continue
    rows.sort(key=lambda row: row["dEven"])
    if not rows:
        raise TSETMCError("تاریخچه در مسیر جایگزین TSETMC خالی بود")
    return rows[-count:]


def _unwrap(payload, *keys):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if value is not None:
                return value
    return []


def _normalize_symbol(value):
    return (
        str(value or "")
        .replace("\u064a", "\u06cc")
        .replace("\u0643", "\u06a9")
        .strip()
    )


def _rows_from_search(payload):
    rows = _unwrap(payload, "instrumentSearch", "instrumentSearchList", "instrument")
    if isinstance(rows, dict):
        rows = _unwrap(rows, "instrumentSearch", "instrumentSearchList", "rows")
    return rows if isinstance(rows, list) else []


async def lookup(symbol):
    symbol = _normalize_symbol(symbol)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            payload = await get_json(client, f"Instrument/GetInstrumentSearch/{symbol}")
        rows = _rows_from_search(payload)
    except TSETMCError:
        return await _legacy_lookup(symbol)
    if not rows:
        return await _legacy_lookup(symbol)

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
        return await _legacy_lookup(symbol)

    code = match.get("insCode") or match.get("instrumentCode")
    if not code:
        raise TSETMCError("کد معاملاتی نماد در پاسخ TSETMC موجود نیست")
    return {
        "insCode": str(code),
        "name": match.get("lVal30") or match.get("lVal18AFC") or symbol,
        "flow": match.get("flow"),
        "raw": match,
    }


def _daily_rows(payload):
    rows = _unwrap(payload, "closingPriceDaily", "ClosingPriceDaily", "closingPriceDailyList")
    return rows if isinstance(rows, list) else []


def _latest_daily_row(rows):
    dated = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_date = row.get("dEven") or row.get("date") or row.get("tradeDate")
        try:
            dated.append((int(raw_date), row))
        except (TypeError, ValueError):
            continue
    return max(dated, key=lambda item: item[0])[1] if dated else rows[-1]


def _number(row, *keys):
    for key in keys:
        value = row.get(key) if isinstance(row, dict) else None
        try:
            if value not in (None, ""):
                return float(value)
        except (TypeError, ValueError):
            continue
    return None


async def _daily_history(ins_code, count=20):
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
            payload = await get_json(
                client,
                f"ClosingPrice/GetClosingPriceDailyList/{ins_code}/{count}",
            )
        rows = _daily_rows(payload)
    except TSETMCError:
        return await _legacy_daily_history(ins_code, count)
    if not rows:
        # Some instruments only respond to the single-day endpoint. If this
        # endpoint also fails, still attempt the legacy history source.
        today = datetime.now().strftime("%Y%m%d")
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
                payload = await get_json(
                    client,
                    f"ClosingPrice/GetClosingPriceDaily/{ins_code}/{today}",
                )
            one = _unwrap(payload, "closingPriceDaily")
            if isinstance(one, dict):
                rows = [one]
        except TSETMCError:
            rows = []
    rows = [r for r in rows if isinstance(r, dict)]
    if not rows:
        return await _legacy_daily_history(ins_code, count)
    rows.sort(key=lambda r: int(r.get("dEven") or 0))
    return rows[-count:]


async def _client_type(ins_code):
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        payload = await get_json(client, f"ClientType/GetClientType/{ins_code}/1/0")
    data = _unwrap(payload, "clientType")
    if isinstance(data, list):
        data = data[-1] if data else {}
    return data if isinstance(data, dict) else {}


async def _instrument_info(ins_code):
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        payload = await get_json(client, f"Instrument/GetInstrumentInfo/{ins_code}")
    data = _unwrap(payload, "instrumentInfo")
    if isinstance(data, list):
        data = data[0] if data else {}
    return data if isinstance(data, dict) else {}


def _share_count(info):
    candidates = [info]
    for key in ("instrument", "instrumentInfo", "instrumentIdentity"):
        if isinstance(info.get(key), dict):
            candidates.append(info[key])
    for item in candidates:
        for key in ("zTitad", "totalShares", "numberOfShares", "shareCount"):
            value = _number(item, key)
            if value and value > 0:
                return int(value)
    return None


def _money_flow(client_type):
    buy = _number(client_type, "buy_I_Value")
    sell = _number(client_type, "sell_I_Value")
    if buy is None or sell is None:
        # Values are not inferred from volume; no fake money-flow estimate.
        return None
    # TSETMC reports monetary values in rial; user-facing reports use toman.
    return (buy - sell) / 10


async def _tal_available(symbol, base_flow=None):
    # TAL is represented as a separate instrument with suffix 4.
    try:
        tal = await lookup(f"{symbol}4")
        if base_flow is not None and tal.get("flow") is not None:
            if str(tal["flow"]) != str(base_flow):
                return None
        return tal
    except TSETMCError:
        return None


async def get_symbol_data(symbol):
    try:
        instrument = await lookup(symbol)
        # 21 rows: latest session for current price + 20 completed sessions for levels.
        rows, client_type_result, info_result = await asyncio.gather(
            _daily_history(instrument["insCode"], 21),
            _client_type(instrument["insCode"]),
            _instrument_info(instrument["insCode"]),
            return_exceptions=True,
        )
        if isinstance(rows, Exception):
            raise TSETMCError(f"دریافت تاریخچه قیمت ناموفق بود: {rows}") from rows
        client_type = client_type_result if isinstance(client_type_result, dict) else {}
        info = info_result if isinstance(info_result, dict) else {}
        if len(rows) < 2:
            raise TSETMCError("برای محاسبه سطوح تکنیکال، تاریخچه کافی دریافت نشد")

        last = _latest_daily_row(rows)
        history = [row for row in rows if row is not last][-20:]
        if len(history) < 5:
            raise TSETMCError("کمتر از ۵ کندل معتبر برای محاسبه حمایت و مقاومت وجود دارد")

        price = _number(last, "pClosing", "priceYesterday", "priceFirst")
        if not price or price <= 0:
            raise TSETMCError("قیمت پایانی معتبر در پاسخ TSETMC وجود ندارد")

        lows = [_number(row, "priceMin", "pClosing") for row in history]
        highs = [_number(row, "priceMax", "pClosing") for row in history]
        lows = [value for value in lows if value and value > 0]
        highs = [value for value in highs if value and value > 0]
        support = min(lows) if lows else None
        resistance = max(highs) if highs else None
        previous = _number(last, "priceYesterday")
        change_pct = ((price / previous) - 1) * 100 if previous else None

        if resistance and price > resistance:
            technical = "شکست مقاومت"
        elif support and price <= support * 1.03:
            technical = "نزدیک حمایت"
        elif support and price > support and previous and price < previous:
            technical = "پولبک/اصلاح بالای حمایت"
        elif support and price > support:
            technical = "بالای حمایت"
        else:
            technical = "داده کافی نیست"

        tal = await _tal_available(symbol, instrument.get("flow"))
        data = {
            "symbol": symbol,
            "insCode": instrument["insCode"],
            "name": instrument["name"],
            "flow": instrument.get("flow"),
            "price": int(price),
            "change_pct": change_pct,
            "support_20": int(support) if support else None,
            "resistance_20": int(resistance) if resistance else None,
            "technical": technical,
            "money_flow_toman": _money_flow(client_type),
            "shares_outstanding": _share_count(info) or int(_number(instrument.get("raw", {}), "zTitad") or 0) or None,
            "tal_available": bool(tal),
            "tal_insCode": tal.get("insCode") if tal else None,
            "source": "TSETMC",
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "daily_rows": len(rows),
            "level_candles": len(history),
            "money_flow_available": bool(client_type),
            "instrument_info_available": bool(info),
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

def _market_rows(payload):
    rows = _unwrap(payload, "marketwatch", "marketWatch", "marketWatchData")
    if isinstance(rows, dict):
        rows = _unwrap(rows, "marketwatch", "marketWatch", "rows", "data")
    return rows if isinstance(rows, list) else []


def _market_item(item):
    """Normalize one TSETMC market-watch row without guessing missing fields."""
    if not isinstance(item, dict):
        return None

    instrument = item.get("instrument") if isinstance(item.get("instrument"), dict) else item
    quote = item.get("closingPriceInfo") if isinstance(item.get("closingPriceInfo"), dict) else item

    symbol = _normalize_symbol(
        instrument.get("lVal18AFC") or instrument.get("lva")
        or instrument.get("symbol") or item.get("lVal18AFC") or item.get("lva")
    )
    code = instrument.get("insCode") or item.get("insCode")
    flow = instrument.get("flow")
    if flow is None:
        flow = item.get("flow")

    # Prefer closing price for daily percentage; last-trade price is a fallback.
    closing = _number(quote, "pClosing", "pc", "closingPrice")
    last_trade = _number(quote, "pDrCotVal", "pl", "price")
    price = closing or last_trade
    yesterday = _number(quote, "priceYesterday", "py")
    pct = None
    if closing is not None and yesterday and yesterday > 0:
        pct = (closing / yesterday - 1) * 100
    else:
        explicit_pct = _number(quote, "changePercent", "change_pct", "percentChange")
        if explicit_pct is not None:
            pct = explicit_pct
        else:
            change = _number(quote, "priceChange", "change")
            if change is not None and yesterday and yesterday > 0:
                pct = change / yesterday * 100

    if not symbol or not code:
        return None
    return {
        "symbol": symbol,
        "insCode": str(code),
        "flow": flow,
        "price": price,
        "change_pct": pct,
        "raw": item,
    }

async def scan_market(limit_per_market=100):
    """Scan each known TSETMC flow separately; unknown flows are never mislabelled."""
    limit_per_market = max(1, min(int(limit_per_market), 500))
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True) as client:
        payload = await get_json(
            client,
            "ClosingPrice/GetMarketWatch",
            params={
                "market": 0,
                "industrialGroup": "",
                "paperTypes[0]": 1,
                "paperTypes[1]": 2,
                "paperTypes[2]": 3,
                "paperTypes[3]": 4,
                "paperTypes[4]": 5,
                "paperTypes[5]": 6,
                "paperTypes[6]": 7,
                "paperTypes[7]": 8,
                "paperTypes[8]": 9,
                "showTraded": "false",
                "withBestLimits": "false",
                "hEven": 0,
                "RefID": 0,
            },
        )

    rows = [_market_item(row) for row in _market_rows(payload)]
    rows = [row for row in rows if row]
    flow_counts = {}
    for row in rows:
        key = str(row.get("flow"))
        flow_counts[key] = flow_counts.get(key, 0) + 1

    results = {}
    for market_name, flow_code in MARKETS.items():
        # Keep the complete market population for candidate filtering first;
        # only the final per-market workload is capped at limit_per_market.
        market_rows = [row for row in rows if str(row.get("flow")) == str(flow_code)]
        negative = [
            row for row in market_rows
            if row.get("change_pct") is not None and row["change_pct"] < 0
        ][:limit_per_market]

        if not market_rows:
            results[market_name] = {
                "checked": 0, "negative_candidates": 0, "signals": [],
                "warning": (
                    "هیچ نمادی با کد بازار مورد انتظار در فید دیده نشد؛ "
                    f"کدهای دریافتی: {flow_counts or 'نامشخص'}. صفر به معنی نبود نماد نیست."
                ),
            }
            continue

        semaphore = asyncio.Semaphore(4)

        async def analyze(row):
            async with semaphore:
                try:
                    data = await get_symbol_data(row["symbol"])
                    # Cached quotes are useful for portfolio reports, but must
                    # never generate a fresh market signal.
                    if data.get("stale"):
                        return None
                    money = data.get("money_flow_toman")
                    if money is None or money <= 0:
                        return None
                    if data.get("technical") not in {
                        "نزدیک حمایت", "پولبک/اصلاح بالای حمایت", "شکست مقاومت"
                    }:
                        return None
                    return {
                        "symbol": row["symbol"],
                        "price": data.get("price") or row.get("price"),
                        "change_pct": row.get("change_pct"),
                        "money_flow_toman": money,
                        "technical": data.get("technical"),
                        "support_20": data.get("support_20"),
                        "resistance_20": data.get("resistance_20"),
                    }
                except TSETMCError:
                    return None

        analyzed = await asyncio.gather(*(analyze(row) for row in negative))
        results[market_name] = {
            "checked": len(market_rows),
            "negative_candidates": len(negative),
            "signals": [item for item in analyzed if item],
            "warning": None,
        }
    return results
