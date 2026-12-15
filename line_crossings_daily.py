"""Sequential optional stop-evidence jobs through Dec31, originals read-only."""
import os,json,time,fcntl,subprocess,sys
from pathlib import Path
from datetime import datetime,timedelta,date
from zoneinfo import ZoneInfo
ROOT=Path('/var/data');OUT=ROOT/'ctm-line-crossings-v1';TZ=ZoneInfo('Europe/Rome');LAST=date(2026,12,31)
def target(now):return min(LAST,now.date()-timedelta(days=1))
def eligible(day,now,plan):return day<=target(now) and now.hour>=6 and now.timestamp()>=datetime.fromisoformat(plan['collection_end']).timestamp()
def headroom():
 try:
  stats=dict(x.split() for x in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines());maximum=int(Path('/sys/fs/cgroup/memory.max').read_text())
  return maximum-int(stats.get('anon',0))-int(stats.get('kernel',0))>=450*1024**2 and __import__('shutil').disk_usage(ROOT).free>=1024**3
 except (OSError,ValueError):return False

def cycle():
 now=datetime.now(TZ);end=target(now)
 for n in range((end-date(2026,11,7)).days+1):
  day=date(2026,11,7)+timedelta(days=n);key=day.isoformat()
  if (OUT/(key+'.done.json')).exists():continue
  plan=ROOT/key/'plan.json'
  if not plan.exists() or not headroom():return
  if not eligible(day,now,json.loads(plan.read_text())):return
  # Reuse the existing shared heavy-job lock; no collector control.
  with (ROOT/'ctm-runtime-v2/heavy.lock').open('a') as heavy:
   try:fcntl.flock(heavy,fcntl.LOCK_EX|fcntl.LOCK_NB)
   except BlockingIOError:return
   def limits():
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(128*1024**2,128*1024**2));os.nice(15)
   log=OUT/'daily-jobs.log'
   with log.open('a') as output:
    r=subprocess.run([sys.executable,str(ROOT/'ctm_line_crossings.py'),key,'--single'],stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,timeout=3600,preexec_fn=limits)
   if r.returncode:raise RuntimeError('Crossing job failed')
  return # One day per cycle; all outputs stay in the derived directory.
def main():
 OUT.mkdir(exist_ok=True);lock=(OUT/'daily.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 while datetime.now(TZ)<datetime(2027,1,1,12,tzinfo=TZ):
  try:cycle()
  except Exception as e:print('CROSSINGS_DAILY_RETRY',type(e).__name__,flush=True)
  time.sleep(300)
if __name__=='__main__':main()
