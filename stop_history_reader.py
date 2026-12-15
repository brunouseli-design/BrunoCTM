"""On-demand, bounded read-only stop history queries. Never alters original archives."""
import csv,fcntl,gzip,io,json,math,os,sqlite3,time,zipfile
from datetime import datetime,timedelta
from pathlib import Path
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2 as pb
TZ=ZoneInfo('Europe/Rome');ROOT=Path('/var/data');ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'

def distance(a,b):
 lat,lon=a;la,lo=b;r=math.pi/180
 h=math.sin((la-lat)*r/2)**2+math.cos(lat*r)*math.cos(la*r)*math.sin((lo-lon)*r/2)**2
 return 12742000*math.atan2(math.sqrt(h),math.sqrt(max(0,1-h)))

def load_visits(root,day,stop):
 base=root/day;epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  visits={}
  for trip,seq,a,d in db.execute('SELECT trip,seq,arrival,departure FROM stops WHERE stop=?',(stop,)):
   visits.setdefault(trip,[]).append({'seq':seq,'planned':epoch+(a if a is not None else d)})
  bounds={t:(epoch+a,epoch+b) for t,a,b in db.execute('SELECT trip,min(coalesce(arrival,departure)),max(coalesce(departure,arrival)) FROM stops GROUP BY trip') if t in visits}
 coords=None
 with zipfile.ZipFile(base/'static.zip') as z:
  for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'),encoding='utf-8-sig')):
   if r['stop_id']==stop:coords=(float(r['stop_lat']),float(r['stop_lon']));break
 if not coords:raise ValueError('Unknown stop')
 adjacent={}
 for offset in [-1,1]:
  other=(datetime.fromisoformat(day)+timedelta(days=offset)).date().isoformat();p=root/other/'schedule.sqlite'
  if not p.exists():continue
  ep=datetime.fromisoformat(other).replace(tzinfo=TZ).timestamp()
  with sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True) as db:
   for t,a,b in db.execute('SELECT trip,min(coalesce(arrival,departure)),max(coalesce(departure,arrival)) FROM stops GROUP BY trip'):
    if t in visits:adjacent.setdefault(t,[]).append((ep+a,ep+b))
 return visits,bounds,coords,adjacent

def match_day(v,ts,day,bounds,adjacent):
 own=day.replace('-','');sd=v.trip.start_date
 a,b=bounds
 if sd and sd!=own:
  try:h,m,s=map(int,v.trip.start_time.split(':'));clock=h*3600+m*60+s
  except ValueError:return False
  epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
  if not(a-epoch>=86400 and sd==datetime.fromtimestamp(ts,TZ).strftime('%Y%m%d') and clock==int(a-epoch)%86400):return False
 if not a-1800<=ts<=b+3600:return False
 if not sd and any(x-1800<=ts<=y+3600 for x,y in adjacent):return False
 return True

def choose_visit(visits,ts,seq=None):
 cs=[v for v in visits if abs(v['planned']-ts)<=2700 and (seq is None or abs(v['seq']-seq)<=1)]
 cs.sort(key=lambda v:abs(v['planned']-ts))
 if not cs or len(cs)>1 and abs(abs(cs[1]['planned']-ts)-abs(cs[0]['planned']-ts))<300:return None
 return cs[0]

