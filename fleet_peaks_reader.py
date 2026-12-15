"""Independent bounded read-only archive analysis. Own outputs only, no collector control."""
import json,time,gzip,math,sqlite3,hashlib,os,fcntl,resource,sys
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request,urlopen
from google.transit import gtfs_realtime_pb2 as pb
from google.protobuf.message import DecodeError
TZ=ZoneInfo('Europe/Rome');FIRST='2026-11-07';LAST='2026-12-31';ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'
TYPES=['BEV','FILOBUS','HYDROGEN','DIESEL']
def classify(s):
 if s.startswith('E') and s[1:].isdigit():return 'BEV'
 if s.isdigit():return 'FILOBUS' if s.startswith('7') else 'HYDROGEN' if s.startswith('9') else 'DIESEL'
 return None
def counts(labels):
 c={k:0 for k in TYPES}
 for label in labels:c[classify(label)]+=1
 return dict(total=sum(c.values()),**c)
def plans(root,day):
 p=root/day/'schedule.sqlite'
 if not p.is_file():return {}
 with sqlite3.connect('file:'+str(p)+'?mode=ro',uri=True) as db:
  return {t:(r,a,b) for t,r,a,b in db.execute('SELECT t.trip,t.route,MIN(COALESCE(s.departure,s.arrival)),MAX(COALESCE(s.arrival,s.departure)) FROM trips t JOIN stops s ON t.trip=s.trip GROUP BY t.trip')}
def snapshot_labels(feed,req,day,schedules):
 labels=set();epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp();trips=schedules[day]
 for e in feed.entity:
  if e.is_deleted or not e.HasField('vehicle'):continue
  v=e.vehicle;label=v.vehicle.label.strip().upper()
  if not classify(label) or not v.HasField('position'):continue
  ts=v.timestamp if v.HasField('timestamp') else feed.header.timestamp
  lat,lon=v.position.latitude,v.position.longitude
  if not -60<=req-ts<=120 or not math.isfinite(lat) or not math.isfinite(lon) or not(38<=lat<=41 and 7<=lon<=11):continue
  tid=v.trip.trip_id;sd=v.trip.start_date
  if sd:
   if sd!=day.replace('-','') or tid not in trips:continue
  else:
   possible=[d for d,t in schedules.items() if tid in t and datetime.fromisoformat(d).replace(tzinfo=TZ).timestamp()+t[tid][1]-3600<=ts<=datetime.fromisoformat(d).replace(tzinfo=TZ).timestamp()+t[tid][2]+3600]
   if possible!=[day]:continue
  _,a,b=trips[tid]
  if epoch+a-3600<=ts<=epoch+b+3600:labels.add(label)
 return labels

