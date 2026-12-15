"""Independent incremental vehicle usage. Original archives are read-only."""
import csv,fcntl,gzip,io,json,math,os,resource,shutil,sqlite3,time,zipfile
from datetime import datetime,timedelta
from pathlib import Path
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
ROOT=Path('/var/data');OUT=ROOT/'ctm-vehicle-usage-v1';TZ=ZoneInfo('Europe/Rome');ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'
def atomic(p,v):
 t=p.with_suffix('.tmp');t.write_text(json.dumps(v,separators=(',',':'),allow_nan=False));t.replace(p)
def geodesic_km(a,b):
 x,y=math.radians(a[0]),math.radians(b[0]);h=math.sin((x-y)/2)**2+math.cos(x)*math.cos(y)*math.sin(math.radians(a[1]-b[1])/2)**2
 return 12742.0176*math.asin(min(1,math.sqrt(h)))
def catalog(root,day,details=False):
 base=root/day
 if not (base/'schedule.sqlite').exists():return None
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  trips={tid:{'line':str(line),'start':a,'end':b} for tid,line,a,b in db.execute('SELECT t.trip,t.route,min(coalesce(s.arrival,s.departure)),max(coalesce(s.departure,s.arrival)) FROM trips t JOIN stops s ON t.trip=s.trip GROUP BY t.trip,t.route')}
  last=dict(db.execute('SELECT s.trip,s.stop FROM stops s JOIN (SELECT trip,max(seq) seq FROM stops GROUP BY trip) m ON s.trip=m.trip AND s.seq=m.seq')) if details else {}
 if details:
  with zipfile.ZipFile(base/'static.zip') as z:
   def rows(name):return csv.DictReader(io.TextIOWrapper(z.open(name),encoding='utf-8-sig'))
   routes={r['route_id']:r.get('route_short_name') or r['route_id'] for r in rows('routes.txt')};stops={r['stop_id']:r['stop_name'] for r in rows('stops.txt')}
   for r in rows('trips.txt'):
    if r['trip_id'] not in trips:continue
    t=trips[r['trip_id']];t['line']=routes.get(t['line'],t['line']);dest=r.get('trip_headsign','').strip();t['destination']=dest if dest and dest not in {'_','-'} else stops.get(last.get(r['trip_id']),'Destinazione non disponibile');t['direction']=r.get('direction_id','')
 return {'day':day,'epoch':datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp(),'trips':trips}
def match_service(tid,sd,ts,catalogs,day):
 target=next(c for c in catalogs if c['day']==day);t=target['trips'].get(tid)
 if not t:return None
 if sd:
  if sd!=day.replace('-',''):return None
 else:
  if len(catalogs)!=3:return None
  possible=[c['day'] for c in catalogs if tid in c['trips'] and c['epoch']+c['trips'][tid]['start']-3600<=ts<=c['epoch']+c['trips'][tid]['end']+3600]
  if possible!=[day]:return None
 return t if target['epoch']+t['start']-3600<=ts<=target['epoch']+t['end']+3600 else None
