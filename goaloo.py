import re, time, datetime as dt, os, json
from urllib.parse import urljoin

def slug(s):
 return re.sub(r'[^a-z0-9]+','-',s.lower()).strip('-')

def parse_table(matrix):
 # Goaloo uses one row per company, each cell contains Initial/Live/In-Play lines.
 for cells in matrix:
  if not cells or not any('bet365' in x.lower() for x in cells[:2]): continue
  ix=next((i for i,x in enumerate(cells) if 'initial' in x.lower() and 'live' in x.lower()),None)
  if ix is None: continue
  vals=cells[ix+1:ix+10]
  if len(vals)!=9: continue
  out={}
  for name,cell in zip(['1','X','2','Ust','Barem','Alt','AH Ev','AH Barem','AH Dep'],vals):
   lines=cell.splitlines()
   for j,suffix in enumerate(['A','G']):
    if len(lines)<=j:continue
    v=lines[j].strip().replace('↑','').replace('↓','').replace(',','.').strip()
    if re.fullmatch(r'\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?',v) and v!='0':out[name+suffix]=v
  if all(k in out for k in ['1A','XA','2A']):return out
 return {}

def pull(day,league_ids,limit=25):
 import esd
 from playwright.sync_api import sync_playwright
 c=esd.GoalooClient(); rows=[]; errors=[]
 for lid in league_ids:
  try:
   l=c.get_league(lid); matches=c.get_matches(lid,l.season)
   for m in matches:
    if not m.start_time.startswith(day):continue
    rows.append({'Tarih':day,'Saat':m.start_time[11:16],'Ev sahibi':m.home_team.name,'Deplasman':m.away_team.name,'Lig':l.short_name,'ID':str(m.id),'Kaynak':'Goaloo','Durum':'Fikstur / saat dilimi dogrulanmadi','URL':f'https://www.goaloo.com/football/{slug(l.name)}-{slug(m.home_team.name)}-vs-{slug(m.away_team.name)}/oddscomp-{m.id}'})
   time.sleep(1)
  except Exception as e:errors.append(f'Lig {lid}: {e}')
 if not rows: return rows,errors
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=os.getenv("GOALOO_VISIBLE") != "1")
  try:
   page=browser.new_page(locale='en-US')
   for r in rows[:limit]:
    try:
     page.goto(r['URL'],timeout=45000,wait_until='domcontentloaded')
     page.wait_for_timeout(7000)
     matrix=page.locator('table tr').evaluate_all('(rs)=>rs.map(r=>Array.from(r.cells||[]).map(c=>c.innerText))')
     data=parse_table(matrix)
     if not data: r['Durum']='Oran okunamadi';continue
     for k in ['1','X','2']:
      for s in ['A','G']:
       if k+s in data:r['MS'+k+s]=data[k+s]
     for k,v in data.items():
      if k[:-1] not in ['1','X','2']:r[k]=v
     r['Durum']='Bet365 acilis/guncel';r['Oran zaman']=dt.datetime.now().isoformat(timespec='seconds')
    except Exception as e:r['Durum']='Oran hatasi';errors.append(str(e)[:180])
    time.sleep(2)
  finally:browser.close()
 return rows,errors