def extract(root,job,publish=lambda v:None,throttle=.02):
 day,stop=job['day'],job['stop'];visits,bounds,target,adjacent=load_visits(root,day,stop)
 paths=sorted((root/day/'snapshots').rglob('*-vehicle-positions.json'),key=lambda p:p.name)
 if len(paths)>10000:raise ValueError('Archive exceeds bounded query')
 events={};previous={};seen=set();requests=[];valid=empty=stale=bad=0;asof=None;lastpub=0;now=time.time()
 def payload(status,done):
  finish=max((b for a,b in bounds.values()),default=now)+1800
  complete=now>=finish and bool(requests) and max(requests)>=finish-90
  return {'day':day,'stop':stop,'status':status,'generatedAt':time.time(),'asOf':asof,'complete':complete,'progress':{'done':done,'total':len(paths)},'quality':{'filesRead':done,'freshFiles':valid,'emptyFiles':empty,'staleFiles':stale,'unreadableFiles':bad,'requestGaps':sum(b-a>90 for a,b in zip(requests,requests[1:])),'maximumRequestGapSeconds':max((b-a for a,b in zip(requests,requests[1:])),default=0)},'rows':sorted(events.values(),key=lambda r:r['at'])}
 for i,p in enumerate(paths):
  try:
   m=json.loads(p.read_text());req=datetime.fromisoformat(m['requested_at']).timestamp()
   if req>now:continue
   requests.append(req);asof=max(asof or req,req)
   if not m.get('valid_gtfs_rt'):bad+=1;continue
   f=pb.FeedMessage();f.ParseFromString(gzip.decompress(p.with_suffix('.pb.gz').read_bytes()));stamp=f.header.timestamp
   if not -60<=req-stamp<=120:stale+=1;continue
   valid+=1
   if not f.entity:empty+=1
   for e in f.entity:
    if e.is_deleted or not e.HasField('vehicle'):continue
    v=e.vehicle;tid=v.trip.trip_id
    if tid not in visits or not v.HasField('position'):continue
    ts=v.timestamp if v.HasField('timestamp') else stamp
    if ts>now or not -60<=req-ts<=120 or not match_day(v,ts,day,bounds[tid],adjacent.get(tid,[])):continue
    point=(v.position.latitude,v.position.longitude);label=v.vehicle.label.strip()
    if not label or not all(map(math.isfinite,point)) or not(-90<=point[0]<=90 and -180<=point[1]<=180):continue
    key=(tid,label);dedup=(tid,label,ts)
    if dedup in seen:continue
    seen.add(dedup);seq=v.current_stop_sequence if v.HasField('current_stop_sequence') else None
    visit=choose_visit(visits[tid],ts,seq);prev=previous.get(key)
    if prev and ts<=prev[0]:continue
    d=distance(point,target);at=ts;basis='gps_near_stop';before=None;after=None
    if visit and prev and 0<ts-prev[0]<=75:
     dt=ts-prev[0];lat0=target[0]*math.pi/180
     xy=lambda p:((p[1]-target[1])*111195*math.cos(lat0),(p[0]-target[0])*111195)
     x,y=xy(prev[1]);xx,yy=xy(point);dx,dy=xx-x,yy-y;length=math.hypot(dx,dy)
     seqok=seq is None or prev[2] is None or 0<=seq-prev[2]<=1
     if seqok and 1<length<=min(700,35*dt):
      fraction=-(x*dx+y*dy)/(length*length);dd=math.hypot(x+fraction*dx,y+fraction*dy)
      if 0<=fraction<=1 and dd<=40 and dd<d:
       d=dd;at=prev[0]+fraction*dt;basis='gps_segment_crossing';before=prev[0];after=ts
    previous[key]=(ts,point,seq)
    if not visit or d>80:continue
    k=(tid,visit['seq'],label);old=events.get(k)
    if old is None or d<old['distance']:
     events[k]={'trip':tid,'seq':visit['seq'],'label':label,'at':round(at,1),'distance':round(d,1),'basis':basis,'before':before,'after':after}
  except (OSError,ValueError,KeyError,TypeError,DecodeError):bad+=1
  finally:
   if time.monotonic()-lastpub>10:publish(payload('processing',i+1));lastpub=time.monotonic()
   if throttle:time.sleep(throttle)
 result=payload('ready',len(paths));publish(result);return result

def main():
 lock=(ROOT/'ctm-stop-history.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 import resource
 resource.setrlimit(resource.RLIMIT_AS,(128*1024*1024,128*1024*1024))
 os.nice(10)
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text())
 if cfg['siteOrigin']!=ORIGIN:raise ValueError('Unexpected destination')
 def exchange(body=None):
  raw=None if body is None else json.dumps(body,separators=(',',':')).encode()
  r=Request(ORIGIN+'/api/stop-history-work',data=raw,headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
  with urlopen(r,timeout=30) as response:return json.load(response)
 while datetime.now(TZ)<datetime(2027,1,1,12,tzinfo=TZ):
  try:
   jobs=exchange().get('jobs',[])
   if jobs:
    job=jobs[0]
    try:extract(ROOT,job,exchange)
    except Exception:
     exchange({'day':job['day'],'stop':job['stop'],'status':'error','generatedAt':time.time(),'asOf':None,'rows':[]})
     print('stop-history query failed',flush=True)
   else:time.sleep(5)
  except Exception:
   print('stop-history temporarily unavailable',flush=True);time.sleep(15)
if __name__=='__main__':main()