class Usage:
 def __init__(self,day,state=None):
  self.s=state or {'schema':1,'day':day,'cursor':'','previous':{},'vehicles':{},'quality':{'archivedFiles':0,'validSnapshots':0,'emptySnapshots':0,'staleHeaders':0,'invalidFiles':0,'noTimestamp':0,'ambiguousOrOtherDate':0,'firstRequest':None,'lastRequest':None,'collectionGaps':0}}
 def point(self,label,tid,t,ts,lat,lon):
  prev=self.s['previous'].get(label);v=self.s['vehicles'].setdefault(label,{'label':label,'samples':0,'duplicates':0,'longGaps':0,'unrealisticSegments':0,'tripChanges':0,'stays':[]})
  if prev and ts<=prev['at']:v['duplicates']+=1;return
  v['samples']+=1
  if not v['stays'] or v['stays'][-1]['line']!=t['line']:v['stays'].append({'line':t['line'],'first':ts,'last':ts,'seconds':0,'km':0,'samples':0,'gaps':0,'gapSeconds':0,'trips':{}})
  stay=v['stays'][-1];stay['last']=ts;stay['samples']+=1
  trip=stay['trips'].setdefault(tid,{'trip':tid,'direction':t.get('direction',''),'destination':t.get('destination',''),'first':ts,'last':ts,'samples':0,'seconds':0,'km':0});trip['last']=ts;trip['samples']+=1
  if prev:
   dt=ts-prev['at']
   if dt>90:stay['gaps']+=1;stay['gapSeconds']+=dt;v['longGaps']+=1
   if prev['trip']!=tid:v['tripChanges']+=1
   elif dt<=90:
    km=geodesic_km((prev['lat'],prev['lon']),(lat,lon))
    if km/dt*3600<=100:stay['seconds']+=dt;stay['km']+=km;trip['seconds']+=dt;trip['km']+=km
    else:v['unrealisticSegments']+=1
  self.s['previous'][label]={'at':ts,'lat':lat,'lon':lon,'trip':tid}
 def file(self,p,catalogs,now):
  q=self.s['quality'];q['archivedFiles']+=1
  try:
   meta=json.loads(p.read_text());req=datetime.fromisoformat(meta['requested_at']).timestamp()
   if not meta.get('valid_gtfs_rt') or req>now+60:q['invalidFiles']+=1;return
   if q['lastRequest'] and req-q['lastRequest']>90:q['collectionGaps']+=1
   q['firstRequest']=min(q['firstRequest'] or req,req);q['lastRequest']=max(q['lastRequest'] or req,req)
   feed=pb.FeedMessage();feed.ParseFromString(gzip.decompress(p.with_suffix('.pb.gz').read_bytes()))
   if not -60<=req-feed.header.timestamp<=120:q['staleHeaders']+=1;return
   q['validSnapshots']+=1
   if not feed.entity:q['emptySnapshots']+=1
   for e in feed.entity:
    if e.is_deleted or not e.HasField('vehicle'):continue
    v=e.vehicle;label=v.vehicle.label.strip().upper()
    if getattr(self,'target',None) and label!=self.target:continue
    if not label or not(label.isdigit() or label.startswith('E') and label[1:].isdigit()) or len(label)>9 or not v.HasField('position'):continue
    if not v.HasField('timestamp'):q['noTimestamp']+=1;continue
    ts=v.timestamp;lat,lon=v.position.latitude,v.position.longitude
    if ts>now+60 or not -60<=req-ts<=120 or not all(map(math.isfinite,(lat,lon))) or not(38<=lat<=41 and 7<=lon<=11):continue
    t=match_service(v.trip.trip_id,v.trip.start_date,ts,catalogs,self.s['day'])
    if not t:q['ambiguousOrOtherDate']+=1;continue
    self.point(label,v.trip.trip_id,t,ts,lat,lon)
  except Exception:q['invalidFiles']+=1
 def result(self,status,total,end):
  vehicles=[]
  for v in self.s['vehicles'].values():
   vehicles.append({**v,'stays':[{**s,'trips':list(s['trips'].values())} for s in v['stays']]})
  return {'schema':1,'day':self.s['day'],'status':status,'generatedAt':time.time(),'complete':status=='ready' and time.time()>=end+180,'vehicles':vehicles,'quality':self.s['quality'],'progress':{'done':self.s['quality']['archivedFiles'],'total':total}}
def scan(root,out,day,publish,budget=250,throttle=.035):
 c=catalog(root,day,True)
 if not c:raise ValueError('Missing frozen schedule')
 cats=[c]
 for n in [-1,1]:
  other=(datetime.fromisoformat(day)+timedelta(days=n)).date().isoformat();adj=catalog(root,other)
  if adj:cats.append(adj)
 statepath=out/(day+'.json');u=Usage(day,json.loads(statepath.read_text()) if statepath.exists() else None);paths=sorted((root/day/'snapshots').rglob('*-vehicle-positions.json'),key=lambda p:p.name);pending=[p for p in paths if p.name>u.s['cursor'] and time.time()-p.stat().st_mtime>5]
 for p in pending[:budget]:u.file(p,cats,time.time());u.s['cursor']=p.name;time.sleep(throttle)
 end=datetime.fromisoformat(json.loads((root/day/'plan.json').read_text())['collection_end']).timestamp();atomic(statepath,u.s);publish(u.result('processing' if len(pending)>budget else 'ready',len(paths),end))
