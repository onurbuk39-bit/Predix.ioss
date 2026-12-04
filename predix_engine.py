"""PREDIX 1.3.1 diagnostic engine. Historical estimates, not calibrated probabilities.
Only data from dates strictly before the target day enter the analysis.
"""
import datetime as dt, math, unicodedata
from collections import defaultdict
import numpy as np
AUTO_MARKETS=['MS 2.5 ÜST','MS 2.5 ALT','MS KG VAR','MS KG YOK']
MARKETS=AUTO_MARKETS+['MS1','MSX','MS2','İY 0.5 ÜST','EV 1.5 ÜST','DEP 1.5 ÜST','MS 3.5 ALT','İY 1.5 ALT']
OPEN=['MS1A','MSXA','MS2A']; HT=['İY1A','İYXA','İY2A']; CLOSE=['MS1K','MSXK','MS2K']; HC=['İY1K','İYXK','İY2K']
VERSION='1.3.1'
def norm(x):return ''.join(c for c in unicodedata.normalize('NFKD',str(x).casefold().replace('ı','i')) if c.isalnum())
def num(x):
 try:
  v=float(str(x).replace(',','.'));return v if math.isfinite(v) else np.nan
 except (ValueError,TypeError):return np.nan
def ordinal(x):return dt.date.fromisoformat(x).toordinal()
def valid_score(v):return math.isfinite(v) and 0<=v<=30 and v==int(v)
def pvec(lam):
 a=[math.exp(-lam)]
 for i in range(1,25):a.append(a[-1]*lam/i)
 p=np.array(a);return p/p.sum()
def poisson(h,a,hh=np.nan,ha=np.nan):
 s=h+a;u=1-math.exp(-s)*(1+s+s*s/2);b=(1-math.exp(-h))*(1-math.exp(-a));g=np.outer(pvec(h),pvec(a));draw=np.trace(g)
 hs=hh+ha; half=1-math.exp(-hs) if math.isfinite(hs) else np.nan; halfunder=math.exp(-hs)*(1+hs) if math.isfinite(hs) else np.nan
 return np.array([u,1-u,b,1-b,np.tril(g,-1).sum(),draw,np.triu(g,1).sum(),half,1-math.exp(-h)*(1+h),1-math.exp(-a)*(1+a),math.exp(-s)*(1+s+s*s/2+s**3/6),halfunder])
def mean(y,default):
 n=np.isfinite(y).sum(axis=0);return np.divide(np.nansum(y,axis=0),n,out=np.array(default,dtype=float),where=n>0)
def smooth(y,prior,k):
 n=np.isfinite(y).sum(axis=0);return (np.nansum(y,axis=0)+k*prior)/(n+k)
