import logging
import os
from datetime import datetime

from dotenv import load_dotenv
from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler

from storage import add_symbol, get_portfolio, remove_symbol
from tsetmc import TSETMCError, get_symbol_data, scan_market
from tsetmc_diagnostics import diagnose_tsetmc

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("smarttrade")


def authorized(update):
    ids = {
        value.strip()
        for value in os.getenv("AUTHORIZED_USER_IDS", "").split(",")
        if value.strip()
    }
    return bool(
        update.effective_user
        and str(update.effective_user.id) in ids
    )


async def guard(update):
    # This bot is personal: never expose portfolio or market data in groups.
    if not update.effective_chat or update.effective_chat.type != "private":
        if update.message:
            await update.message.reply_text("این ربات فقط در گفت‌وگوی خصوصی قابل استفاده است.")
        return False
    if not authorized(update):
        if update.message:
            await update.message.reply_text("دسترسی مجاز نیست.")
        return False
    return True


async def myid(update, context):
    # Onboarding helper: only disclose the sender's ID in a private chat.
    if (
        update.effective_user
        and update.effective_chat
        and update.effective_chat.type == "private"
        and update.message
    ):
        await update.message.reply_text(
            f"شناسه کاربری شما: {update.effective_user.id}"
        )
    elif update.message:
        await update.message.reply_text("این فرمان فقط در گفت‌وگوی خصوصی قابل استفاده است.")


async def start(update, context):
    if await guard(update):
        await update.message.reply_text(
            "SmartTrade Iran V2\n"
            "/status وضعیت ربات\n"
            "/add نماد افزودن به پرتفوی\n"
            "/remove نماد حذف از پرتفوی\n"
            "/portfolio گزارش پرتفوی\n"
            "/symbol نماد تحلیل نماد\n"
            "/scan اسکن دستی بازار"
        )


async def status(update, context):
    if await guard(update):
        await update.message.reply_text(
            "ربات فعال است\n"
            f"زمان سرور: {datetime.now().astimezone().isoformat(timespec='seconds')}\n"
            "گزارش خودکار: خاموش\n"
            "منبع اصلی: TSETMC CDN\n"
            "اسکن بازار: فقط با فرمان دستی"
        )


async def tsetmc_test(update, context):
    if not await guard(update):
        return
    await update.message.reply_text(await diagnose_tsetmc())


async def add(update, context):
    if not await guard(update):
        return
    if not context.args:
        await update.message.reply_text("روش استفاده: /add فولاد")
        return
    symbols = add_symbol(context.args[0])
    await update.message.reply_text("به پرتفوی اضافه شد: " + "، ".join(symbols))


async def remove(update, context):
    if not await guard(update):
        return
    if not context.args:
        await update.message.reply_text("روش استفاده: /remove فولاد")
        return
    symbols = remove_symbol(context.args[0])
    await update.message.reply_text(
        "نماد حذف شد.\n" + ("، ".join(symbols) if symbols else "پرتفوی خالی است.")
    )


def format_toman(value):
    if value is None:
        return "ناموجود"
    sign = "ورود" if value > 0 else "خروج" if value < 0 else "خنثی"
    return f"{sign} {abs(int(value)):,} تومان"


async def report(symbol):
    try:
        data = await get_symbol_data(symbol)
        lines = [
            f"نماد: {symbol}",
            f"قیمت پایانی: {data['price']:,}",
            f"تغییر روز: {data.get('change_pct'):.2f}٪" if data.get("change_pct") is not None else "تغییر روز: ناموجود",
            f"حمایت ۲۰ روزه: {data['support_20']:,}" if data.get("support_20") else "حمایت ۲۰ روزه: ناموجود",
            f"مقاومت ۲۰ روزه: {data['resistance_20']:,}" if data.get("resistance_20") else "مقاومت ۲۰ روزه: ناموجود",
            f"وضعیت تکنیکال: {data.get('technical', 'نامشخص')}",
            f"جریان پول حقیقی: {format_toman(data.get('money_flow_toman'))}",
            f"کل سهام منتشرشده: {data['shares_outstanding']:,}" if data.get("shares_outstanding") else "کل سهام منتشرشده: ناموجود در پاسخ منبع",
            f"TAL: {'قابل شناسایی در TSETMC' if data.get('tal_available') else 'نماد TAL پیدا نشد'}",
            "وضعیت داده: " + ("کش‌شده؛ آخرین دریافت موفق" if data.get("stale") else "دریافت تازه از TSETMC"),
            f"زمان دریافت: {data.get('fetched_at', '-')}",
        ]
        if data.get("stale"):
            lines.append("خطای دریافت جدید: " + str(data.get("error", ""))[:180])
        if data.get("insCode"):
            lines.append(f"صفحه نماد: https://www.tsetmc.com/InstInfo/{data['insCode']}")
        return "\n".join(lines)
    except TSETMCError as exc:
        return f"نماد {symbol}: دریافت ناموفق\n{str(exc)[:400]}"