def parse_elements(elements,day):
 # data-t is UTC in the captured page (15:00 -> displayed 18:00).
 ids={dict(e['attrs']).get('id',''):e for e in elements}
 rows=[]
 for ident,e in ids.items():
  if not re.fullmatch(r'tr1_\d+',ident):continue
  mid=ident[4:]; a=dict(e['attrs']); lid=a.get('sclassid','')
  t=ids.get('mt_'+mid,{}); raw=dict(t.get('attrs',[])).get('data-t','')
  try:
   try:local=dt.datetime.fromisoformat(raw)
   except ValueError:local=dt.datetime.strptime(raw,'%Y-%m-%d %H:%M:%S')
   local=(local if local.tzinfo else local.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone(dt.timedelta(hours=3)))
  except ValueError:continue
  if local.date().isoformat()!=day:continue
  h=ids.get('team1_'+mid,{}).get('text','').strip(); aw=ids.get('team2_'+mid,{}).get('text','').strip()
  league=ids.get('tr_'+lid,{}).get('text','').strip()
  if not h or not aw:
   # Fixture layout stores the names in a public analysis click handler.
   onclick=dict(t.get('attrs',[])).get('onclick','')
   m=re.fullmatch(r'soccerInPage\.analysis\((.*)\);?',onclick.strip())
   if m:
    try:
     args=json.loads('['+m.group(1)+']')
     if len(args)>=4 and str(args[0])==mid:
      h,aw=str(args[1]).strip(),str(args[2]).strip();league=league or str(args[3])
    except (ValueError,TypeError):pass
  if not h or not aw:continue
  r={'Tarih':day,'Saat':local.strftime('%H:%M'),'Ev sahibi':h,'Deplasman':aw,'Lig':league or lid,'Lig kodu':lid,'ID':mid,'Kaynak':'Goaloo','Durum':'Fikstür / açılış bekliyor','URL':f'https://www.goaloo.com/football/{slug(league)}-{slug(h)}-vs-{slug(aw)}/oddscomp-{mid}'}
  status=ids.get('time_'+mid,{}).get('text','').strip().upper();r['Maç durumu']=status
  # Captured Goaloo TR layout: time, status, home, score, away, corners, HT.
  # Only FT is a confirmed regulation-time final; do not assume blank = 0.
  if status.upper()=='FT':
   cells=e.get('text','').split('\t')
   if len(cells)>1 and cells[0].strip():cells.insert(0,'')
   def pair(x):
    m=re.fullmatch(r'\s*(\d+)\s*[-:]\s*(\d+)\s*',x)
    return tuple(map(int,m.groups())) if m else None
   if len(cells)>=8 and cells[2].strip().upper()=='FT' and h in cells[3] and aw in cells[5]:
    ft=pair(cells[4]);ht=pair(cells[7]);cr=pair(ids.get('cr_'+mid,{}).get('text',''))
    if ft:
     r['MS Ev'],r['MS Dep']=ft
     if ht and ht[0]<=ft[0] and ht[1]<=ft[1]:r['İY Ev'],r['İY Dep']=ht
     if cr:r['Korner toplam']=sum(cr)
     r['Durum']='FT / sonuç doğrulandı' 
  vals=a.get('odds','').split(',')
  # Keep bulletin odds separate; never label them closing odds.
  if len(vals)>=13 and vals[0]==mid:
   for k,j in [('MS1G',6),('MSXG',7),('MS2G',8),('UstG',11),('AltG',12),('BaremG',10)]:
    try:
     if float(vals[j])>(0 if k=='BaremG' else 1):r[k]=vals[j]
    except ValueError:pass
  rows.append(r)
 return sorted(rows,key=lambda r:(r['Tarih'],r['Saat'],r['ID']))

