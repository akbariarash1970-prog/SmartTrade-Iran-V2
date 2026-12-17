import asyncio
import time

import httpx

from tsetmc import HEADERS, TIMEOUT


async def _probe(name, url, *, params=None, expect_json=False):
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(min(TIMEOUT, 8.0), connect=min(TIMEOUT, 5.0)),
            follow_redirects=True,
        ) as client:
            response = await client.get(url, params=params, headers=HEADERS)
            elapsed = round((time.monotonic() - started) * 1000)
            response.raise_for_status()
            if not response.content:
                return f"{name}: پاسخ خالی ({response.status_code})، {elapsed}ms"
            if expect_json:
                response.json()
            return f"{name}: موفق، HTTP {response.status_code}، {elapsed}ms"
    except httpx.ConnectTimeout:
        kind = "مهلت اتصال تمام شد"
    except httpx.ReadTimeout:
        kind = "مهلت دریافت پاسخ تمام شد"
    except httpx.ConnectError as exc:
        kind = f"خطای DNS/اتصال/TLS ({type(exc).__name__})"
    except httpx.HTTPStatusError as exc:
        kind = f"خطای HTTP {exc.response.status_code}"
    except (httpx.HTTPError, ValueError) as exc:
        kind = f"خطای {type(exc).__name__}"
    except Exception as exc:
        kind = f"خطای غیرمنتظره {type(exc).__name__}"
    elapsed = round((time.monotonic() - started) * 1000)
    return f"{name}: {kind}، {elapsed}ms"


async def diagnose_tsetmc():
    """Probe the real hosting environment without exposing credentials."""
    checks = await asyncio.gather(
        _probe(
            "TSETMC CDN",
            "https://cdn.tsetmc.com/api/Instrument/GetInstrumentSearch/فولاد",
            expect_json=True,
        ),
        _probe(
            "TSETMC legacy search",
            "http://old.tsetmc.com/tsev2/data/search.aspx",
            params={"skey": "فولاد"},
        ),
    )
    return (
        "آزمون اتصال TSETMC از میزبان ربات\n"
        + "\n".join(checks)
        + "\nاین آزمون فقط اتصال و پاسخ سرور را بررسی می‌کند؛ "
        "موفقیت آن به معنی صحت تمام داده‌های معاملاتی نیست."
    )
