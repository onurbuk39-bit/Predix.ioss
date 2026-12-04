"""CSV persistence with recoverable pending snapshots for transient Windows locks."""
import csv, os, time, threading, tempfile
from pathlib import Path
LOCK=threading.RLock()
DELAYS=(0,.08,.15,.3,.6)

def _retry(fn):
    for i,delay in enumerate(DELAYS):
        if delay: time.sleep(delay)
        try: return fn()
        except PermissionError:
            if i==len(DELAYS)-1: raise

def pending(p):
    return p.with_name(p.name+'.bekleyen')

def _read(p):
    with p.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f,delimiter=';'))

def _publish(p):
    q=pending(p)
    if q.exists():
        try: _retry(lambda:os.replace(q,p))
        except PermissionError: return False
    return True

def readcsv(p):
    p=Path(p)
    with LOCK:
        q=pending(p)
        # A pending snapshot is the authoritative latest full state.
        if q.exists():
            rows=_retry(lambda:_read(q))
            try: os.replace(q,p)
            except PermissionError: pass
            return rows
        if not p.exists(): return []
        return _retry(lambda:_read(p))

def writecsv(p,rows,cols):
    p=Path(p)
    with LOCK:
        # Stage a complete, fsynced snapshot without truncating the old file.
        fd,name=tempfile.mkstemp(prefix=p.name+'.',suffix='.tmp',dir=p.parent)
        temp=Path(name)
        try:
            with os.fdopen(fd,'w',encoding='utf-8-sig',newline='') as f:
                w=csv.DictWriter(f,fieldnames=cols,delimiter=';',extrasaction='ignore')
                w.writeheader();w.writerows(rows);f.flush();os.fsync(f.fileno())
            _retry(lambda:os.replace(temp,pending(p)))
            return _publish(p)
        finally:
            if temp.exists():
                try:temp.unlink()
                except OSError:pass
