import csv,io,json,math,gzip,sqlite3,zipfile,time,os,resource
from pathlib import Path
from collections import Counter,defaultdict
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
ROOT=Path('/var/data');OUT=Path(os.environ.get('CTM_FLEET_OUT',str(ROOT/'ctm-fleet-stays')));OUT.mkdir(exist_ok=True);TZ=ZoneInfo('Europe/Rome')
START=os.environ.get('CTM_FLEET_START','2026-11-07');END=os.environ.get('CTM_FLEET_END','2026-11-13');rows={};quality=[]
def midnight(day):return datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
def load(day):
 base=ROOT/day
 if not (base/'schedule.sqlite').exists():return {}
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  return {t:(r,a,b) for t,r,a,b in db.execute('SELECT t.trip,t.route,MIN(COALESCE(s.departure,s.arrival)),MAX(COALESCE(s.arrival,s.departure)) FROM trips t JOIN stops s ON t.trip=s.trip GROUP BY t.trip')}
def km(a,b):
 x,y=map(math.radians,[a[0],b[0]]);dx=x-y;dy=math.radians(a[1]-b[1]);h=math.sin(dx/2)**2+math.cos(x)*math.cos(y)*math.sin(dy/2)**2
 return 6371.0088*2*math.asin(min(1,math.sqrt(h)))
def classify(s):
 if s.upper().startswith('E') and s[1:].isdigit():return 'BEV'
 if s.isdigit() and s.startswith('7'):return 'FILOBUS'
 if s.isdigit() and s.startswith('9'):return 'HYDROGEN'
 if s.isdigit():return 'DIESEL'
 return None
def save(status):
 value={'status':status,'periodStart':START,'periodEnd':END,'currentServiceDateExcluded':datetime.now(TZ).date().isoformat(),'generatedAt':datetime.now(TZ).isoformat(),'method':{'distance':'Somma geodetica GPS tra osservazioni fresche della stessa matricola e corsa; stima, non odometro e non percorso completo','maximumGapSeconds':90,'maximumSpeedKmh':100,'timestampFreshnessSeconds':120,'dailyMean':'totali / giornate con riscontro GPS associato','shiftCount':None,'shiftReason':'Nessun abbinamento verificato matricola-turno macchina','dailyFiles':'Protobuf VehiclePositions archiviati nella cartella di servizio; SQLite e routes.txt congelati della stessa giornata','tripWindowToleranceSeconds':3600},'qualityByDay':quality,'vehicles':[]}
 for label,r in sorted(rows.items()):
  v={k:x for k,x in r.items() if k!='days'};v['days']=r['days'];v['usedDays']=len(r['days']);v['km']=sum(d['km'] for d in r['days'].values());v['observableHours']=sum(d['seconds'] for d in r['days'].values())/3600;v['routes']=sorted({l for d in r['days'].values() for l in d['routes']});v['shiftCount']=sum(len(d.get('stays',[])) for d in r['days'].values());v['lineChanges']=sum(max(0,len(d.get('stays',[]))-1) for d in r['days'].values())
  value['vehicles'].append(v)
 temp=OUT/'result.tmp';temp.write_text(json.dumps(value,ensure_ascii=False));temp.replace(OUT/'result.json')