def discover(page,day,results=False):
 from pathlib import Path
 from urllib.parse import urlparse, parse_qs
 chosen=dt.date.fromisoformat(day)
 base='https://www.goaloo.com/football/fixture'
 selector=f'li.da_{chosen.year}-{chosen.month}-{chosen.day}, li.da_{day}'
 capture="""els=>els.map(e=>({tag:e.tagName,attrs:Array.from(e.attributes).map(a=>[a.name,a.value]),text:(e.innerText||e.textContent||'').trim().slice(0,500),href:e.getAttribute('href')||''}))"""
 attempts=[]; elements=[]; collected={}
 def add(rows):
  for r in rows:
   old=collected.get(r["ID"],{})
   if old.get("Maç durumu")=="FT" and r.get("Maç durumu")!="FT":
    collected[r["ID"]]={**r,**old}
   else:collected[r["ID"]]={**old,**{k:v for k,v in r.items() if v not in (None, "")}}
 def finish():
  return sorted(collected.values(),key=lambda r:(r["Saat"],r["ID"]))
 def snapshot():
  return page.locator('[id]').evaluate_all(capture)
 def read_rows(require_tab=False):
  nonlocal elements
  try:page.wait_for_selector('tr[id^="tr1_"]',state='attached',timeout=12000)
  except Exception:pass
  try:page.locator('#li_ShowAll').click(timeout=2000)
  except Exception:pass
  # Wait for asynchronous table population rather than the first match.
  last=-1; stable=0
  for _ in range(20):
   page.wait_for_timeout(750)
   count=page.locator('tr[id^="tr1_"]').count()
   stable=stable+1 if count==last and count>0 else 0
   last=count
   if stable>=5:break
  elements=snapshot()
  rows=parse_elements(elements,day)
  selected=[]
  for e in elements:
   attrs=dict(e.get('attrs',[])); cl=attrs.get('class','').split()
   if e.get('tag')=='LI' and 'on' in cl:
    selected.extend(c[3:] for c in cl if c.startswith('da_'))
  dates=[]
  for d in selected:
   try:dates.append(dt.datetime.strptime(d,'%Y-%m-%d').date())
   except ValueError:pass
  attempts.append({'url':page.url,'selected':selected,'rows':len(rows),'raw_match_rows':sum(1 for e in elements if re.fullmatch(r'tr1_\d+',dict(e.get('attrs',[])).get('id','')))})
  if require_tab and dates and chosen not in dates:return []
  return rows
 def go(url):
  page.goto(url,wait_until='domcontentloaded',timeout=45000)
 try:
  if results:
   go('https://www.goaloo.com/football/results/?date='+day)
   rows=read_rows()
   if rows:return rows
  else:
   today=dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date()
   if chosen==today:
    try:
     go('https://www.goaloo.com/');add(read_rows())
    except Exception as e:attempts.append({'home_error':str(e)})
   # Results and live lists complement the schedule, especially late in the day.
   for result_url in ('https://www.goaloo.com/football/results','https://www.goaloo.com/football/results?date='+day):
    try:
     go(result_url);add(read_rows())
     result_tab=page.locator(selector).first
     if result_tab.count():
      result_tab.click(timeout=5000);add(read_rows())
    except Exception as e:attempts.append({'results_error':str(e)})
   go(base)
   add(read_rows())
   tab=page.locator(selector).first
   tab.wait_for(state='attached',timeout=15000)
   handler=tab.get_attribute('onclick') or ''
   match=re.search(r'/football/fixture(?:\?f=(?:sc|ft)[0-7])?',handler)
   if not match:raise RuntimeError('Goaloo takvim bağlantısı okunamadı')
   target=urljoin(base,match.group(0))
   # First use the site's own navigation; then try explicit URL variants.
   try:
    tab.click(timeout=8000)
    page.wait_for_timeout(1500)
    rows=read_rows()
    add(rows)
   except Exception as e:attempts.append({'click_error':str(e)})
   # Relative fixture offsets can differ from the calendar cached by the site.
   # Correct using the date actually returned, never relabel match dates.
   from collections import deque
   def offset(url):
    f=parse_qs(urlparse(url).query).get('f',['ft0'])[0]
    m=re.fullmatch(r'(sc|ft)([0-7])',f)
    return (int(m[2])*(1 if m[1]=='sc' else -1)) if m else None
   def address(n):
    return base+('?f='+('sc' if n>0 else 'ft')+str(abs(n)) if n else '')
   today=dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date()
   expected=(chosen-today).days
   initial=offset(target)
   queue=deque([n for n in [initial,expected] if n is not None and -7<=n<=7])
   queue.extend(n for n in sorted(range(-7,8),key=lambda n:abs(n-expected)) if abs(n-expected)<=2)
   tried=set()
   while queue and len(tried)<6:
    n=queue.popleft()
    if n in tried:continue
    tried.add(n);url=address(n)
    try:
     go(url)
     rows=read_rows()
     add(rows)
     seen=attempts[-1].get('selected',[])
     if len(seen)==1:
      actual=dt.datetime.strptime(seen[0],'%Y-%m-%d').date()
      corrected=n+(chosen-actual).days
      if -7<=corrected<=7 and corrected not in tried:queue.appendleft(corrected)
    except Exception as e:attempts.append({'url':url,'error':str(e)})
 except Exception as e:attempts.append({'error':str(e)})
 if collected:
  from pathlib import Path
  (Path(__file__).parent/'Goaloo_Bulten_Teshis.json').write_text(json.dumps({'requested':day,'attempts':attempts,'unique_matches':len(collected)},ensure_ascii=False,indent=2),encoding='utf-8')
  return finish()
 try:elements=snapshot()
 except Exception:pass
 folder=Path(__file__).parent
 (folder/'Goaloo_Teshis.json').write_text(json.dumps(elements,ensure_ascii=False,indent=2),encoding='utf-8')
 (folder/'Goaloo_Tarih_Teshis.json').write_text(json.dumps({'requested':day,'attempts':attempts},ensure_ascii=False,indent=2),encoding='utf-8')
 raise RuntimeError('Seçilen tarih doğrulanamadı: '+day+'; Goaloo_Tarih_Teshis.json kaydedildi.')

