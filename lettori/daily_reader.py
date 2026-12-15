"""Publish frozen schedules/history only; no changes to collector or original archive."""
import csv,hashlib,io,json,sqlite3,time,zipfile,fcntl,sys,gc,ctypes
from collections import Counter
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request,urlopen
sys.path.insert(0,'/var/data')
from ctm_history_reader_v2 import Reader
ROOT=Path('/var/data');TZ=ZoneInfo('Europe/Rome')
def schedule(base):
 day=base.name
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  trips={t:{'r':r,'s':[]} for t,r in db.execute('SELECT trip,route FROM trips')}
  for t,seq,stop,a,d in db.execute('SELECT trip,seq,stop,arrival,departure FROM stops ORDER BY trip,seq'):trips[t]['s'].append([seq,stop,a,d])
 for t in trips.values():
  values=[x for s in t['s'] for x in s[2:] if x is not None];t.update(a=min(values),b=max(values))
 with zipfile.ZipFile(base/'static.zip') as z:
  def rows(name):return list(csv.DictReader(io.TextIOWrapper(z.open(name),encoding='utf-8-sig'))) if name in z.namelist() else []
  stops={s['stop_id']:{'name':s['stop_name'],'lat':float(s['stop_lat']),'lon':float(s['stop_lon']),'code':s.get('stop_code','')} for s in rows('stops.txt')}
  active=set();date=day.replace('-','');weekday=('monday','tuesday','wednesday','thursday','friday','saturday','sunday')[datetime.fromisoformat(day).weekday()]
  calendar=rows('calendar.txt');exceptions=[r for r in rows('calendar_dates.txt') if r['date']==date]
  for r in calendar:
   if r['start_date']<=date<=r['end_date'] and r.get(weekday)=='1':active.add(r['service_id'])
  for r in exceptions:
   if r['exception_type']=='1':active.add(r['service_id'])
   elif r['exception_type']=='2':active.discard(r['service_id'])
  frozen=rows('trips.txt');unexpected=[];shapes={}
  # Two streaming passes: never materialize the full shapes table.
  def shape_rows():
   if 'shapes.txt' in z.namelist():
    with z.open('shapes.txt') as f:
     yield from csv.DictReader(io.TextIOWrapper(f,encoding='utf-8-sig'))
  wanted={r.get('shape_id') for r in frozen if r['trip_id'] in trips}
  counts=Counter(r['shape_id'] for r in shape_rows() if r['shape_id'] in wanted);indexes=Counter()
  for r in shape_rows():
   key=r['shape_id']
   if key not in counts:continue
   i=indexes[key];indexes[key]+=1;step=max(1,counts[key]//250)
   if i%step==0 or i==counts[key]-1:shapes.setdefault(key,[]).append((int(r['shape_pt_sequence']),float(r['shape_pt_lat']),float(r['shape_pt_lon'])))
  for key,points in shapes.items():
   points.sort();shapes[key]=[[r[1],r[2]] for r in points]
  for r in frozen:
   if r['trip_id'] in trips:
    trips[r['trip_id']].update(direction=r.get('direction_id',''),destination=r.get('trip_headsign',''),serviceId=r['service_id'],shapeId=r.get('shape_id'))
    if r['service_id'] not in active:unexpected.append(r['trip_id'])
  info=rows('feed_info.txt')
 metadata=json.loads((base/'static-metadata.json').read_text()) if (base/'static-metadata.json').exists() else {}
 # Publish only provenance fields, never arbitrary metadata or config.
 provenance={'sha256':hashlib.file_digest((base/'static.zip').open('rb'),'sha256').hexdigest(),'acquiredAt':metadata.get('retrieved_at',metadata.get('downloaded_at',metadata.get('requested_at',metadata.get('fetched_at')))),'feedInfo':[{k:r.get(k) for k in ('feed_version','feed_start_date','feed_end_date','feed_publisher_name')} for r in info],'calendarValidity':[{'serviceId':r['service_id'],'startDate':r['start_date'],'endDate':r['end_date']} for r in calendar if r['service_id'] in active],'shapesAvailable':bool(shapes),'calendarChecked':True,'activeServiceIds':sorted(active),'exceptionsApplied':len(exceptions),'inconsistentTrips':unexpected,'frozenFileMtime':(base/'static.zip').stat().st_mtime}
 return {'date':day,'baseEpoch':datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp(),'sourceLabel':'GTFS congelato per la giornata di servizio '+day,'trips':trips,'stops':stops,'provenance':provenance,'shapes':shapes}
def main():
 lock=(ROOT/'ctm-daily-reader.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text());origin=cfg['siteOrigin']
 if origin!='https://ctm-servizio-live.energeticflounder1.chatgpt.site':raise RuntimeError('Unexpected destination')
 def send(path,value):
  req=Request(origin+path,data=json.dumps(value,separators=(',',':')).encode(),method='POST',headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
  with urlopen(req,timeout=45) as r:return json.load(r)
 readers={};published=set();finished={p.stem for p in (ROOT/'ctm-reader-finished').glob('*.done')} ;backfill=sorted(p.name for p in ROOT.iterdir() if p.is_dir() and len(p.name)==10 and (p/'plan.json').exists() and (p/'schedule.sqlite').exists())
 while True:
  today=datetime.now(TZ).date();days=[today.isoformat(),(today-timedelta(days=1)).isoformat()]
  for expired in list(readers):
   if expired not in days:del readers[expired]
  # Live days first. Replay older archives one at a time; never retain all days in memory.
  older=None  # Older consolidated days stay in the private dashboard store; archives remain unchanged.

  if older:days.append(older)
  for ds in days:
   base=ROOT/ds
   try:datetime.strptime(ds,'%Y-%m-%d')
   except ValueError:continue
   if ds in finished or not(base/'schedule.sqlite').exists():continue
   try:
    if ds not in published:
     readers.clear();reader=None;payload=None;gc.collect();ctypes.CDLL(None).malloc_trim(0)
     send('/api/schedule',schedule(base));published.add(ds)
     gc.collect();ctypes.CDLL(None).malloc_trim(0)
    if ds not in readers:readers[ds]=Reader(base)
    reader=readers[ds];reader.scan(max_seconds=5)
    if not reader.replay_complete:
     print('DAILY_REPLAY_PENDING',ds,len(reader.processed),flush=True);continue
    payload=reader.payload();send('/api/history',payload)
    print('DAILY_V2_PUBLISHED',ds,payload['actualCompleted'],len(payload['approaches']),payload['lastUsablePositionAt'],flush=True)
    if payload['finished']:
     done=ROOT/'ctm-reader-finished';done.mkdir(exist_ok=True);(done/(ds+'.done')).touch()
     finished.add(ds);del readers[ds];reader=None;payload=None
     gc.collect();ctypes.CDLL(None).malloc_trim(0)
   except Exception as e:print('DAILY_V2_ERROR',ds,type(e).__name__,flush=True)
  time.sleep(30)
if __name__=='__main__':main()
