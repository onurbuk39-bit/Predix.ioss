"""Exact opening odds archive frequencies; no predictive model."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from datetime import date
FIELDS=('MS1A','MSXA','MS2A','İY1A','İYXA','İY2A')
MARKETS=('2.5 ALT','2.5 ÜST','KG VAR','KG YOK')
COLS=('Tarih','Saat','ID','Lig','Maç','Açılış türü','Açılış oranı','Örneklem',*MARKETS,'Not')
def odd(v):
    try:
        x=Decimal(str(v).replace(',','.').strip())
        return x if x.is_finite() and x>1 else None
    except (InvalidOperation,ValueError): return None

def goals(v):
    try:
        x=Decimal(str(v).replace(',','.'))
        return int(x) if x.is_finite() and x>=0 and x==int(x) else None
    except (InvalidOperation,ValueError): return None

class Archive:
    def __init__(self,rows):
        self.index=defaultdict(list)
        for r in rows:
            try: d=date.fromisoformat(r.get('Tarih',''))
            except (ValueError,TypeError): continue
            h,a=goals(r.get('MS Ev')),goals(r.get('MS Dep'))
            if h is None or a is None: continue
            for f in FIELDS:
                o=odd(r.get(f))
                if o is not None: self.index[f,o].append((d,h+a<=2,h>0 and a>0))
    def analyze(self,m):
        day=date.fromisoformat(m['Tarih']); out=[]
        for f in FIELDS:
            o=odd(m.get(f)); past=[v for v in self.index.get((f,o),()) if v[0]<day]; n=len(past)
            low=sum(v[1] for v in past); both=sum(v[2] for v in past)
            row={k:m.get(k,'') for k in ('Tarih','Saat','ID','Lig')}
            row.update({'Maç':m.get('Ev sahibi','')+' - '+m.get('Deplasman',''),'Açılış türü':f,'Açılış oranı':str(o) if o is not None else '', 'Örneklem':n,'Not':'Açılış oranı yok' if o is None else 'Eşleşme yok' if not n else 'Az örneklem (<30)' if n<30 else 'Geçmiş sıklık'})
            for market,y in zip(MARKETS,(low,n-low,both,n-both)):
                row[market]=f'{y}/{n} (%{100*y/n:.2f})' if n else '—'
            out.append(row)
        return out
