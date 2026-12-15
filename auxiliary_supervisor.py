"""Owns auxiliary readers only. No collector, archive or BARMOZ operations."""
import fcntl,os,subprocess,sys,time
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
ROOT=Path('/var/data');TZ=ZoneInfo('Europe/Rome')
JOBS=[('ctm_stop_history_reader.py','ctm-stop-history.lock'),('ctm_address_history_reader.py','ctm-address-history.lock'),('ctm-vehicle-usage-v1/reader.py','ctm-vehicle-usage-v1/reader.lock'),('ctm-deviations-v1/reader.py','ctm-deviations-v1/reader.lock'),('ctm_archive_save_monitor.py','ctm-archive-save-monitor.lock'),('ctm_line_crossings_daily.py','ctm-line-crossings-v1/daily.lock')]
def running(script):
 for p in Path('/proc').glob('[0-9]*/cmdline'):
  try:
   if str(script) in p.read_bytes().decode().split('\0'):return True
  except (OSError,UnicodeError):pass
 return False
def held(path):
 path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return True
 return False
def main():
 lock=(ROOT/'ctm-auxiliary-supervisor.lock').open('a')
 try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:return
 os.nice(15);last={}
 while datetime.now(TZ)<datetime(2027,1,1,12,tzinfo=TZ):
  for name,lockname in JOBS:
   script=ROOT/name
   if not script.exists() or running(script) or held(ROOT/lockname) or time.time()-last.get(name,0)<120:continue
   with (ROOT/'ctm-auxiliary-supervisor.log').open('a') as log:
    child=subprocess.Popen([sys.executable,'-u',str(script)],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
   last[name]=time.time();print('AUX_STARTED',name,child.pid,flush=True)
  time.sleep(30)
if __name__=='__main__':main()