def pull_all(day,progress=lambda msg:None,league=None,details=False):
 from playwright.sync_api import sync_playwright
 errors=[]
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=os.getenv("GOALOO_VISIBLE") != "1")
  try:
   page=browser.new_page(locale='en-US',timezone_id='Europe/Istanbul')
   progress('Bülten okunuyor...');rows=discover(page,day)
   if league:rows=[r for r in rows if r['Lig']==league]
   if details:read_details(page,rows,progress,errors)
  finally:browser.close()
 return rows,errors

def read_ht(page):
 # Select the visible first-half tab; do not assume full-time odds are HT.
 tab=page.get_by_text('HT',exact=True)
 if tab.count()!=1 or not tab.is_visible():return {}
 before=page.locator('table tr').evaluate_all('(rs)=>rs.map(r=>Array.from(r.cells||[]).map(c=>c.innerText))')
 tab.click(timeout=5000)
 for _ in range(8):
  page.wait_for_timeout(1000)
  matrix=page.locator('table tr').evaluate_all('(rs)=>rs.map(r=>Array.from(r.cells||[]).map(c=>c.innerText))')
  data=parse_table(matrix)
  if matrix!=before and data:return {'İY'+k+'A':data[k+'A'] for k in ('1','X','2') if k+'A' in data}
 return {}

def read_details(page,rows,progress,errors):
 for i,r in enumerate(rows,1):
  progress(f'Açılış oranları: {i}/{len(rows)} | {r.get("Ev sahibi","")} - {r.get("Deplasman","")}')
  try:
   page.goto(r['URL'],timeout=45000,wait_until='domcontentloaded')
   data={}
   for _ in range(14):
    page.wait_for_timeout(500)
    matrix=page.locator('table tr').evaluate_all('(rs)=>rs.map(r=>Array.from(r.cells||[]).map(c=>c.innerText))')
    data=parse_table(matrix)
    if data:break
   if not data:r['Durum']='Açılış okunamadı';continue
   for k,v in data.items():r[('MS' if k[:-1] in ['1','X','2'] else '')+k]=v
   try:r.update(read_ht(page))
   except Exception as e:errors.append(r['ID']+': İY '+str(e)[:100])
   r['Durum']='Bet365 açılış/güncel';r['Oran zaman']=dt.datetime.now().isoformat(timespec='seconds')
  except Exception as e:errors.append(r['ID']+': '+str(e)[:180]);r['Durum']='Oran hatası'
  time.sleep(2)

def enrich_details(rows,progress=lambda msg:None):
 from playwright.sync_api import sync_playwright
 errors=[]
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=os.getenv('GOALOO_VISIBLE')!='1')
  try:read_details(browser.new_page(locale='en-US',timezone_id='Europe/Istanbul'),rows,progress,errors)
  finally:browser.close()
 return rows,errors

