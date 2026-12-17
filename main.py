import logging, os
from datetime import datetime
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes
from storage import add_symbol,get_portfolio,remove_symbol
from tsetmc import TSETMCError,get_symbol_data
load_dotenv();logging.basicConfig(level=logging.INFO);log=logging.getLogger('smarttrade')
def authorized(u):
 ids={x.strip() for x in os.getenv('AUTHORIZED_USER_IDS','').split(',') if x.strip()};return bool(u.effective_user and str(u.effective_user.id) in ids)
async def guard(u):
 if not authorized(u):
  if u.message:await u.message.reply_text('دسترسی مجاز نیست.')
  return False
 return True
async def start(u,c):
 if await guard(u):await u.message.reply_text('SmartTrade Iran V2\n/status وضعیت\n/add نماد افزودن\n/remove نماد حذف\n/portfolio پرتفوی\n/symbol نماد بررسی\n/scan اسکن دستی')
async def status(u,c):
 if await guard(u):await u.message.reply_text(f'ربات فعال\nزمان سرور: {datetime.now().astimezone().isoformat(timespec="seconds")}\nنمادهای پرتفوی: {len(get_portfolio())}\nگزارش خودکار: خاموش')
async def add(u,c):
 if not await guard(u):return
 if not c.args:await u.message.reply_text('روش: /add فولاد');return
 await u.message.reply_text('اضافه شد: '+'، '.join(add_symbol(c.args[0])))
async def remove(u,c):
 if not await guard(u):return
 if not c.args:await u.message.reply_text('روش: /remove فولاد');return
 a=remove_symbol(c.args[0]);await u.message.reply_text('حذف شد.\n'+('، '.join(a) if a else 'پرتفوی خالی است.'))
async def report(s):
 try:
  d=await get_symbol_data(s);p=f"{d['price']:,}" if d.get('price') else 'ناموجود';state='کش‌شده؛ آخرین دریافت موفق' if d.get('stale') else 'دریافت تازه از TSETMC';out=[f'نماد: {s}',f'قیمت پایانی: {p}',f'وضعیت داده: {state}',f"زمان دریافت: {d.get('fetched_at','-')}"]
  if d.get('stale'):out.append('خطای اتصال: '+str(d.get('error',''))[:250])
  if d.get('insCode'):out.append(f"صفحه نماد: https://www.tsetmc.com/InstInfo/{d['insCode']}")
  return '\n'.join(out)
 except TSETMCError as e:return f'نماد {s}: دریافت ناموفق\n{str(e)[:450]}'
async def symbol(u,c):
 if not await guard(u):return
 if not c.args:await u.message.reply_text('روش: /symbol فولاد');return
 await u.message.reply_text(await report(c.args[0].strip()))
async def portfolio(u,c):
 if not await guard(u):return
 a=get_portfolio()
 if not a:await u.message.reply_text('پرتفوی خالی است. /add فولاد');return
 reports=[await report(s) for s in a];await u.message.reply_text('گزارش پرتفوی\n\n'+'\n\n'.join(reports))
async def scan(u,c):
 if await guard(u):await u.message.reply_text('اسکن دستی ثبت شد؛ تا زمان تأیید منبع زنده و نگاشت مستقل بورس، فرابورس و بازار پایه، سیگنال ساختگی تولید نمی‌شود.')
def main():
 token=os.getenv('BOT_TOKEN','').strip()
 if not token:raise RuntimeError('BOT_TOKEN تنظیم نشده است')
 if not os.getenv('AUTHORIZED_USER_IDS','').strip():raise RuntimeError('AUTHORIZED_USER_IDS تنظیم نشده؛ اجرای بدون محدودیت مالک مجاز نیست')
 app=Application.builder().token(token).build()
 for n,f in [('start',start),('status',status),('add',add),('remove',remove),('portfolio',portfolio),('symbol',symbol),('scan',scan)]:app.add_handler(CommandHandler(n,f))
 log.info('SmartTrade Iran V2 starting; automatic reports disabled');app.run_polling(allowed_updates=Update.ALL_TYPES)
if __name__=='__main__':main()