class Engine:
 def __init__(self,rows):
  data={}
  for r in rows:
   try:
    d=ordinal(r['Tarih']);h=num(r.get('MS Ev'));a=num(r.get('MS Dep'));hh=num(r.get('İY Ev'));ha=num(r.get('İY Dep'))
    if not(valid_score(h) and valid_score(a)):continue
    if not(valid_score(hh) and valid_score(ha) and hh<=h and ha<=a):hh=ha=np.nan
    k=(d,norm(r['Ev sahibi']),norm(r['Deplasman']));data[k]=(r,d,h,a,hh,ha)
   except (ValueError,KeyError,TypeError):continue
  self.rows=sorted(data.values(),key=lambda x:x[1]);self.d=np.array([x[1] for x in self.rows],dtype=int);self.goals=np.array([[x[2],x[3]] for x in self.rows],dtype=float).reshape(-1,2);self.half=np.array([[x[4],x[5]] for x in self.rows],dtype=float).reshape(-1,2)
  h,a=self.goals.T;hh,ha=self.half.T;hs=hh+ha
  self.y=np.column_stack([h+a>=3,h+a<3,(h>0)&(a>0),(h==0)|(a==0),h>a,h==a,h<a,np.where(np.isfinite(hs),hs>0,np.nan),h>=2,a>=2,h+a<4,np.where(np.isfinite(hs),hs<2,np.nan)]).astype(float)
  self.odds=np.array([[num(x[0].get(f)) for f in OPEN+HT+CLOSE+HC] for x in self.rows],dtype=float).reshape(-1,12);self.odds[self.odds<=1]=np.nan
  self.leagues=defaultdict(list);self.teams=defaultdict(list)
  for i,(r,d,h,a,hh,ha) in enumerate(self.rows):
   l=norm(r.get('Lig',''));self.leagues[l].append(i)
   self.teams[(l,norm(r['Ev sahibi']))].append((i,h,a,True,hh,ha));self.teams[(l,norm(r['Deplasman']))].append((i,a,h,False,ha,hh))
  self.leagues={k:np.array(v,dtype=int) for k,v in self.leagues.items()}
 def predict(self,m,days=180,mode='İY + MS'):
  end=ordinal(m['Tarih']);lo=np.searchsorted(self.d,end-days);hi=np.searchsorted(self.d,end);l=norm(m.get('Lig',''));li=self.leagues.get(l,np.array([],dtype=int));li=li[(li>=lo)&(li<hi)];prior=mean(self.y[lo:hi],np.full(len(MARKETS),.5));base=smooth(self.y[li],prior,30)
  parts=[];detail=[];n=0;hits=np.array([],dtype=int);tol_used=None;label=mode
  groups={'İY + MS':[0,1,2,3,4,5],'MS':[0,1,2],'İY':[3,4,5],'KMS':[6,7,8],'KİY':[9,10,11],'KİYVEKMS':[6,7,8,9,10,11],'AKMS':[0,1,2,6,7,8],'FULL':list(range(12))}
  ix=groups.get(mode,groups['İY + MS']);target=np.array([num(m.get(f)) for f in OPEN+HT+CLOSE+HC]);choices=[(mode,ix)]
  if mode=='İY + MS':choices.append(('MS açılış (yedek)',[0,1,2]))
  for lab,cols in choices:
   if not np.all(target[cols]>1) or hi<=lo:continue
   dist=np.max(np.abs(self.odds[lo:hi][:,cols]/target[cols]-1),axis=1)
   for tol in (0,.025,.05,.075,.10):
    found=np.flatnonzero(dist<=tol+1e-9)+lo
    if len(found)>=30:break
   if len(found)>len(hits):hits=found;tol_used=tol;label=lab
   if len(found)>=30:break
  n=len(hits);lh=hits[np.isin(hits,li)];sample=np.isfinite(self.y[hits]).sum(axis=0);success=np.nansum(self.y[hits],axis=0).astype(int)
  odds_p=None
  if n:
   glob=smooth(self.y[hits],prior,20);odds_p=smooth(self.y[lh],glob,20);parts.append((odds_p,np.minimum(1,sample/50)*.55));detail.append(f'{label}: n={n}, aynı lig={len(lh)}, ±%{tol_used*100:g}')
  else:detail.append('Oran eşleşmesi yok')
  def team(name,home):
   rr=[x for x in self.teams.get((l,norm(name)),[]) if lo<=x[0]<hi][-20:][::-1]
   count=len(rr)
   if count<5:return None,count,0
   def avg(v):
    w=.85**np.arange(len(v));return np.average(np.array([[x[1],x[2]] for x in v]),axis=0,weights=w)
   venue=[x for x in rr if x[3]==home];full=.5*avg(rr[:5])+.3*avg(rr)+.2*avg(venue if len(venue)>=3 else rr)
   hr=[x for x in rr if math.isfinite(x[4]) and math.isfinite(x[5])];half=np.full(2,np.nan)
   if len(hr)>=5:
    w=.85**np.arange(len(hr));half=np.average(np.array([[x[4],x[5]] for x in hr]),axis=0,weights=w)
   return (full,half),count,len(hr)
  h,hn,hhn=team(m.get('Ev sahibi'),True);a,an,ahn=team(m.get('Deplasman'),False);form=None;lam=None;hlam=None
  if h is not None and a is not None:
   lam=np.array([(h[0][0]+a[0][1])/2,(a[0][0]+h[0][1])/2]);lg=self.goals[li].mean(axis=0) if len(li) else np.array([1.5,1.2]);lam=.8*lam+.2*lg
   hlam=np.array([(h[1][0]+a[1][1])/2,(a[1][0]+h[1][1])/2]);form=poisson(*lam,*hlam);parts.append((form,.35));detail.append('Form 5/20 + saha + İY/MS Poisson')
  detail.append(f'Ev geçmiş={hn}, Dep geçmiş={an}, İY={hhn}/{ahn}')
  if not parts:return {'p':np.full(len(MARKETS),np.nan),'n':n,'hits':success,'samples':sample,'league_n':len(li),'method':' | '.join(detail),'eligible':False,'has_data':False,'home_n':hn,'away_n':an,'support': ['VERİ YOK']*len(MARKETS),'mode':mode,'odds_p':odds_p,'form_p':form,'lam':lam,'hlam':hlam}
  parts.append((base,.10));weights=np.array([np.broadcast_to(w,(len(MARKETS),)) for v,w in parts]);values=np.array([v for v,w in parts]);weights=np.where(np.isfinite(values),weights,0);p=np.divide(np.nansum(values*weights,axis=0),weights.sum(axis=0),out=np.full(len(MARKETS),np.nan),where=weights.sum(axis=0)>0)
  # Independent diagnostic, NOT the proprietary Excel ORANVAR rule.
  support=['AZ VERİ' if sample[j]<30 else 'DESTEK VAR' if success[j]/sample[j]>.5 else 'DESTEK YOK' for j in range(len(MARKETS))]
  return {'p':p,'n':n,'hits':success,'samples':sample,'league_n':len(li),'method':' | '.join(detail),'eligible':n>=30 and h is not None and a is not None,'has_data':True,'home_n':hn,'away_n':an,'support':support,'mode':mode,'odds_p':odds_p,'form_p':form,'lam':lam,'hlam':hlam}
