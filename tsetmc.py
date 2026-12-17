import asyncio, os
from datetime import datetime, timezone
import httpx
from storage import get_cached, save_cached
BASES=['https://cdn.tsetmc.com/api/','https://www.tsetmc.com/api/']
TIMEOUT=float(os.getenv('TSETMC_TIMEOUT','12')); RETRIES=int(os.getenv('TSETMC_RETRIES','2'))
HEADERS={'User-Agent':'Mozilla/5.0 (compatible; SmartTradeIran/2.0)','Accept':'application/json, text/plain, */*','Referer':'https://www.tsetmc.com/'}
class TSETMCError(RuntimeError): pass
async def get_json(client,path):
 errors=[]
 for base in BASES:
  for n in range(RETRIES+1):
   try:
    r=await client.get(base+path.lstrip('/'),headers=HEADERS);r.raise_for_status()
    if not r.content:raise ValueError('empty response')
    return r.json()
   except (httpx.HTTPError,ValueError) as e:
    errors.append(f'{base}: {type(e).__name__}: {e}')
    if n<RETRIES:await asyncio.sleep(min(1.5*(n+1),4))
 raise TSETMCError('; '.join(errors[-4:]))
async def lookup(symbol):
 async with httpx.AsyncClient(timeout=TIMEOUT,follow_redirects=True) as c:p=await get_json(c,f'Instrument/GetInstrumentSearch/{symbol}')
 rows=p if isinstance(p,list) else p.get('instrumentSearch',p.get('instrumentSearchList',[])) if isinstance(p,dict) else []
 if not rows:raise TSETMCError(f'نماد {symbol} پیدا نشد')
 x=next((v for v in rows if str(v.get('lVal18AFC','')).strip()==symbol or str(v.get('lVal30','')).strip()==symbol),rows[0]);code=x.get('insCode') or x.get('instrumentCode')
 if not code:raise TSETMCError('کد معاملاتی در پاسخ موجود نیست')
 return {'insCode':str(code),'name':x.get('lVal30') or x.get('lVal18AFC') or symbol}
async def get_symbol_data(symbol):
 try:
  ins=await lookup(symbol)
  async with httpx.AsyncClient(timeout=TIMEOUT,follow_redirects=True) as c:p=await get_json(c,f"ClosingPrice/GetClosingPriceDaily/{ins['insCode']}/0")
  rows=p.get('closingPriceDaily',p.get(' closingPriceDaily',[])) if isinstance(p,dict) else p
  if not isinstance(rows,list) or not rows:raise TSETMCError('کندل روزانه خالی است')
  last=rows[-1];price=last.get('pClosing') or last.get('priceYesterday') or last.get('priceFirst')
  d={'symbol':symbol,'insCode':ins['insCode'],'name':ins['name'],'price':int(price) if price else None,'source':'TSETMC','fetched_at':datetime.now(timezone.utc).isoformat(),'daily_rows':len(rows),'raw_last':last}
  if not d['price'] or d['price']<=0:raise TSETMCError('قیمت معتبر دریافت نشد')
  save_cached(symbol,d);return {**d,'stale':False}
 except Exception as e:
  old=get_cached(symbol)
  if old:return {**old,'stale':True,'error':str(e)}
  raise TSETMCError(str(e)) from e
