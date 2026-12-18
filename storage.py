import json, os, tempfile
from pathlib import Path
DATA_DIR=Path(os.getenv('DATA_DIR', str(Path(__file__).resolve().parent / '.data')))
P=DATA_DIR/'portfolios.json'; C=DATA_DIR/'tsetmc_cache.json'
def read(p,d):
 try:
  with p.open(encoding='utf-8') as f:return json.load(f)
 except (OSError,ValueError,TypeError):return d
def write(p,d):
 DATA_DIR.mkdir(parents=True,exist_ok=True); fd,t=tempfile.mkstemp(dir=DATA_DIR)
 with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(d,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
 os.replace(t,p)
def get_portfolio():
 d=read(P,{'symbols':[]});return sorted(set(d.get('symbols',[]))) if isinstance(d,dict) else []
def add_symbol(s):
 a=set(get_portfolio());a.add(s.strip());write(P,{'symbols':sorted(a)});return sorted(a)
def remove_symbol(s):
 a=set(get_portfolio());a.discard(s.strip());write(P,{'symbols':sorted(a)});return sorted(a)
def get_cached(s):
 d=read(C,{});v=d.get(s) if isinstance(d,dict) else None;return v if isinstance(v,dict) else None
def save_cached(s,v):
 d=read(C,{});d=d if isinstance(d,dict) else {};d[s]=v;write(C,d)
