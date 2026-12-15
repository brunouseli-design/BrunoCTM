"""Bounded address/time archive queries; original archives remain read-only."""
import csv,fcntl,gzip,hashlib,io,json,math,os,sqlite3,time,zipfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2 as pb
ROOT=Path('/var/data');TZ=ZoneInfo('Europe/Rome');ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'

def ah_distance(a,b):
 return math.hypot((a[0]-b[0])*111195,(a[1]-b[1])*111195*math.cos(math.radians(b[0])))

def ah_catalog(root,day):
 base=root/day
 if not (base/'schedule.sqlite').is_file() or not (base/'static.zip').is_file():return None
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  trips={t:{'line':str(r),'a':a,'b':b} for t,r,a,b in db.execute('SELECT t.trip,t.route,min(coalesce(s.arrival,s.departure)),max(coalesce(s.departure,s.arrival)) FROM trips t JOIN stops s ON t.trip=s.trip GROUP BY t.trip,t.route')}
 with zipfile.ZipFile(base/'static.zip') as z:
  for r in csv.DictReader(io.TextIOWrapper(z.open('trips.txt'),encoding='utf-8-sig')):
   if r['trip_id'] in trips:trips[r['trip_id']].update(destination=r.get('trip_headsign',''),direction=r.get('direction_id',''))
 epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
 return {'date':day,'epoch':epoch,'trips':trips}

def ah_match(v,ts,catalogs):
 tid=v.trip.trip_id;sd=v.trip.start_date;matches=[]
 for c in catalogs:
  if not c or tid not in c['trips']:continue
  t=c['trips'][tid]
  if sd and sd!=c['date'].replace('-',''):continue
  if c['epoch']+t['a']-1800<=ts<=c['epoch']+t['b']+3600:matches.append((c,t))
 return matches[0] if len(matches)==1 else None

