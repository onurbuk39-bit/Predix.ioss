from flask import Flask, request, jsonify, send_from_directory, Response
from pathlib import Path
from threading import Thread, Lock
import time, shutil, hmac
import automation as auto
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import csv, io, os, unicodedata
import goaloo
from predix_four import Archive,FIELDS,COLS
from predix_support import major,cache_merge
from predix_storage import readcsv,writecsv
P=Path(__file__).resolve().parent
os.chdir(P)
app=Flask(__name__,static_folder='static')
DATA=Path(os.getenv('PREDIX_DATA_DIR',str(P/'mobile_data'))); DATA.mkdir(parents=True,exist_ok=True)
for name in ('Dunya_Mac_Arsivi.csv','Ek_Sonuclar.csv','Predix_Oran_Hafiza.csv'):
 if not (DATA/name).exists():shutil.copy2(P/name,DATA/name)
AUTO=DATA/'automatic.json'
@app.before_request
def protect():
 password=os.getenv('PREDIX_PASSWORD','')
 if not password and os.getenv('PREDIX_REQUIRE_AUTH')=='1':return Response('PREDIX_PASSWORD gerekli',503)
 if password:
  a=request.authorization
  if not a or not hmac.compare_digest(a.username or '', 'predix') or not hmac.compare_digest(a.password or '',password):return Response('Giriş gerekli',401,{'WWW-Authenticate':'Basic realm="PREDIX"'})

lock=Lock(); state={'busy':False,'message':'Hazır','rows':[],'report':[],'day':'','errors':[]}
def norm(s):return ''.join(c for c in unicodedata.normalize('NFKD',str(s).casefold().replace('ı','i')) if c.isalnum())
def archive_rows():
 d={}
 for file in ['Dunya_Mac_Arsivi.csv','Ek_Sonuclar.csv']:
  for r in readcsv(DATA/file):
   k=(r.get('Tarih'),norm(r.get('Ev sahibi','')),norm(r.get('Deplasman','')));d.setdefault(k,{}).update({a:b for a,b in r.items() if b not in ('',None)})
 return list(d.values())
def progress(s):state['message']=s
def run(action,day,only):
 try:
  if action=='pull':
   rows,errors=goaloo.pull_all(day,progress);state.update(rows=cache_merge(rows,readcsv(DATA/'Predix_Oran_Hafiza.csv')),day=day,report=[],errors=errors,demo=False);progress(f'{len(rows)} maç bulundu; tam kapsam doğrulanmadı.');
   if rows:run('analyze',day,only)
   else:progress('Bülten boş; analiz yapılmadı.')
  elif action=='demo':
   rows=readcsv(P/'demo.csv');state.update(rows=cache_merge(rows,readcsv(DATA/'Predix_Oran_Hafiza.csv')),day=rows[0]['Tarih'],report=[],errors=[],demo=True);progress('Kayıtlı örnek bülten — canlı değil')
  elif action=='analyze':
   rows=[dict(r) for r in state['rows'] if not only or major(r.get('Lig',''))];errors=[];report=[];a=Archive(archive_rows());cache=readcsv(DATA/'Predix_Oran_Hafiza.csv');mem={(r.get('Tarih'),r.get('ID')):r for r in cache};updated={}
   for i,r in enumerate(goaloo.stream_details(rows,FIELDS,progress,errors),1):
    report.extend(a.analyze(r));k=(r.get('Tarih'),r.get('ID'));mem[k]=r;updated[k]=r;state['report']=report.copy();progress(f'Analiz {i}/{len(rows)}');
   state['rows']=[updated.get((r.get('Tarih'),r.get('ID')),r) for r in state['rows']];state['errors']=errors
   cols=list(dict.fromkeys(k for r in mem.values() for k in r));
   if cols:writecsv(DATA/'Predix_Oran_Hafiza.csv',mem.values(),cols)
   if state.get('demo'):progress('Örnek analiz; otomatik kayıt yok.');return
   ledger=auto.load(AUTO); entry=ledger['days'].setdefault(day,{'coupon':[],'banko':[]})
   for p in auto.select(rows,report):
    if not any(str(x['ID'])==str(p['ID']) for x in entry['coupon']):entry['coupon'].append(p)
    if p['rate']>=.85 and not any(str(x['ID'])==str(p['ID']) for x in entry['banko']):entry['banko'].append(dict(p))
   auto.save(AUTO,ledger)
   progress(f'{len(rows)} maç analiz edildi. {len(entry["coupon"])} kupon, {len(entry["banko"])} banko adayı; {len(errors)} oran hatası.')
  elif action=='results':
   rows,errors=goaloo.pull_results([day],progress);old=readcsv(DATA/'Ek_Sonuclar.csv');mem={(r.get('Tarih'),norm(r.get('Ev sahibi','')),norm(r.get('Deplasman',''))):r for r in old};n=0
   for r in cache_merge(rows,readcsv(DATA/'Predix_Oran_Hafiza.csv')):
    if r.get('Maç durumu')!='FT' or any(r.get(k) in ('',None) for k in ('MS Ev','MS Dep')):continue
    k=(r.get('Tarih'),norm(r.get('Ev sahibi','')),norm(r.get('Deplasman','')));mem.setdefault(k,{}).update({a:b for a,b in r.items() if b not in ('',None)});n+=1
   cols=list(dict.fromkeys(k for r in mem.values() for k in r));
   if cols:writecsv(DATA/'Ek_Sonuclar.csv',mem.values(),cols)
   ledger=auto.load(AUTO);entry=ledger['days'].get(day,{})
   final={str(r.get('ID')):r for r in mem.values() if r.get('Tarih')==day and r.get('ID')}
   for kind in ('coupon','banko'):
    for p in entry.get(kind,[]):
     if str(p['ID']) in final:auto.settle(p,final[str(p['ID'])])
   if n and not errors:ledger['checks'][day]=auto.now().isoformat()
   auto.save(AUTO,ledger)
   state['errors']=errors;progress(f'{n} bitmiş maç işlendi; arşiv güncellendi.')
 except Exception as e:progress('Hata: '+str(e));state['errors']=[str(e)]
 finally:state['busy']=False