def pull_code(day,mid,url='',known=None):
 from playwright.sync_api import sync_playwright
 from urllib.parse import urlparse
 if not re.fullmatch(r'[0-9]+',mid):raise ValueError('Geçersiz maç kodu')
 if url:
  u=urlparse(url)
  if u.scheme!='https' or u.hostname not in ('www.goaloo.com','goaloo.com') or not re.search(r'/oddscomp-'+mid+r'$',u.path):raise ValueError('Yalnızca geçerli Goaloo oran adresi kullanılabilir.')
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=os.getenv("GOALOO_VISIBLE") != "1")
  try:
   page=browser.new_page(locale='en-US',timezone_id='Europe/Istanbul')
   if known and known.get('URL'):
    r=dict(known)
   elif url:
    slugpart=urlparse(url).path.split('/')[-2];names=slugpart.split('-vs-',1)
    if len(names)!=2:raise ValueError('Maç adları adres içinde bulunamadı.')
    r={'ID':mid,'Tarih':day,'Ev sahibi':names[0].replace('-',' '),'Deplasman':names[1].replace('-',' '),'Lig':'','Kaynak':'Goaloo','URL':url}
   else:
    r=next((x for x in discover(page,day) if x['ID']==mid),None)
    if r is None:raise ValueError('Kod seçilen günün bülteninde bulunamadı. Tarihi değiştir veya Goaloo maç adresini yapıştır.')
   page.goto(r['URL'],timeout=45000,wait_until='domcontentloaded');page.wait_for_timeout(7000)
   matrix=page.locator('table tr').evaluate_all('(rs)=>rs.map(r=>Array.from(r.cells||[]).map(c=>c.innerText))')
   data=parse_table(matrix)
   for k in ['1','X','2']:
    for suffix in ['A','G']:
     r.pop('MS'+k+suffix,None)
     if k+suffix in data:r['MS'+k+suffix]=data[k+suffix]
   r.update({k:v for k,v in data.items() if k[:-1] not in ['1','X','2']})
   r['Durum']='Bet365 / tarih doğrulanmadı' if data else 'Oran okunamadı / tarih doğrulanmadı'
   if data:
    r['Oran zaman']=dt.datetime.now().isoformat(timespec='seconds')
    try:r.update(read_ht(page))
    except Exception:pass
   return r
  finally:browser.close()


def pull_results(days,progress=lambda msg:None):
 from playwright.sync_api import sync_playwright
 errors=[];found={}
 with sync_playwright() as p:
  browser=p.chromium.launch(headless=os.getenv('GOALOO_VISIBLE')!='1')
  try:
   page=browser.new_page(locale='en-US',timezone_id='Europe/Istanbul')
   for day in sorted(set(days)):
    progress('Maç sonuçları: '+day)
    for results in (False,True):
     progress('Maç sonuçları: '+day+(' / sonuç sayfası' if results else ' / bülten'))
     try:
      for r in discover(page,day,results=results):
       k=r['ID'];old=found.get(k,{})
       if old.get('MS Ev') is not None and old.get('Maç durumu')=='FT' and r.get('Maç durumu')!='FT':continue
       found[k]={**old,**r}
     except Exception as e:errors.append(day+': '+str(e)[:160])
  finally:browser.close()
 return list(found.values()),errors

def stream_details(rows,required,progress,errors):
 # Reuse one browser; yield each row immediately. Existing opening odds are immutable.
 from contextlib import ExitStack
 def complete(r):
  try:return all(float(str(r.get(k,'')).replace(',','.'))>1 for k in required)
  except (ValueError,TypeError):return False
 with ExitStack() as stack:
  browser=None;page=None
  for i,r in enumerate(rows,1):
   if not complete(r) and r.get('URL'):
    progress(f'Oran: {i}/{len(rows)} | {r.get("Ev sahibi", "")}')
    if browser is None:
     from playwright.sync_api import sync_playwright
     p=stack.enter_context(sync_playwright());browser=p.chromium.launch(headless=os.getenv('GOALOO_VISIBLE')!='1');stack.callback(browser.close);page=browser.new_page(locale='en-US',timezone_id='Europe/Istanbul')
    old={k:r[k] for k in ('MS1A','MSXA','MS2A','İY1A','İYXA','İY2A') if r.get(k)}
    read_details(page,[r],lambda _:None,errors);r.update(old)
   yield r
