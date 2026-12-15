"""Finite, streaming backfill of derived stop evidence. Original archives opened read-only."""
import csv,io,zipfile,sqlite3,json,gzip,math,time,os,sys,fcntl,hashlib,itertools,gc,ctypes
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request,urlopen
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2 as pb
TZ=ZoneInfo('Europe/Rome');ROOT=Path('/var/data');OUT=ROOT/'ctm-line-crossings-v1';ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'
def atomic(path,v):
 t=path.with_suffix('.tmp');t.write_text(json.dumps(v,ensure_ascii=False,separators=(',',':')));t.replace(path)
def exchange(v):
 # Use the existing service authentication privately; never print or export its value.
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text());assert cfg['siteOrigin']==ORIGIN
 raw=json.dumps(v,separators=(',',':')).encode()
 req=Request(ORIGIN+'/api/line-crossings-work',data=raw,headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
 with urlopen(req,timeout=90) as r:return json.load(r)
def dist(a,b):return math.hypot((b[0]-a[0])*111195,(b[1]-a[1])*86140)
def vector(a,b):return ((b[0]-a[0])*111195,(b[1]-a[1])*86140)
def project(a,b,c):
 v=vector(a,b);w=vector(a,c);n=v[0]**2+v[1]**2
 f=(v[0]*w[0]+v[1]*w[1])/n if n else -1
 return f,math.hypot(w[0]-f*v[0],w[1]-f*v[1])
def process(day):
 base=ROOT/day;plan=json.loads((base/'plan.json').read_text());end=datetime.fromisoformat(plan['collection_end']).timestamp();assert time.time()>end and day<datetime.now(TZ).date().isoformat()
 adjacent=[]
 for offset in [-1,1]:
  other=(datetime.fromisoformat(day)+timedelta(days=offset)).date().isoformat();q=ROOT/other/'schedule.sqlite'
  if q.exists():
   with sqlite3.connect(q.as_uri()+'?mode=ro',uri=True) as ad:
    ep=datetime.fromisoformat(other).replace(tzinfo=TZ).timestamp();adjacent.append({t:(ep+a,ep+b) for t,a,b in ad.execute('select trip,min(coalesce(arrival,departure)),max(coalesce(departure,arrival)) from stops group by trip')})
 epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp();db=sqlite3.connect((base/'schedule.sqlite').as_uri()+'?mode=ro',uri=True)
 routes=dict(db.execute('select trip,route from trips'));trips={}
 for t,seq,stop,a,d in db.execute('select trip,seq,stop,arrival,departure from stops order by trip,seq'):trips.setdefault(t,[]).append((seq,stop,epoch+(a if a is not None else d)))
 db.close();coords={};names={};rnames={}
 with zipfile.ZipFile(base/'static.zip') as z:
  for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'),encoding='utf-8-sig')):coords[r['stop_id']]=(float(r['stop_lat']),float(r['stop_lon']));names[r['stop_id']]=r['stop_name']
  for r in csv.DictReader(io.TextIOWrapper(z.open('routes.txt'),encoding='utf-8-sig')):rnames[r['route_id']]=r.get('route_short_name') or r['route_id']
 cache=OUT/(day+'.sqlite');c=sqlite3.connect(cache);c.executescript('create table if not exists events(label text,trip text,seq integer,at real,distance real,basis text,before real,after real,explicit integer,primary key(label,trip,seq));create table if not exists gaps(label text,trip text,a real,b real);create table if not exists used(label text,trip text,primary key(label,trip));delete from events;delete from gaps;delete from used;')
 previous={};progress={};quality={'files':0,'unreadable':0,'stale':0,'freshEntities':0,'ambiguous':0};files=sorted((base/'snapshots').glob('*/*vehicle-positions.pb.gz'))
 for p in files:
  quality['files']+=1
  try:
   meta=json.loads(p.with_name(p.name.replace('.pb.gz','.json')).read_text());req=datetime.fromisoformat(meta['requested_at']).timestamp()
   if not meta.get('valid_gtfs_rt') or meta.get('http_status')!=200:quality['unreadable']+=1;continue
   feed=pb.FeedMessage();feed.ParseFromString(gzip.decompress(p.read_bytes()))
   if not -60<=req-feed.header.timestamp<=120:quality['stale']+=1;continue
   for e in feed.entity:
    if not e.HasField('vehicle') or e.is_deleted:continue
    v=e.vehicle;t=v.trip.trip_id;label=v.vehicle.label.strip();sd=v.trip.start_date
    if t not in trips or not label or not v.HasField('timestamp') or not v.HasField('position'):continue
    ts=int(v.timestamp);point=(v.position.latitude,v.position.longitude);visits=trips[t]
    if not all(map(math.isfinite,point)) or not -60<=req-ts<=120 or not visits[0][2]-3600<=ts<=visits[-1][2]+3600:continue
    if sd and sd!=day.replace('-',''):continue
    # Missing service date is ambiguous around midnight; exclude rather than assign another day.
    if not sd and any(t in ad and ad[t][0]-3600<=ts<=ad[t][1]+3600 for ad in adjacent):continue
    key=(label,t);prev=previous.get(label)
    if prev and ts<=prev[0]:continue
    quality['freshEntities']+=1;c.execute('insert or ignore into used values(?,?)',key)
    same=prev and prev[2]==t;dt=ts-prev[0] if same else None
    if same and dt>90:c.execute('insert into gaps values(?,?,?,?)',(label,t,prev[0],ts))
    previous[label]=(ts,point,t)
    movement=vector(prev[1],point) if same else (0,0);length=math.hypot(*movement);validSegment=same and 0<dt<=90 and 1<length<=dt*100/3.6
    seq=v.current_stop_sequence if v.HasField('current_stop_sequence') else None
    candidates=[]
    for i,(sq,stop,planned) in enumerate(visits):
     if sq<progress.get(key,-1) or abs(ts-planned)>2700 or seq is not None and abs(sq-seq)>1 or stop not in coords:continue
     target=coords[stop];d=dist(point,target);at=ts;before=after=ts;basis='gps_near_stop'
     if d>40 and (not validSegment or min(prev[1][0],point[0])-.0005>target[0] or max(prev[1][0],point[0])+.0005<target[0] or min(prev[1][1],point[1])-.0006>target[1] or max(prev[1][1],point[1])+.0006<target[1]):continue
     heading=None
     for j in ([i+1,i-1] if i+1<len(visits) else [i-1]):
      if 0<=j<len(visits) and visits[j][1] in coords:
       other=coords[visits[j][1]];h=vector(target,other) if j>i else vector(other,target)
       if math.hypot(*h)>20:heading=h;break
     explicit=v.HasField('current_status') and int(v.current_status)==1 and v.HasField('stop_id') and v.stop_id==stop
     direction=heading and length>3 and (heading[0]*movement[0]+heading[1]*movement[1])/(math.hypot(*heading)*length)>.5
     if not explicit and not direction:continue
     if validSegment:
      f,dd=project(prev[1],point,target)
      if 0<=f<=1 and dd<=40 and dd<d:at=prev[0]+f*dt;d=dd;before=prev[0];after=ts;basis='gps_segment_crossing'
     if d<=40:candidates.append((d,sq,stop,at,basis,before,after,int(explicit)))
    candidates.sort()
    if len(candidates)>1 and candidates[1][0]-candidates[0][0]<10:quality['ambiguous']+=1;continue
    if candidates:
     d,sq,stop,at,basis,before,after,explicit=candidates[0];old=c.execute('select distance from events where label=? and trip=? and seq=?',(label,t,sq)).fetchone()
     if old is None or d<old[0]:c.execute('insert or replace into events values(?,?,?,?,?,?,?,?,?)',(label,t,sq,round(at,1),round(d,1),basis,before,after,explicit));progress[key]=sq
  except (OSError,ValueError,KeyError,TypeError,DecodeError):quality['unreadable']+=1
  if quality['files']%240==0:c.commit();atomic(OUT/'state.json',{'day':day,'status':'processing','files':quality['files'],'total':len(files)});print(day,quality['files'],len(files),flush=True)
  time.sleep(.006)
 c.commit();used=list(c.execute('select label,trip from used'));used.sort(key=lambda x:(rnames.get(routes[x[1]],routes[x[1]]).upper(),x[0],x[1]));lines=set();totalRows=0;batch=[];batchRows=0
 for (line,label),group in itertools.groupby(used,key=lambda x:(rnames.get(routes[x[1]],routes[x[1]]).upper(),x[0])):
  observations=[]
  for label,t in group:
   events={r[0]:r[1:] for r in c.execute('select seq,at,distance,basis,before,after,explicit from events where label=? and trip=?',(label,t))};gaps=list(c.execute('select a,b from gaps where label=? and trip=?',(label,t)));prev=None
   for sq,stop,planned in trips[t]:
    r={'trip':t,'label':label,'seq':sq,'stop':stop,'name':names.get(stop,stop),'planned':planned,'at':None,'distance':None,'basis':'no_observation','elapsed':None,'gap':False}
    if sq in events:
     at,d,basis,before,after,explicit=events[sq];r.update(at=at,distance=d,basis=basis,before=before,after=after,explicitStoppedAt=bool(explicit))
     if prev and prev['at'] is not None and at>=prev['at']:
      r['gap']=any(a<at and b>prev['at'] for a,b in gaps);r['elapsed']=None if r['gap'] else round(at-prev['at'],1)
    observations.append(r);prev=r
  payload={'schema':1,'day':day,'line':line,'label':label,'status':'complete','generatedAt':time.time(),'quality':quality,'rows':observations};batch.append(payload);batchRows+=len(observations);lines.add(line);totalRows+=len(observations)
  if len(batch)>=20 or batchRows>=8000:
   ack=exchange({'schema':1,'day':day,'status':'batch','items':batch});assert ack.get('status')=='stored';batch=[];batchRows=0
 if batch:
  ack=exchange({'schema':1,'day':day,'status':'batch','items':batch});assert ack.get('status')=='stored'
 exchange({'schema':1,'day':day,'status':'day_complete','generatedAt':time.time(),'quality':quality,'lines':sorted(lines)})
 c.close();atomic(OUT/(day+'.done.json'),{'quality':quality,'lines':sorted(lines),'finishedAt':datetime.now(TZ).isoformat()});print('DAY_COMPLETE',day,len(used),totalRows,flush=True)
def main():
 OUT.mkdir(exist_ok=True);lock=(OUT/'backfill.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);os.nice(15)
 start=datetime.fromisoformat(sys.argv[1] if len(sys.argv)>1 else '2026-11-07');end=min(datetime.now(TZ).date()-timedelta(days=1),datetime(2026,12,31).date())
 if '--single' in sys.argv:end=min(end,start.date())
 for n in range((end-start.date()).days+1):
  day=(start+timedelta(days=n)).date().isoformat()
  if (OUT/(day+'.done.json')).exists():continue
  atomic(OUT/'state.json',{'day':day,'status':'starting'})
  try:
   process(day);gc.collect();ctypes.CDLL(None).malloc_trim(0)
  except Exception as e:atomic(OUT/'state.json',{'day':day,'status':'error','errorType':type(e).__name__});raise
 atomic(OUT/'state.json',{'status':'complete','through':end.isoformat(),'finishedAt':datetime.now(TZ).isoformat()})
if __name__=='__main__':main()