@app.get('/')
def index():return send_from_directory('static','index.html')
@app.get('/manifest.webmanifest')
def manifest():return send_from_directory('static','manifest.webmanifest')
@app.get('/api/state')
def status():
 return jsonify({**state,'rows':[{**r,'major':major(r.get('Lig',''))} for r in state['rows']]})
@app.post('/api/job')
def job():
 v=request.get_json();action=v.get('action');day=v.get('day','');only=bool(v.get('major'))
 try:date.fromisoformat(day)
 except: return jsonify(error='Geçersiz tarih'),400
 if action not in ('pull','demo','analyze','results'):return jsonify(error='Geçersiz işlem'),400
 with lock:
  if state['busy']:return jsonify(error='İşlem sürüyor'),409
  if action=='analyze' and (not state['rows'] or state['day']!=day):return jsonify(error='Önce seçili tarihin bültenini yükle'),400
  state.update(busy=True,message='Başlatılıyor…',errors=[]);Thread(target=run,args=(action,day,only),daemon=True).start()
 return jsonify(ok=True)
@app.get('/api/archive')
def ar():
 rows=archive_rows();return jsonify(count=len(rows),last=max((r.get('Tarih','') for r in rows),default=''))
@app.get('/api/scores')
def scores():
 day=request.args.get('day','')
 try:date.fromisoformat(day)
 except ValueError:return jsonify(error='Geçersiz tarih'),400
 return jsonify([{'ID':r.get('ID',''),'Maç':str(r.get('Ev sahibi',''))+' - '+str(r.get('Deplasman','')),'MS Ev':r.get('MS Ev'),'MS Dep':r.get('MS Dep')} for r in archive_rows() if r.get('Tarih')==day and r.get('MS Ev') not in ('',None) and r.get('MS Dep') not in ('',None)])
@app.get('/api/report.csv')
def report():
 s=io.StringIO();w=csv.DictWriter(s,fieldnames=COLS,delimiter=';');w.writeheader();w.writerows(state['report']);return Response('\ufeff'+s.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=Predix_4_Barem.csv'})
@app.get('/api/automatic')
def automatic():return jsonify(auto.load(AUTO))
def scheduler():
 while True:
  try:
   t=auto.now(); ledger=auto.load(AUTO)
   # Yesterday plus recent unresolved days; retry every hour, at most one job at a time.
   days=[(t.date()-timedelta(days=i)).isoformat() for i in (1,2,3)]
   for day in days:
    last=ledger['checks'].get(day); due=not last or (t-datetime.fromisoformat(last)).total_seconds()>=21600
    if not due:continue
    with lock:
     if state['busy']:break
     state.update(busy=True,message='Otomatik sonuç kontrolü',errors=[])
    run('results',day,False)
  except Exception as e:print('Scheduler:',e,flush=True)
  time.sleep(3600)
if os.getenv('PREDIX_AUTOMATION','1')=='1':Thread(target=scheduler,daemon=True).start()
if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.getenv('PORT','8000')),threaded=True)
