"""Read-only, resumable archive detector. Own state only; no collector changes."""
import csv,fcntl,gzip,hashlib,io,json,math,os,resource,shutil,sqlite3,time,zipfile
from datetime import datetime,timedelta
from pathlib import Path
from urllib.request import Request,urlopen
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
TZ=ZoneInfo('Europe/Rome');ROOT=Path('/var/data');OUT=ROOT/'ctm-deviations-v1';ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'
METHOD={'version':1,'outsideMeters':120,'onRouteMeters':60,'minimumPoints':3,'minimumSeconds':60,'minimumMovementMeters':100,'maximumGapSeconds':90,'maximumSpeedKmh':100,'freshnessSeconds':120,'variantPolicy':'all_active_shapes_same_line_direction','maximumEvents':500}
def xy(p):return (p[1]*86140,p[0]*111195)
def dist(a,b):return math.hypot(a[0]-b[0],a[1]-b[1])
def projection(p,a,b):
 dx,dy=b[0]-a[0],b[1]-a[1];f=max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy or 1)))
 return dist(p,(a[0]+f*dx,a[1]+f*dy))
def atomic(p,v):
 t=p.with_suffix('.tmp');t.write_text(json.dumps(v,separators=(',',':'),allow_nan=False));t.replace(p)
class Catalog:
 def __init__(self,root,day):
  self.day=day;self.epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp();base=root/day
  with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
   self.trips={t:{'line':str(r),'start':a,'end':b} for t,r,a,b in db.execute('SELECT t.trip,t.route,min(coalesce(s.arrival,s.departure)),max(coalesce(s.departure,s.arrival)) FROM trips t JOIN stops s ON t.trip=s.trip GROUP BY t.trip,t.route')}
  lastStops={}
  with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
   lastStops=dict(db.execute('SELECT s.trip,s.stop FROM stops s JOIN (SELECT trip,max(seq) seq FROM stops GROUP BY trip) m ON s.trip=m.trip AND s.seq=m.seq'))
  self.sha=hashlib.sha256((base/'static.zip').read_bytes()).hexdigest();self.shapes={};self.groups={};self.grids={}
  with zipfile.ZipFile(base/'static.zip') as z:
   def rows(name):return csv.DictReader(io.TextIOWrapper(z.open(name),encoding='utf-8-sig'))
   for r in rows('trips.txt'):
    if r['trip_id'] not in self.trips:continue
    t=self.trips[r['trip_id']];t.update(shape=r.get('shape_id',''),direction=r.get('direction_id',''),destination=r.get('trip_headsign',''))
    self.groups.setdefault((t['line'],t['direction']),set()).add(t['shape'])
   used={t['shape'] for t in self.trips.values()}
   if 'shapes.txt' in z.namelist():
    for r in rows('shapes.txt'):
     if r['shape_id'] in used:self.shapes.setdefault(r['shape_id'],[]).append((int(r['shape_pt_sequence']),float(r['shape_pt_lat']),float(r['shape_pt_lon'])))
   self.stops=[{'id':r['stop_id'],'name':r['stop_name'],'lat':float(r['stop_lat']),'lon':float(r['stop_lon'])} for r in rows('stops.txt')]
  names={s['id']:s['name'] for s in self.stops}
  for tid,t in self.trips.items():
   if not t.get('destination','').strip() or t['destination'].strip() in {'_','-'}:t['destination']=names.get(lastStops.get(tid),'Destinazione non disponibile')
  self.shapes={k:[[p[1],p[2]] for p in sorted(v)] for k,v in self.shapes.items() if len(v)>1}
  self.validGroups={}
  for group,ids in self.groups.items():
   self.validGroups[group]=all(self.shapes.get(sid) and all(dist(xy(a),xy(b))<=2000 for a,b in zip(self.shapes[sid],self.shapes[sid][1:])) for sid in ids)
   grid={}
   for sid in ids:
    a=self.shapes.get(sid,[])
    for i in range(1,len(a)):
     x,y=xy(a[i-1]),xy(a[i]);segment=(x,y)
     if dist(x,y)>2000:continue # corrupt/sparse segments do not establish a corridor
     for gx in range(math.floor((min(x[0],y[0])-120)/240),math.floor((max(x[0],y[0])+120)/240)+1):
      for gy in range(math.floor((min(x[1],y[1])-120)/240),math.floor((max(x[1],y[1])+120)/240)+1):grid.setdefault((gx,gy),[]).append(segment)
   self.grids[group]=grid
 def usable(self,t):return self.validGroups.get((t['line'],t['direction']),False)
 def offset(self,t,point):
  p=xy(point);segments=self.grids.get((t['line'],t['direction']),{}).get((math.floor(p[0]/240),math.floor(p[1]/240)),[])
  return min((projection(p,*s) for s in segments),default=121)
 def nearest(self,p):
  stop=min(self.stops,key=lambda s:dist(xy(p),xy((s['lat'],s['lon']))));d=dist(xy(p),xy((stop['lat'],stop['lon'])))
  return {'name':stop['name'],'id':stop['id'],'distance':round(d)}