def ah_extract(root,job,publish=lambda v:None,throttle=.02):
 center=datetime.fromisoformat(job['day']);catalogs=[];missing=[];paths=[]
 for n in [-1,0,1]:
  day=(center+timedelta(days=n)).date().isoformat();catalog=ah_catalog(root,day)
  if catalog:catalogs.append(catalog)
  else:missing.append(day)
  for p in (root/day/'snapshots').rglob('*-vehicle-positions.json'):
   try:at=datetime.strptime(p.name[:16],'%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc).timestamp()
   except ValueError:continue
   if job['start']-180<=at<=job['cutoff']+180:paths.append(p)
 paths.sort(key=lambda p:(p.name,str(p)));paths=paths[:400]
 target=(job['lat'],job['lon']);events=[];last_visit={};last_seen={};previous={};seen=set();requests=[];fresh=empty=stale=bad=ambiguous=0;lastpub=0
 def payload(status,done):
  times=sorted(set(requests));return {'id':job['id'],'day':job['day'],'cutoff':job['cutoff'],'status':status,'generatedAt':time.time(),'progress':{'done':done,'total':len(paths)},'quality':{'filesRead':done,'freshFiles':fresh,'emptyFiles':empty,'staleFiles':stale,'unreadableFiles':bad,'ambiguousServiceDates':ambiguous,'requestGaps':sum(b-a>90 for a,b in zip(times,times[1:])),'maximumRequestGapSeconds':max((b-a for a,b in zip(times,times[1:])),default=0),'firstAcquisition':min(times) if times else None,'lastAcquisition':max(times) if times else None,'missingAdjacentArchives':missing,'requestedStart':job['start'],'requestedEnd':job['end'],'cutoff':job['cutoff']},'rows':sorted(events,key=lambda r:r['at'])[:1000]}
 for i,p in enumerate(paths):
  try:
   m=json.loads(p.read_text());req=datetime.fromisoformat(m['requested_at']).timestamp()
   if req<job['start']-180 or req>job['cutoff']+180 or req>time.time()+60:continue
   requests.append(req)
   if not m.get('valid_gtfs_rt'):bad+=1;continue
   feed=pb.FeedMessage();feed.ParseFromString(gzip.decompress(p.with_suffix('.pb.gz').read_bytes()));stamp=feed.header.timestamp
   if not -60<=req-stamp<=120:stale+=1;continue
   fresh+=1
   if not feed.entity:empty+=1
   for e in feed.entity:
    if e.is_deleted or not e.HasField('vehicle'):continue
    v=e.vehicle
    if not v.HasField('position') or not v.HasField('timestamp'):continue
    ts=v.timestamp;point=(v.position.latitude,v.position.longitude);label=v.vehicle.label.strip()
    if not label or not -60<=req-ts<=120 or not job['start']-90<=ts<=job['cutoff']+90 or not all(map(math.isfinite,point)) or not(-90<=point[0]<=90 and -180<=point[1]<=180):continue
    matched=ah_match(v,ts,catalogs)
    if not matched:ambiguous+=1;continue
    c,t=matched;key=(c['date'],v.trip.trip_id,label);dedup=key+(ts,)
    if dedup in seen:continue
    seen.add(dedup);prev=previous.get(key)
    if prev and ts<=prev[0]:continue
    d=ah_distance(point,target);at=ts;basis='gps_sample';before=None;after=None;observed={'at':ts,'lat':point[0],'lon':point[1],'distance':round(d,1)}
    if prev and 0<ts-prev[0]<=75:
     dt=ts-prev[0];k=math.cos(math.radians(target[0]));xy=lambda p:((p[1]-target[1])*111195*k,(p[0]-target[0])*111195)
     x,y=xy(prev[1]);xx,yy=xy(point);dx,dy=xx-x,yy-y;length=math.hypot(dx,dy)
     if 5<=length<=min(700,dt*100/3.6):
      f=-(x*dx+y*dy)/(length*length);dd=math.hypot(x+f*dx,y+f*dy)
      if .05<=f<=.95 and dd<=40 and dd<d:
       d=dd;at=prev[0]+f*dt;basis='gps_segment';before={'at':prev[0],'lat':prev[1][0],'lon':prev[1][1]};after={'at':ts,'lat':point[0],'lon':point[1]}
    previous[key]=(ts,point)
    if d>40 or not job['start']<=at<=job['cutoff']:continue
    row={'serviceDate':c['date'],'trip':v.trip.trip_id,'label':label,'line':t['line'],'direction':t.get('direction',''),'destination':t.get('destination',''),'at':at,'distance':round(d,1),'basis':basis,'sample':observed,'before':before,'after':after}
    old=last_visit.get(key)
    if old is None or at-last_seen.get(key,0)>180:events.append(row);last_visit[key]=row
    elif d<old['distance']:old.update(row)
    last_seen[key]=at
  except (OSError,ValueError,KeyError,TypeError,DecodeError):bad+=1
  finally:
   if time.monotonic()-lastpub>10:publish(payload('processing',i+1));lastpub=time.monotonic()
   if throttle:time.sleep(throttle)
 result=payload('ready',len(paths));publish(result);return result

def main():
 lock=(ROOT/'ctm-address-history.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 import resource
 resource.setrlimit(resource.RLIMIT_AS,(64*1024*1024,64*1024*1024));os.nice(10)
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text())
 if cfg['siteOrigin']!=ORIGIN:raise ValueError('Unexpected destination')
 def exchange(body=None):
  raw=None if body is None else json.dumps(body,separators=(',',':')).encode();r=Request(ORIGIN+'/api/address-work',data=raw,headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
  with urlopen(r,timeout=30) as response:return json.load(response)
 while datetime.now(TZ)<datetime(2027,1,1,12,tzinfo=TZ):
  try:
   jobs=exchange().get('jobs',[])
   if jobs:
    stats=dict(x.split() for x in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines())
    maximum=int(Path('/sys/fs/cgroup/memory.max').read_text())
    if maximum-int(stats['anon'])-int(stats['kernel'])<172*1024*1024:time.sleep(15);continue
    job=jobs[0]
    try:ah_extract(ROOT,job,exchange)
    except Exception:exchange({'id':job['id'],'day':job['day'],'cutoff':job['cutoff'],'status':'error','generatedAt':time.time(),'rows':[]});print('address query failed',flush=True)
   else:time.sleep(10)
  except Exception:print('address query temporarily unavailable',flush=True);time.sleep(20)
if __name__=='__main__':main()
