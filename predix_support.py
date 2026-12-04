import re, unicodedata, json
from pathlib import Path
from predix_engine import norm, AUTO_MARKETS, MARKETS
from predix_major import extra_major, excluded, GROUPS as MAJOR_GROUPS
GROUPS={
'ENG PR':['English Premier League','Premier League England'],'ENG LCH':['English Football League Championship','English Championship'],'ENG L1':['English League One'],'ENG L2':['English League Two'],'SPA D1':['Spanish La Liga','Spanish Primera Division','Spain La Liga'],'SPA D2':['Spanish Segunda Division'],'ITA D1':['Italian Serie A','Italy Serie A'],'ITA D2':['Italian Serie B'],'GER D1':['German Bundesliga','Germany Bundesliga'],'GER D2':['German Bundesliga 2','German 2 Bundesliga'],'FRA D1':['France Ligue 1','French Ligue 1'],'FRA D2':['France Ligue 2','French Ligue 2'],'TUR D1':['Turkish Super Liga','Turkish Super League','Turkey Super Lig','Turkish Super Lig'],'HOL D1':['Holland Eredivisie','Dutch Eredivisie','Netherlands Eredivisie'],'POR D1':['Portugal Primera Liga','Portuguese Primera Liga','Portugal Primeira Liga','Portuguese Liga Portugal'],'BOL D1':['Bolivia Primera Division','Bolivian Primera Division'],'COL D1':['Colombia Copa Mustang A','Colombia Primera A','Colombian Primera A'],'UEFA CL':['UEFA Champions League'],'UEFA EL':['UEFA Europa League'],'UEFA ECL':['UEFA Conference League','UEFA Europa Conference League'],'BRA D1':['Brazil Serie A','Brazilian Serie A'],'ARG D1':['Argentine Division 1','Argentina Primera Division'],'BEL D1':['Belgian Pro League','Belgium Pro League'],'SCO PR':['Scottish Premier League','Scottish Premiership'],'MLS':['USA Major League Soccer','Major League Soccer']}
ALIASES={norm(x):k for groups in (MAJOR_GROUPS,GROUPS) for k,v in groups.items() for x in [k]+v}
# Archive uses SPL for Saudi Pro League (confirmed in original KAYIT).
for x in ("Saudi Professional League","Saudi Pro League","Saudi Arabia Pro League","SPL"): ALIASES[norm(x)]="SPL"
def league(s):return ALIASES.get(norm(s),s)
def settings():
 try:return json.loads(Path(__file__).with_name('Predix_Eslesmeler.json').read_text(encoding='utf-8'))
 except (OSError,ValueError):return {}
SETTINGS=settings()
for a,b in SETTINGS.get('ligler',{}).items():ALIASES[norm(a)]=b
TEAM_ALIASES={norm(k):{norm(a):b for a,b in v.items()} for k,v in SETTINGS.get('takimlar',{}).items()}
def canonical(r):
 l=league(r.get('Lig',''));a=TEAM_ALIASES.get(norm(l),{});return {**r,'Lig':l,**{k:a.get(norm(r.get(k,'')),r.get(k,'')) for k in ('Ev sahibi','Deplasman')}}
def major(s):return not excluded(s) and (extra_major(s) or league(s) in set(SETTINGS.get('major_ligler') or {'ENG PR','SPA D1','ITA D1','GER D1','FRA D1','TUR D1','HOL D1','POR D1','UEFA CL','UEFA EL','UEFA ECL','BRA D1','ARG D1','BEL D1','SCO PR','MLS'}))
def cache_merge(rows,cache):
 lookup={(r.get('Tarih'),r.get('ID')):r for r in cache if r.get('ID')}
 out=[]
 for r in rows:
  old=lookup.get((r.get('Tarih'),r.get('ID')),{});merged=dict(r)
  for k in ['MS1A','MSXA','MS2A','İY1A','İYXA','İY2A','Oran zaman']:
   if not merged.get(k) and old.get(k):merged[k]=old[k]
  out.append(merged)
 return out
def decision(result,prematch,threshold):
 if not result or not result.get('has_data',True):return 'Analiz verisi yok'
 if not prematch:return 'Maç başlamış veya saat/durum belirsiz'
 if result.get('mode') not in ('İY + MS','MS','İY'):return 'Kapanış oranı: yalnız araştırma'
 if result['n']<30:return 'Benzer oran örneklemi <30'
 if not result['eligible']:return 'Takım geçmişi yetersiz (<5)'
 if round(float(max(result['p'][:len(AUTO_MARKETS)]))*100,2)<threshold:return 'Güven eşiği altında'
 return 'Kupon adayı'
def performance(rows,day):
 rows=[r for r in rows if r.get('Tarih')==day and r.get('Barem')];w=sum(r.get('Sonuç')=='Geldi' for r in rows);l=sum(r.get('Sonuç')=='Gelmedi' for r in rows);return (100*w/(w+l) if w+l else None,w,l,len(rows)-w-l)