class Detector:
 def __init__(self,catalog,state=None):
  self.c=catalog;self.s=state or {'schema':1,'day':catalog.day,'staticSha256':catalog.sha,'cursor':'','tracks':{},'events':[],'quality':{'filesRead':0,'freshFiles':0,'invalidFiles':0,'staleFiles':0,'emptyFiles':0,'usablePoints':0,'duplicatePoints':0,'ambiguousServiceDates':0,'missingShapes':0,'brokenSegments':0,'collectionGaps':0,'maximumRequestGapSeconds':0,'firstAcquisition':None,'lastAcquisition':None,'firstGPS':None,'lastGPS':None,'eventsTruncated':False}}
  if self.s['staticSha256']!=catalog.sha:raise ValueError('Frozen static changed; previous result preserved')
  for e in list(self.s['tracks'].values())+self.s['events']:
   if e['trip'] in catalog.trips:e['destination']=catalog.trips[e['trip']]['destination']
 def event(self,track,returned=None):
  off=track.get('off',[])
  if len(off)<3 or off[-1]['at']-off[0]['at']<60 or max(dist(xy((p['lat'],p['lon'])),xy((off[0]['lat'],off[0]['lon']))) for p in off)<100:return
  key=track['trip']+'|'+track['label']+'|'+str(off[0]['at']);existing=next((e for e in self.s['events'] if e['id']==key),None)
  before=track.get('anchor');points=([before] if before else [])+off+([returned] if returned else [])
  e={'id':key,'line':track['line'],'trip':track['trip'],'label':track['label'],'direction':track['direction'],'destination':track['destination'],'shapeId':track['shape'],'start':off[0]['at'],'end':off[-1]['at'],'outsidePoints':track.get('outsideCount',len(off)),'maximumOffsetAtLeast':round(min(999,track.get('maxOffset',120))),'before':before,'after':returned,'classification':'observed_departure_return' if before and returned else 'persistent_offroute','points':points,'areaStart':self.c.nearest((off[0]['lat'],off[0]['lon'])),'areaEnd':self.c.nearest((off[-1]['lat'],off[-1]['lon']))}
  if existing:existing.update(e)
  elif len(self.s['events'])<500:self.s['events'].append(e)
  else:self.s['quality']['eventsTruncated']=True
 def point(self,tid,label,ts,lat,lon):
  c=self.c;t=c.trips[tid];q=self.s['quality'];key=tid+'|'+label
  if not c.usable(t):q['missingShapes']+=1;return
  track=self.s['tracks'].setdefault(key,{'trip':tid,'label':label,'line':t['line'],'direction':t['direction'],'destination':t['destination'],'shape':t['shape'],'last':None,'anchor':None,'off':[]})
  p={'at':ts,'lat':lat,'lon':lon};prev=track['last']
  if prev and ts<=prev['at']:q['duplicatePoints']+=1;return
  q['usablePoints']+=1;q['firstGPS']=min(q['firstGPS'] or ts,ts);q['lastGPS']=max(q['lastGPS'] or ts,ts)
  if prev and (ts-prev['at']>90 or dist(xy((lat,lon)),xy((prev['lat'],prev['lon'])))/(ts-prev['at'])>100/3.6):
   self.event(track);track.update(anchor=None,off=[],outsideCount=0,maxOffset=0);q['brokenSegments']+=1
  offset=c.offset(t,(lat,lon));p['outside']=offset>120
  if offset>120:
   track['off'].append(p);track['outsideCount']=track.get('outsideCount',0)+1;track['maxOffset']=max(track.get('maxOffset',0),offset)
   # Keep start, recent path and uniformly thinned interior; counts remain exact.
   if len(track['off'])>120:track['off']=track['off'][:1]+track['off'][2:-30:2]+track['off'][-30:]
   self.event(track)
  elif offset<=60:
   self.event(track,p);track.update(anchor=p,off=[],outsideCount=0,maxOffset=0)
  else:
   # Transition band cannot bridge a long unobserved exit/return.
   if track['off']:self.event(track);track.update(anchor=None,off=[],outsideCount=0,maxOffset=0)
   elif track.get('anchor') and ts-track['anchor']['at']>90:track['anchor']=None
  track['last']=p
 def file(self,path,now):
  q=self.s['quality'];q['filesRead']+=1
  try:
   m=json.loads(path.read_text());req=datetime.fromisoformat(m['requested_at']).timestamp()
   if not m.get('valid_gtfs_rt') or req>now+60:q['invalidFiles']+=1;return
   previous=q['lastAcquisition']
   if previous and req-previous>90:q['collectionGaps']+=1;q['maximumRequestGapSeconds']=max(q['maximumRequestGapSeconds'],req-previous)
   q['firstAcquisition']=min(q['firstAcquisition'] or req,req);q['lastAcquisition']=max(previous or req,req)
   feed=pb.FeedMessage();feed.ParseFromString(gzip.decompress(path.with_suffix('.pb.gz').read_bytes()))
   if not -60<=req-feed.header.timestamp<=120:q['staleFiles']+=1;return
   q['freshFiles']+=1
   if not feed.entity:q['emptyFiles']+=1
   for e in feed.entity:
    if e.is_deleted or not e.HasField('vehicle'):continue
    v=e.vehicle;tid=v.trip.trip_id;t=self.c.trips.get(tid);sd=v.trip.start_date
    if v.trip.schedule_relationship!=pb.TripDescriptor.SCHEDULED:continue
    if not t or not v.HasField('timestamp') or not v.HasField('position') or not v.vehicle.label.strip():continue
    ts=v.timestamp
    # Explicit service_date required: trip ids repeat across daily statics.
    if sd!=self.c.day.replace('-',''):
     if not sd:q['ambiguousServiceDates']+=1
     continue
    lat,lon=v.position.latitude,v.position.longitude
    if not -60<=req-ts<=120 or ts>now+60 or not self.c.epoch+t['start']<=ts<=self.c.epoch+t['end']+300 or not all(map(math.isfinite,(lat,lon))) or not (38<=lat<=41 and 7<=lon<=11):continue
    self.point(tid,v.vehicle.label.strip(),ts,lat,lon)
  except Exception:q['invalidFiles']+=1
 def result(self,status,done,total,now,collection_end):
  for t in self.s['tracks'].values():self.event(t)
  events=self.s['events'];shapeids={e['shapeId'] for e in events};groups={(e['line'],e['direction']) for e in events}
  for group in groups:shapeids.update(self.c.groups.get(group,set()))
  return {'schema':1,'day':self.c.day,'generatedAt':now,'status':status,'complete':status=='ready' and now>=collection_end+180,'staticSha256':self.c.sha,'method':METHOD,'progress':{'done':done,'total':total},'quality':self.s['quality'],'events':events,'ordinaryShapes':{k:self.c.shapes[k] for k in shapeids if k in self.c.shapes},'lineCoverage':sorted({t['line'] for t in self.c.trips.values()}),'collectionEnd':collection_end}
