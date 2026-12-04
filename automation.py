"""Persistent daily selections and result reconciliation, single server worker."""
import json, os, tempfile
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from predix_four import MARKETS, goals
TZ=ZoneInfo('Europe/Istanbul')
def now(): return datetime.now(TZ)
def load(p):
 if not p.exists(): return {'days':{},'checks':{}}
 return json.loads(p.read_text(encoding='utf-8'))
def save(p,v):
 fd,name=tempfile.mkstemp(dir=p.parent); f=os.fdopen(fd,'w',encoding='utf-8')
 with f: json.dump(v,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
 os.replace(name,p)
def select(rows,report,at=None):
 at=at or now(); candidates={}; eligible={str(r['ID']) for r in rows if r.get('ID') and str(r.get('Maç durumu','')).strip().upper() in ('','NS','NOT STARTED','-') and future(r,at)}
 for r in report:
  if str(r['ID']) not in eligible or int(r['Örneklem'])<30:continue
  for m in MARKETS:
   try: y,n=map(int,r[m].split(' ')[0].split('/'))
   except (ValueError,IndexError):continue
   if not n or y/n<.75:continue
   p={k:r[k] for k in ('Tarih','Saat','ID','Lig','Maç')};p.update(market=m,frequency=r[m],n=n,opening=r['Açılış türü']+' '+r['Açılış oranı'],status='BEKLİYOR',rate=y/n)
   key=str(r['ID']);old=candidates.get(key)
   if old is None or (p['rate'],n)>(old['rate'],old['n']):candidates[key]=p
 return sorted(candidates.values(),key=lambda p:(-p['rate'],-p['n'],p['ID']))
def future(r,at):
 try:return datetime.fromisoformat(r['Tarih']+'T'+r['Saat']).replace(tzinfo=TZ)>at
 except (ValueError,TypeError,KeyError):return False
def settle(p,r):
 h,a=goals(r.get('MS Ev')),goals(r.get('MS Dep'))
 if h is None or a is None:return
 v={'2.5 ALT':h+a<=2,'2.5 ÜST':h+a>=3,'KG VAR':h>0 and a>0,'KG YOK':h==0 or a==0}
 p.update(status='TUTTU' if v[p['market']] else 'YATTI',score=f'{h}-{a}')
