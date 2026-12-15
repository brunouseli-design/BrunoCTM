"""Lightweight recovery for auxiliary processes. Never signals a live collector.
No archive writes, no secrets in output, no service redeploy or resource changes.
"""
import fcntl,hashlib,json,os,subprocess,sys,time
from pathlib import Path
from datetime import datetime,timezone
from urllib.request import Request,urlopen
ROOT=Path('/var/data');OUT=ROOT/'ctm-operations';ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'
DEADLINE=datetime(2026,11,22,7,tzinfo=timezone.utc).timestamp()
COLLECTOR_SHA='6dafbe0b43b601d548b032a3c56187f8f965a3a101b9ae52d6c887cfbed10ce0'
def locked(path):
 p=Path(path);p.parent.mkdir(parents=True,exist_ok=True)
 with p.open('a') as f:
  try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return True
  return False

def read_json(path):
 try:return json.loads(Path(path).read_text())
 except (OSError,ValueError):return {}
def proc_scripts():
 out={}
 for p in Path('/proc').glob('[0-9]*'):
  try:
   args=(p/'cmdline').read_bytes().decode().split('\0')
   for arg in args:
    if arg.endswith('.py'):out.setdefault(str(Path(arg)),[]).append(int(p.name))
  except (OSError,UnicodeError):pass
 return out

def memory():
 p=Path('/sys/fs/cgroup');result={}
 for key in ('memory.current','memory.max'):
  try:result[key]=int((p/key).read_text())
  except (OSError,ValueError):pass
 try:result['events']={k:int(v) for k,v in (x.split() for x in (p/'memory.events').read_text().splitlines())}
 except (OSError,ValueError):pass
 return result

def launch(script,log,args=(),limit=None):
 def restrict():
  os.nice(10)
  if limit:
   import resource
   resource.setrlimit(resource.RLIMIT_AS,(limit*1024*1024,limit*1024*1024))
 with Path(log).open('a') as output:
  child=subprocess.Popen([sys.executable,'-u',str(script),*args],stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=True,preexec_fn=restrict)
 return child.pid

def should_restart_collector(held,now,deadline,free,source_ok):
 return not held and now<deadline and free>=400_000_000 and source_ok

def health(now=None):
 now=now or time.time();runner=read_json(ROOT/'ctm-extension/state.json');days=[]
 for d in runner.get('days',[]):
  day=d.get('service_date','');plan=read_json(ROOT/day/'plan.json');status=read_json(ROOT/day/'status.json')
  def epoch(v):
   try:return datetime.fromisoformat(v).timestamp()
   except (ValueError,TypeError):return None
  start=epoch(plan.get('first_scheduled'));end=epoch(plan.get('collection_end'));last=epoch(status.get('last_cycle'))
  active=bool(end and now<end and now>=epoch(day+'T00:00:00+01:00'))
  if not plan and '2026-11-08'<=day<='2026-11-21':active=datetime.fromisoformat(day+'T00:00:00+01:00').timestamp()<=now<datetime.fromisoformat(day+'T00:00:00+01:00').timestamp()+86400
  days.append({'serviceDate':day,'active':active,'lastCycle':last,'ageSeconds':round(now-last,1) if last else None,'collectionEnd':end,'stale':active and (last is None or now-last>150)})
 m=memory();usage=os.statvfs(ROOT)
 return {'schemaVersion':1,'generatedAt':now,'collectionFinished':runner.get('status')=='finished','collectorLockHeld':locked(ROOT/'ctm-extension/runner.lock'),'days':days,'memory':m,'freeBytes':usage.f_bavail*usage.f_frsize,'status':'attention' if not runner or any(d['stale'] for d in days) else 'ok','stopAt':DEADLINE}

def publish(payload):
 cfg=read_json(ROOT/'.ctm-dashboard-reader.json')
 if cfg.get('siteOrigin')!=ORIGIN:raise ValueError('Unexpected destination')
 req=Request(ORIGIN+'/api/operations',data=json.dumps(payload,separators=(',',':')).encode(),method='POST',headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
 with urlopen(req,timeout=12) as r:r.read(2048)

def main():
 raise SystemExit("Legacy guardian retired; use startup-owned runtime supervision and archive-save monitor")
 OUT.mkdir(exist_ok=True);lock=(OUT/'guardian.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 last_restart={};last_publish=0
 while time.time()<DEADLINE:
  now=time.time()
  try:
   value=health(now);source=ROOT/'ctm-extension/collector_frozen.py';valid=source.exists() and hashlib.file_digest(source.open('rb'),'sha256').hexdigest()==COLLECTOR_SHA
   if not value['collectionFinished'] and should_restart_collector(value['collectorLockHeld'],now,DEADLINE,value['freeBytes'],valid) and now-last_restart.get('collector',0)>120:
    pid=launch(ROOT/'ctm-extension/extension_runner.py',ROOT/'ctm-extension/runner.log',('--collector',str(source)))
    last_restart['collector']=now;print('RECOVERY_COLLECTOR_STARTED',pid,flush=True)
   scripts=proc_scripts()
   for name,script,lockfile,log,limit in (
    ('daily',ROOT/'ctm_daily_reader_supervisor.py',ROOT/'ctm-daily-supervisor.lock',ROOT/'ctm-daily-supervisor.log',None),
    ('headways',ROOT/'ctm_headway_reader.py',ROOT/'ctm-headway-reader.lock',ROOT/'ctm-headway-reader.log',128),
    ('fleet',ROOT/'ctm-fleet-daily/runner.py',ROOT/'ctm-fleet-daily/runner.lock',ROOT/'ctm-fleet-daily/runner.log',128)):
    if name=='fleet' and read_json(ROOT/'ctm-fleet-daily/published.json').get('periodEnd')=='2026-11-21':continue
    if script.exists() and str(script) not in scripts and not locked(lockfile) and now-last_restart.get(name,0)>120:
     if name=='fleet' and value['memory'].get('memory.current',0)>420*1024*1024:continue
     pid=launch(script,log,limit=limit);last_restart[name]=now;print('RECOVERY_READER_STARTED',name,pid,flush=True)
   value['guardianPid']=os.getpid();tmp=OUT/'state.tmp';tmp.write_text(json.dumps(value));tmp.replace(OUT/'state.json')
   if now-last_publish>=60:
    try:publish(value);last_publish=now
    except Exception as e:print('OPERATIONS_PUBLISH_ERROR',type(e).__name__,flush=True)
  except Exception as e:print('OPERATIONS_ERROR',type(e).__name__,flush=True)
  time.sleep(15)
 print('OPERATIONS_FINISHED',flush=True)
if __name__=='__main__':main()