async def symbol(update, context):
    if not await guard(update):
        return
    if not context.args:
        await update.message.reply_text("روش استفاده: /symbol فولاد")
        return
    await update.message.reply_text(await report(context.args[0].strip()))


async def portfolio(update, context):
    if not await guard(update):
        return
    symbols = get_portfolio()
    if not symbols:
        await update.message.reply_text("پرتفوی خالی است. برای افزودن: /add فولاد")
        return
    reports = [await report(item) for item in symbols]
    # Telegram message size limit is 4096 characters.
    message = "گزارش پرتفوی\n\n" + "\n\n".join(reports)
    for start in range(0, len(message), 3900):
        await update.message.reply_text(message[start:start + 3900])


async def scan(update, context):
    if not await guard(update):
        return
    await update.message.reply_text(
        "اسکن دستی آغاز شد. سه بخش بورس، فرابورس و بازار پایه جداگانه بررسی می‌شوند؛ "
        "ممکن است دریافت داده کمی زمان ببرد."
    )
    try:
        results = await scan_market(limit_per_market=100)
        sections = ["گزارش اسکن دستی بازار"]
        for market_name in ("بورس", "فرابورس", "بازار پایه"):
            result = results.get(market_name, {})
            sections.append(
                f"\n{market_name}: بررسی {result.get('checked', 0)} نماد؛ "
                f"نامزد منفی {result.get('negative_candidates', 0)}"
            )
            if result.get("warning"):
                sections.append(result["warning"])
            signals = result.get("signals", [])
            if not signals:
                sections.append("نماد واجد همه شروط پیدا نشد.")
                continue
            for item in signals[:25]:
                money = f"{int(item['money_flow_toman']):,} تومان"
                price = f"{int(item['price']):,}" if item.get("price") else "ناموجود"
                change = f"{item['change_pct']:.2f}٪" if item.get("change_pct") is not None else "-"
                sections.append(
                    f"• {item['symbol']} | قیمت {price} | تغییر {change} | "
                    f"پول حقیقی {money} | {item['technical']}"
                )
        message = "\n".join(sections)
        for start in range(0, len(message), 3900):
            await update.message.reply_text(message[start:start + 3900])
    except TSETMCError as exc:
        await update.message.reply_text(
            "اسکن بازار ناموفق بود؛ داده ناقص به سیگنال تبدیل نشد.\n"
            + str(exc)[:500]
        )
    except Exception:
        log.exception("Market scan failed")
        await update.message.reply_text("اسکن با خطای داخلی روبه‌رو شد؛ جزئیات در گزارش اجرای میزبان ثبت شد.")


async def prepare_polling(app):
    messenger = os.getenv("MESSENGER", "bale").strip().lower()
    # Bale's official examples use deleteWebhook before long polling.
    await app.bot.delete_webhook(drop_pending_updates=False)

    # setMyCommands is not consistently documented for Bale. Do not let an
    # optional command-menu feature prevent the actual polling loop from starting.
    if messenger == "telegram":
        await app.bot.set_my_commands([
            BotCommand("start", "شروع و راهنمای ربات"),
            BotCommand("myid", "نمایش شناسه کاربری برای تنظیم دسترسی خصوصی"),
            BotCommand("status", "وضعیت اتصال ربات"),
            BotCommand("add", "افزودن نماد به پرتفوی"),
            BotCommand("remove", "حذف نماد از پرتفوی"),
            BotCommand("portfolio", "گزارش پرتفوی"),
            BotCommand("symbol", "تحلیل یک نماد"),
            BotCommand("scan", "اسکن دستی بازار"),
            BotCommand("tsetmc_test", "آزمایش اتصال TSETMC"),
        ])
    else:
        log.info("Skipping optional setMyCommands for Bale; use /start for command list.")


def main():
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN تنظیم نشده است")
    if not os.getenv("AUTHORIZED_USER_IDS", "").strip():
        raise RuntimeError(
            "AUTHORIZED_USER_IDS تنظیم نشده؛ اجرای بدون محدودیت مالک مجاز نیست"
        )

    messenger = os.getenv("MESSENGER", "bale").strip().lower()
    builder = Application.builder().token(token)
    if messenger == "bale":
        # Bale Bot API base URLs; validate all used methods against a real bot.
        builder = builder.base_url("https://tapi.bale.ai/bot")
        builder = builder.base_file_url("https://tapi.bale.ai/file/bot")
    elif messenger != "telegram":
        raise RuntimeError("MESSENGER must be 'bale' or 'telegram'")

    app = builder.post_init(prepare_polling).build()
    handlers = [
        ("myid", myid),
        ("start", start),
        ("status", status),
        ("tsetmc_test", tsetmc_test),
        ("add", add),
        ("remove", remove),
        ("portfolio", portfolio),
        ("symbol", symbol),
        ("scan", scan),
    ]
    for command, handler in handlers:
        app.add_handler(CommandHandler(command, handler))

    log.info("SmartTrade Iran V2 starting on %s; automatic reports disabled", messenger)
    # Bale may not accept Telegram's allowed_updates parameter; omit it for compatibility.
    app.run_polling(allowed_updates=None)


if __name__ == "__main__":
    main()