def analyze(root,day,throttle=.008):
 epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp();schedules={}
 for offset in [-1,0,1]:
  d=(datetime.fromisoformat(day)+timedelta(days=offset)).date().isoformat();schedules[d]=plans(root,d)
 trips=schedules[day]
 if not trips:raise ValueError('No frozen schedule')
 start=epoch+min(a for _,a,b in trips.values());end=epoch+max(b for _,a,b in trips.values())
 plan=json.loads((root/day/'plan.json').read_text())
 if datetime.fromisoformat(plan['collection_end']).timestamp()>time.time():raise ValueError('Service day not concluded')
 h0=int((start-epoch)//3600);h1=max(h0,int((end-epoch-.001)//3600))
 if h1-h0>71:raise ValueError('Unbounded schedule')
 hours={h:{'hour':h,'peak':None,'unique':set(),'files':0,'fresh':0,'empty':0,'invalid':0,'stale':0,'firstRequest':None,'lastRequest':None,'maxGapSeconds':0,'requestGaps':0} for h in range(h0,h1+1)}
 all_labels=set();peak=None;q={'files':0,'fresh':0,'empty':0,'invalid':0,'stale':0,'requestGaps':0,'maxRequestGapSeconds':0,'invalidUnassigned':0};previous=None
 files=sorted((root/day/'snapshots').rglob('*-vehicle-positions.json'),key=lambda p:p.name)
 if len(files)>10000:raise ValueError('Archive bound exceeded')
 for p in files:
  z=None
  try:
   m=json.loads(p.read_text());req=datetime.fromisoformat(m['requested_at']).timestamp();h=int((req-epoch)//3600)
   if not start-120<=req<=end+120 or h not in hours:continue
   z=hours[h];q['files']+=1;z['files']+=1
   if previous is not None:
    gap=req-previous;q['maxRequestGapSeconds']=max(q['maxRequestGapSeconds'],gap);q['requestGaps']+=int(gap>90)
    if gap>90:
     for hour,affected in hours.items():
      if max(previous,start,epoch+hour*3600)<min(req,end,epoch+(hour+1)*3600):affected['requestGaps']+=1
   previous=req
   if z['lastRequest'] is not None:z['maxGapSeconds']=max(z['maxGapSeconds'],req-z['lastRequest'])
   z['firstRequest']=z['firstRequest'] or req;z['lastRequest']=req
   if not m.get('valid_gtfs_rt') or m.get('http_status')!=200:q['invalid']+=1;z['invalid']+=1;continue
   raw=gzip.decompress(p.with_suffix('.pb.gz').read_bytes())
   if hashlib.sha256(raw).hexdigest()!=m.get('sha256'):q['invalid']+=1;z['invalid']+=1;continue
   feed=pb.FeedMessage();feed.ParseFromString(raw)
   if not -60<=req-feed.header.timestamp<=120:q['stale']+=1;z['stale']+=1;continue
   q['fresh']+=1;z['fresh']+=1
   if not feed.entity:q['empty']+=1;z['empty']+=1;continue
   labels=snapshot_labels(feed,req,day,schedules);all_labels.update(labels);z['unique'].update(labels)
   point={**counts(labels),'at':req,'feedAt':feed.header.timestamp,'file':str(p.relative_to(root/day)),'sha256':m['sha256']}
   if z['peak'] is None or point['total']>z['peak']['total']:z['peak']=point
   if peak is None or point['total']>peak['total']:peak=point
  except (OSError,ValueError,KeyError,TypeError,EOFError,DecodeError):
   q['invalid']+=1
   if z is not None:z['invalid']+=1
   else:q['invalidUnassigned']+=1
  if throttle:time.sleep(throttle)
 result=[]
 for h,z in hours.items():
  z['unique']=counts(z['unique']);a=max(start,epoch+h*3600);b=min(end,epoch+(h+1)*3600)
  z['from']=a;z['to']=b;z['partial']=bool(z['invalid'] or z['stale'] or z['empty'] or not z['fresh'] or z['maxGapSeconds']>90 or z['requestGaps'] or z['firstRequest'] is None or z['firstRequest']>a+120 or z['lastRequest']<b-120);result.append(z)
 return {'schemaVersion':1,'day':day,'generatedAt':time.time(),'serviceStart':start,'serviceEnd':end,'peak':peak,'unique':counts(all_labels),'hours':result,'quality':q,'partial':bool(q['requestGaps'] or q['invalidUnassigned'] or any(z['partial'] for z in result)),'source':'VehiclePositions archiviati + programma congelato; solo GPS freschi associati. Picco tra fotografie campionate, non massimo fisico certificato.'}

def main():
 root=Path('/var/data');out=root/'ctm-fleet-peaks';out.mkdir(exist_ok=True)
 lock=(out/'reader.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 resource.setrlimit(resource.RLIMIT_AS,(96*1024*1024,96*1024*1024));os.nice(15)
 cfg=json.loads((root/'.ctm-dashboard-reader.json').read_text());assert cfg['siteOrigin']==ORIGIN
 def send(value):
  body=json.dumps(value,separators=(',',':')).encode();req=Request(ORIGIN+'/api/fleet-peaks',data=body,method='POST',headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
  with urlopen(req,timeout=60) as r:assert r.status==200
 def job(day):
  p=out/(day+'.json')
  if p.exists():value=json.loads(p.read_text())
  else:
   value=analyze(root,day);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(value,separators=(',',':')));tmp.replace(p)
  send(value);(out/(day+'.sent')).touch();print('PEAK_PUBLISHED',day,value['peak']['total'] if value['peak'] else None,flush=True)
 while True:
  try:
   now=datetime.now(TZ);last=min(LAST,(now.date()-timedelta(days=1)).isoformat())
   if now.hour>=6:
    days=[];d=datetime.fromisoformat(last)
    while d.date().isoformat()>=FIRST:days.append(d.date().isoformat());d-=timedelta(days=1)
    for day in days:
     if (out/(day+'.sent')).exists():continue
     stats=dict(line.split() for line in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines());used=int(stats.get('anon',0))+int(stats.get('kernel',0));limit=int(Path('/sys/fs/cgroup/memory.max').read_text())
     if limit-used<180*1024*1024:print('PEAK_DEFER_MEMORY',flush=True);break
     job(day)
   if last==LAST and (out/(LAST+'.sent')).exists() and len(list(out.glob('*.sent')))>=55:return
  except Exception as e:print('PEAK_RETRY',type(e).__name__,str(e)[:160],flush=True)
  time.sleep(300)
if __name__=='__main__':main()