for i in range((datetime.fromisoformat(END)-datetime.fromisoformat(START)).days+1):
 day=(datetime.fromisoformat(START)+timedelta(days=i)).date().isoformat();base=ROOT/day;plan=json.loads((base/'plan.json').read_text());assert datetime.fromisoformat(plan['collection_end']).timestamp()<time.time(),'unfinished service day'
 adjacent={(datetime.fromisoformat(day)+timedelta(days=j)).date().isoformat():None for j in [-1,0,1]}
 for d in adjacent:adjacent[d]=load(d)
 trips=adjacent[day];epoch=midnight(day);names={}
 with zipfile.ZipFile(base/'static.zip') as z:
  for r in csv.DictReader(io.TextIOWrapper(z.open('routes.txt'),encoding='utf-8-sig')):names[r['route_id']]=r.get('route_short_name') or r['route_id']
 files=sorted((base/'snapshots').rglob('*-vehicle-positions.pb.gz'));q=Counter();last={};firstReq=None;lastReq=None
 for n,p in enumerate(files):
  q['archivedFiles']+=1
  try:
   meta=json.loads(p.with_name(p.name.replace('.pb.gz','.json')).read_text());req=datetime.fromisoformat(meta['requested_at']).timestamp();firstReq=min(firstReq or req,req);lastReq=max(lastReq or req,req)
   if not meta.get('valid_gtfs_rt') or meta.get('http_status')!=200:q['invalidAcquisitions']+=1;continue
   m=pb.FeedMessage();m.ParseFromString(gzip.decompress(p.read_bytes()));stamp=m.header.timestamp
   if not -60<=req-stamp<=120:q['staleHeaders']+=1;continue
   q['validSnapshots']+=1;q['emptySnapshots']+=int(not m.entity);q['allVehicleEntities']+=len(m.entity)
   for e in m.entity:
    if not e.HasField('vehicle'):continue
    v=e.vehicle;label=v.vehicle.label.strip();typ=classify(label)
    if not typ:continue
    q['targetEntities']+=1
    if not v.HasField('position'):q['noPosition']+=1;continue
    ts=v.timestamp if v.HasField('timestamp') else stamp
    if not -60<=req-ts<=120:q['staleEntities']+=1;continue
    lat,lon=v.position.latitude,v.position.longitude
    if not math.isfinite(lat) or not math.isfinite(lon) or not(38<=lat<=41 and 7<=lon<=11):q['invalidOrOutsideRegionalGPS']+=1;continue
    tid=v.trip.trip_id;sd=v.trip.start_date
    if sd:
     if sd!=day.replace('-',''):q['otherServiceDate']+=1;continue
     if tid not in trips:q['unknownTrip']+=1;continue
    else:
     possible=[d for d,t in adjacent.items() if tid in t and midnight(d)+t[tid][1]-3600<=ts<=midnight(d)+t[tid][2]+3600]
     if possible!=[day]:q['ambiguousOrOtherDate']+=1;continue
     q['dateInferred']+=1
    route,a,b=trips[tid]
    if not epoch+a-3600<=ts<=epoch+b+3600:q['outsideTripWindow']+=1;continue
    route=names.get(route,route);q['matchedTargetEntities']+=1
    row=rows.setdefault(label,{'label':label,'type':typ,'days':{}});d=row['days'].setdefault(day,{'km':0.,'seconds':0.,'samples':0,'routes':{},'first':ts,'last':ts,'longGaps':0,'tripChanges':0,'unrealisticSegments':0,'duplicates':0,'kmGap60':0.,'kmGap120':0.})
    lr=d['routes'].setdefault(route,{'samples':0,'km':0.,'seconds':0.,'trips':[]});d['samples']+=1;lr['samples']+=1;d['first']=min(d['first'],ts);d['last']=max(d['last'],ts)
    if tid not in lr['trips']:lr['trips'].append(tid)
    prev=last.get(label)
    stays=d.setdefault('stays',[])
    if prev and ts<=prev[0]:
     d['duplicates']+=1;continue
    if not stays or stays[-1]['line']!=route:
     stays.append({'line':route,'first':ts,'last':ts,'seconds':0.,'km':0.,'samples':0,'gaps':0,'gapSeconds':0.})
    stay=stays[-1];stay['last']=ts;stay['samples']+=1
    if prev and ts-prev[0]>90:stay['gaps']+=1;stay['gapSeconds']+=ts-prev[0]
    if prev:
     pt,plat,plon,ptrip=prev;dt=ts-pt
     if dt<=0:d['duplicates']+=1;continue
     if tid!=ptrip:d['tripChanges']+=1
     elif dt>120:d['longGaps']+=1
     else:
      dist=km((plat,plon),(lat,lon));speed=dist/dt*3600
      if speed>100:d['unrealisticSegments']+=1
      else:
       if dt<=60:d['kmGap60']+=dist
       if dt<=120:d['kmGap120']+=dist
       if dt<=90:d['km']+=dist;d['seconds']+=dt;lr['km']+=dist;lr['seconds']+=dt;stay['km']+=dist;stay['seconds']+=dt
       else:d['longGaps']+=1
    last[label]=(ts,lat,lon,tid)
  except (OSError,ValueError,gzip.BadGzipFile) as err:q['unreadableFiles']+=1
  if n%500==0:print('PROGRESS',day,n,len(files),flush=True)
 q=dict(q);q.update(serviceDate=day,scheduledTrips=len(trips),firstRequest=firstReq,lastRequest=lastReq,collectionEnd=plan['collection_end']);quality.append(q);save('running');print('DAY_DONE',day,'vehicles',len(rows),'peak_kb',resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,flush=True)
save('complete');print('COMPLETE',len(rows),flush=True)
