"""Read-only confirmation of successful RT writes. Never changes collection or archives."""
import fcntl,gzip,hashlib,json,os,time
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request,urlopen
ROOT=Path('/var/data');ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site';KINDS=('vehicle-positions','trip-updates')
def latest(kind,now):
 candidates=[]
 # The overnight service directory may also hold today's civil-day files.
 for offset in (0,1):
  day=(now-timedelta(days=offset)).strftime('%Y-%m-%d');base=ROOT/day/'snapshots'
  for civil in (now.strftime('%Y%m%d'),(now-timedelta(days=1)).strftime('%Y%m%d')):
   folder=base/civil
   if folder.is_dir():
    names=[x.name for x in os.scandir(folder) if x.name.endswith('-'+kind+'.json')]
    candidates.extend(folder/n for n in sorted(names,reverse=True)[:3])
 best=None
 for meta in candidates:
  try:
   m=json.loads(meta.read_text());raw=meta.with_suffix('.pb.gz')
   if m.get('valid_gtfs_rt') is not True or m.get('http_status')!=200 or raw.stat().st_size>1_000_000:continue
   # Check a complete, readable gzip and the collector's checksum; no protobuf reprocessing.
   with gzip.open(raw,'rb') as f:data=f.read(2_000_001)
   if len(data)>2_000_000 or hashlib.sha256(data).hexdigest()!=m.get('sha256'):continue
   saved=max(raw.stat().st_mtime,meta.stat().st_mtime)
   v={'kind':kind,'savedAt':saved,'verified':True,'file':raw.name}
   if best is None or saved>best['savedAt']:best=v
  except (OSError,ValueError,EOFError):continue
 return best or {'kind':kind,'savedAt':None,'verified':False,'file':None}
def main():
 lock=(ROOT/'ctm-archive-save-monitor.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 os.nice(15)
 import resource
 resource.setrlimit(resource.RLIMIT_AS,(80*1024*1024,80*1024*1024))
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text());assert cfg['siteOrigin']==ORIGIN
 previous=None;last_sent=0
 while datetime.now(ZoneInfo('Europe/Rome')).strftime('%Y-%m-%d')<='2027-01-01':
  try:
   now=datetime.now(ZoneInfo('Europe/Rome'));feeds=[latest(k,now) for k in KINDS];signature=json.dumps(feeds)
   if signature!=previous or time.time()-last_sent>=20:
    value={'schema':1,'checkedAt':time.time(),'feeds':feeds}
    req=Request(ORIGIN+'/api/archive-save-status',data=json.dumps(value).encode(),method='POST',headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
    with urlopen(req,timeout=10) as r:r.read(1024)
    previous=signature;last_sent=time.time()
  except Exception as e:print('ARCHIVE_SAVE_MONITOR',type(e).__name__,flush=True)
  time.sleep(5)
if __name__=='__main__':main()