def scan(root,out,day,publish,budget=250,throttle=.04):
 out.mkdir(exist_ok=True);c=Catalog(root,day);statepath=out/(day+'.json');state=json.loads(statepath.read_text()) if statepath.exists() else None;d=Detector(c,state)
 paths=sorted((root/day/'snapshots').rglob('*-vehicle-positions.json'),key=lambda p:p.name);pending=[p for p in paths if p.name>d.s['cursor'] and time.time()-p.stat().st_mtime>5]
 for p in pending[:budget]:d.file(p,time.time());d.s['cursor']=p.name;time.sleep(throttle)
 # Expire inactive per-trip buffers; all qualified evidence stays in events.
 now=time.time();latest=d.s['quality']['lastGPS'] or 0;d.s['tracks']={k:t for k,t in d.s['tracks'].items() if t['last'] and latest-t['last']['at']<7200}
 plan=json.loads((root/day/'plan.json').read_text());end=datetime.fromisoformat(plan['collection_end']).timestamp();remaining=len(pending)>budget
 result=d.result('processing' if remaining else 'ready',d.s['quality']['filesRead'],len(paths),now,end);atomic(statepath,d.s);publish(result);return remaining
def main():
 OUT.mkdir(exist_ok=True);lock=(OUT/'reader.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);os.nice(15);resource.setrlimit(resource.RLIMIT_AS,(192*1048576,192*1048576))
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text())
 if cfg['siteOrigin']!=ORIGIN:raise ValueError('Unexpected destination')
 def exchange(body=None):
  req=Request(ORIGIN+'/api/deviation-work',data=None if body is None else json.dumps(body,separators=(',',':'),allow_nan=False).encode(),headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
  with urlopen(req,timeout=30) as response:return json.load(response)
 while datetime.now(TZ)<datetime(2027,1,1,12,tzinfo=TZ):
  try:
   jobs=exchange().get('jobs',[])
   if not jobs:time.sleep(15);continue
   stats=dict(x.split() for x in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines());maximum=int(Path('/sys/fs/cgroup/memory.max').read_text())
   if maximum-int(stats['anon'])-int(stats['kernel'])<400*1048576 or shutil.disk_usage(ROOT).free<1024**3:time.sleep(15);continue
   job=jobs[0];day=job['day']
   try:scan(ROOT,OUT,day,exchange)
   except Exception as e:
    print('DEVIATION_SCAN_FAILED',day,type(e).__name__,flush=True);exchange({'schema':1,'day':day,'status':'error','generatedAt':time.time(),'events':[],'ordinaryShapes':{},'quality':{},'error':'Archivio o statico non utilizzabile; analisi sospesa.'});time.sleep(10)
  except Exception as e:print('DEVIATION_READER_WAIT',type(e).__name__,flush=True);time.sleep(20)
if __name__=='__main__':main()