class Track(Usage):
 def __init__(self,day,label,state=None):
  self.target=label
  self.s=state or {'schema':1,'day':day,'label':label,'cursor':'','lastAt':None,'points':[],'quality':{'archivedFiles':0,'validSnapshots':0,'emptySnapshots':0,'staleHeaders':0,'invalidFiles':0,'noTimestamp':0,'ambiguousOrOtherDate':0,'firstRequest':None,'lastRequest':None,'collectionGaps':0,'matchedPoints':0,'duplicates':0,'truncated':False}}
 def point(self,label,tid,t,ts,lat,lon):
  if label!=self.target:return
  if self.s['lastAt'] is not None and ts<=self.s['lastAt']:self.s['quality']['duplicates']+=1;return
  self.s['lastAt']=ts;self.s['quality']['matchedPoints']+=1
  if len(self.s['points'])>=20000:self.s['quality']['truncated']=True;return
  self.s['points'].append({'at':ts,'lat':lat,'lon':lon,'trip':tid,'line':t['line'],'direction':t.get('direction',''),'destination':t.get('destination','')})
 def result(self,status,total,end):
  return {'schema':1,'day':self.s['day'],'label':self.target,'status':status,'generatedAt':time.time(),'complete':status=='ready' and time.time()>=end+180,'points':self.s['points'],'quality':self.s['quality'],'progress':{'done':self.s['quality']['archivedFiles'],'total':total}}
def scan_track(root,out,day,label,publish,budget=250,throttle=.035):
 c=catalog(root,day,True)
 if not c:raise ValueError('Missing frozen schedule')
 cats=[c]
 for n in [-1,1]:
  other=(datetime.fromisoformat(day)+timedelta(days=n)).date().isoformat();adj=catalog(root,other)
  if adj:cats.append(adj)
 directory=out/'tracks';directory.mkdir(exist_ok=True);statepath=directory/(day+'_'+label+'.json');u=Track(day,label,json.loads(statepath.read_text()) if statepath.exists() else None)
 paths=sorted((root/day/'snapshots').rglob('*-vehicle-positions.json'),key=lambda p:p.name);pending=[p for p in paths if p.name>u.s['cursor'] and time.time()-p.stat().st_mtime>5]
 for p in pending[:budget]:u.file(p,cats,time.time());u.s['cursor']=p.name;time.sleep(throttle)
 end=datetime.fromisoformat(json.loads((root/day/'plan.json').read_text())['collection_end']).timestamp();atomic(statepath,u.s);publish(u.result('processing' if len(pending)>budget else 'ready',len(paths),end))
def main():
 OUT.mkdir(exist_ok=True);lock=(OUT/'reader.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);os.nice(15);resource.setrlimit(resource.RLIMIT_AS,(96*1048576,96*1048576))
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text())
 if cfg['siteOrigin']!=ORIGIN:raise ValueError('Unexpected destination')
 def exchange(path,body=None):
  req=Request(ORIGIN+path,data=None if body is None else json.dumps(body,separators=(',',':'),allow_nan=False).encode(),headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
  with urlopen(req,timeout=30) as r:return json.load(r)
 while datetime.now(TZ)<datetime(2027,1,1,12,tzinfo=TZ):
  try:
   jobs=exchange('/api/vehicle-usage-work').get('jobs',[]);tracks=exchange('/api/vehicle-track-work').get('jobs',[])
   if not jobs and not tracks:time.sleep(15);continue
   stats=dict(x.split() for x in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines());maximum=int(Path('/sys/fs/cgroup/memory.max').read_text())
   if maximum-int(stats['anon'])-int(stats['kernel'])<350*1048576 or shutil.disk_usage(ROOT).free<1024**3:time.sleep(15);continue
   if jobs:
    day=jobs[0]['day']
    try:scan(ROOT,OUT,day,lambda body:exchange('/api/vehicle-usage-work',body))
    except Exception as e:
     print('VEHICLE_USAGE_FAILED',day,type(e).__name__,flush=True);exchange('/api/vehicle-usage-work',{'schema':1,'day':day,'status':'error','generatedAt':time.time(),'vehicles':[],'error':'Archivio o programma congelato non disponibile. Riprovare.'});time.sleep(10)
   if tracks:
    day,label=tracks[0]['day'],tracks[0]['label']
    try:scan_track(ROOT,OUT,day,label,lambda body:exchange('/api/vehicle-track-work',body))
    except Exception as e:
     print('VEHICLE_TRACK_FAILED',day,label,type(e).__name__,flush=True);exchange('/api/vehicle-track-work',{'schema':1,'day':day,'label':label,'status':'error','generatedAt':time.time(),'points':[],'error':'Ricostruzione non disponibile. Riprovare.'});time.sleep(10)
  except Exception as e:print('VEHICLE_USAGE_WAIT',type(e).__name__,flush=True);time.sleep(20)
if __name__=='__main__':main()
