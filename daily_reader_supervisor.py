"""Supervise the dashboard reader only; collector is never signalled."""
import os,time,subprocess,resource,fcntl,sys
from datetime import datetime,timezone
lock=open('/var/data/ctm-daily-supervisor.lock','a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
aux='/var/data/ctm_auxiliary_supervisor.py'
if os.path.isfile(aux):
 with open('/var/data/ctm-auxiliary-launch.log','a') as log:subprocess.Popen([sys.executable,'-u',aux],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
def limits():
 os.nice(10)
 resource.setrlimit(resource.RLIMIT_AS,(220*1024*1024,220*1024*1024))
while datetime.now(timezone.utc)<datetime(2027,1,1,11,tzinfo=timezone.utc):
 print('READER_SUPERVISOR_START',datetime.now(timezone.utc).isoformat(),flush=True)
 p=subprocess.Popen([sys.executable,'-u','/var/data/ctm_daily_reader.py'],preexec_fn=limits)
 result=p.wait()
 print('READER_SUPERVISOR_EXIT',result,flush=True)
 time.sleep(60)
