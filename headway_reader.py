"""Rolling GPS headways, read-only archive access, independent from all collectors."""
import csv,gzip,io,json,math,sqlite3,time,zipfile,fcntl
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.request import Request,urlopen
from google.transit import gtfs_realtime_pb2 as pb
ROOT=Path('/var/data');TZ=ZoneInfo('Europe/Rome');SCALE=111195;COS=math.cos(math.radians(39.25))
def xy(lat,lon):return lon*SCALE*COS,lat*SCALE
def summarize(events,start,end,gaps):
 times=sorted(t for t in events if start<=t<=end);intervals=[];excluded=0
 for a,b in zip(times,times[1:]):
  if any(a<y and b>x for x,y in gaps):excluded+=1
  else:intervals.append(b-a)
 return {'passages':len(times),'intervals':len(intervals),'excludedIntervals':excluded,'meanSeconds':round(sum(intervals)/len(intervals),1) if intervals else None,'first':times[0] if times else None,'last':times[-1] if times else None}
class Headways:
 def __init__(self,root=ROOT):self.root=Path(root);self.days={};self.processed={};self.events={};self.coverage={};self.previous={};self.gaps=[];self.discard={};self.latest_request=None;self.latest_position=None
 def load(self,day,now=None):
  if day in self.days and (now is None or now-self.days[day].get('loadedAt',0)<900):return self.days[day]
  base=self.root/day
  if now is not None and (base/'plan.json').exists():
   plan=json.loads((base/'plan.json').read_text())
   first=plan.get('first_scheduled');last=plan.get('last_scheduled')
   if first and last and (datetime.fromisoformat(last).timestamp()+3600<now-5700 or datetime.fromisoformat(first).timestamp()>now+1800):return None
  if not (base/'static.zip').exists() or not(base/'schedule.sqlite').exists():return None
  db=sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True);trips={t:{'route':r,'stops':[]} for t,r in db.execute('SELECT trip,route FROM trips')}
  if now is not None:
   epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
   eligible={t for t,a,b in db.execute('SELECT trip,min(coalesce(arrival,departure)),max(coalesce(departure,arrival)) FROM stops GROUP BY trip') if epoch+b>=now-6600 and epoch+a<=now+2700};trips={k:v for k,v in trips.items() if k in eligible}
  for t,seq,stop,a,d in db.execute('SELECT trip,seq,stop,arrival,departure FROM stops ORDER BY trip,seq'):
   if t in trips:trips[t]['stops'].append({'seq':seq,'id':stop,'time':a if a is not None else d})
  db.close()
  if now is not None:
   epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
   trips={k:t for k,t in trips.items() if t['stops'] and epoch+t['stops'][-1]['time']>=now-6600 and epoch+t['stops'][0]['time']<=now+2700}
  with zipfile.ZipFile(base/'static.zip') as z:
   stops={r['stop_id']:{'name':r['stop_name'],'lat':float(r['stop_lat']),'lon':float(r['stop_lon'])} for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'),encoding='utf-8-sig'))}
   for r in csv.DictReader(io.TextIOWrapper(z.open('trips.txt'),encoding='utf-8-sig')):
    if r['trip_id'] in trips:trips[r['trip_id']].update(direction=r.get('direction_id',''),destination=r.get('trip_headsign',''))
  epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
  for t in trips.values():
   for s in t['stops']:
    c=stops.get(s['id']);s.update(xy=xy(c['lat'],c['lon']) if c else None,planned=epoch+s['time'])
   t['start']=t['stops'][0]['planned'];t['end']=t['stops'][-1]['planned'];t['destination']=t.get('destination') or stops.get(t['stops'][-1]['id'],{}).get('name','');t['group']=(t.get('direction','')+'|'+t['stops'][-1]['id'])
  self.days[day]={'trips':trips,'stops':stops,'epoch':epoch,'base':base,'loadedAt':now or time.time(),'lastEnd':max((t['end'] for t in trips.values()),default=epoch)};return self.days[day]
 def match(self,v,stamp):
  candidates=[]
  for day,daydata in self.days.items():
   t=daydata['trips'].get(v.trip.trip_id)
   if not t or not t['start']-1800<=stamp<=t['end']+3600:continue
   own=day.replace('-','');sd=v.trip.start_date
   if sd and sd!=own:
    try:h,m,s=map(int,v.trip.start_time.split(':'));clock=h*3600+m*60+s
    except ValueError:continue
    if not(t['start']-daydata['epoch']>=86400 and sd==datetime.fromtimestamp(stamp,TZ).strftime('%Y%m%d') and clock==int(t['start']-daydata['epoch'])%86400):continue
   candidates.append((day,t))
  return candidates[0] if len(candidates)==1 else None
 def record(self,v,stamp):
  match=self.match(v,stamp)
  if not match:self.discard['unmatched_or_ambiguous_trip']=self.discard.get('unmatched_or_ambiguous_trip',0)+1;return
  day,t=match;p=xy(v.position.latitude,v.position.longitude);prevkey=(day,v.trip.trip_id,v.vehicle.id);prev=self.previous.get(prevkey);candidates=[]
  for stop in t['stops']:
   if stop['xy'] is None:continue
   sx,sy=stop['xy'];d=math.hypot(p[0]-sx,p[1]-sy);at=stamp;basis='gps_near_stop'
   # An observed short GPS segment crossing the stop catches passages between 30 s samples.
   if prev and 0<stamp-prev[0]<=75:
    dt=stamp-prev[0];dx=p[0]-prev[1][0];dy=p[1]-prev[1][1];length=math.hypot(dx,dy)
    if 1<length<=min(700,35*dt):
     f=((sx-prev[1][0])*dx+(sy-prev[1][1])*dy)/(length*length)
     if 0<=f<=1:
      segment_d=math.hypot(prev[1][0]+f*dx-sx,prev[1][1]+f*dy-sy)
      if segment_d<=40 and segment_d<d:d=segment_d;at=prev[0]+f*dt;basis='gps_segment_crossing'
   if d<=80 and abs(at-stop['planned'])<=2700:candidates.append((stop,d,at,basis))
  # Repeated occurrences of one physical stop (loops) need a unique temporal match.
  bystop={}
  for c in candidates:bystop.setdefault(c[0]['id'],[]).append(c)
  for stopid,cs in bystop.items():
   cs.sort(key=lambda c:abs(c[2]-c[0]['planned']))
   if len(cs)>1 and abs(abs(cs[1][2]-cs[1][0]['planned'])-abs(cs[0][2]-cs[0][0]['planned']))<300:continue
   stop,d,at,basis=cs[0];key=(day,v.trip.trip_id,stop['seq']);old=self.events.get(key)
   # Keep the closest observed point, not every sample of a vehicle standing at a stop.
   if old is None or d<old['distance']:
    self.events[key]={'route':t['route'],'stop':stopid,'group':t['group'],'direction':t.get('direction',''),'destination':t['destination'],'at':at,'distance':d,'basis':basis}
  if not prev or stamp>prev[0]:self.previous[prevkey]=(stamp,p)
  self.latest_position=max(self.latest_position or stamp,stamp)
 def scan(self,now=None):
  now=now or time.time();today=datetime.fromtimestamp(now,TZ).date()
  for d in list(self.days):
   if self.days[d]['lastEnd']+3600<now-5700:del self.days[d]
  for offset in (-1,0,1):self.load((today+timedelta(days=offset)).isoformat(),now)
  for d in list(self.days):
   if d<(today-timedelta(days=1)).isoformat():del self.days[d]
  paths=[]
  for d in self.days.values():
   for p in (d['base']/'snapshots').rglob('*-vehicle-positions.json'):
    # Last 90 min only. Reads do not alter any archive file.
    if str(p) not in self.processed and p.stat().st_mtime>=now-5700:paths.append(p)
  for p in sorted(paths,key=lambda p:p.name):
   try:
    m=json.loads(p.read_text());req=datetime.fromisoformat(m['requested_at']).timestamp()
    if req<now-5700:self.processed[str(p)]=req;continue
    self.latest_request=max(self.latest_request or req,req);usable=False
    if m.get('valid_gtfs_rt'):
     f=pb.FeedMessage();f.ParseFromString(gzip.decompress(p.with_suffix('.pb.gz').read_bytes()));stamp=f.header.timestamp
     if -60<=req-stamp<=120:
      for e in f.entity:
       if e.is_deleted or not e.HasField('vehicle'):continue
       v=e.vehicle;ts=v.timestamp if v.HasField('timestamp') else stamp
       if not v.HasField('position') or not -60<=req-ts<=120:continue
       lat,lon=v.position.latitude,v.position.longitude
       if not math.isfinite(lat) or not math.isfinite(lon) or not(-90<=lat<=90 and -180<=lon<=180):continue
       usable=True;self.record(v,ts)
    self.coverage[req]=usable;self.processed[str(p)]=req
   except Exception:self.discard['unreadable_snapshot']=self.discard.get('unreadable_snapshot',0)+1
  self.processed={k:t for k,t in self.processed.items() if t>=now-6000};self.events={k:e for k,e in self.events.items() if e['at']>=now-5700};self.coverage={t:ok for t,ok in self.coverage.items() if t>=now-5700};self.previous={k:p for k,p in self.previous.items() if p[0]>=now-5700}
 def payload(self,now=None):
  now=now or time.time();end=self.latest_request or now;start=end-3600;catalog={};events={};coverage=sorted((t,ok) for t,ok in self.coverage.items() if start-90<=t<=end);gaps=[]
  for i,(t,ok) in enumerate(coverage):
   if not ok:gaps.append((max(start,t-15),min(end,t+45)))
   if i and t-coverage[i-1][0]>75:gaps.append((max(start,coverage[i-1][0]+30),min(end,t)))
  if not coverage:gaps=[(start,end)]
  elif coverage[0][0]>start+75:gaps.append((start,coverage[0][0]))
  merged=[]
  for a,b in sorted(gaps):
   if b<=a:continue
   if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
   else:merged.append((a,b))
  for d in self.days.values():
   for t in d['trips'].values():
    line=catalog.setdefault(t['route'],{})
    for s in t['stops']:
     c=d['stops'].get(s['id'])
     if c:line[s['id']]={'id':s['id'],'name':c['name']}
  for e in self.events.values():
   if start<=e['at']<=end:
    key=e['route']+'|'+e['stop'];g=events.setdefault(key,{}).setdefault(e['group'],{'direction':e['direction'],'destination':e['destination'],'times':[]});g['times'].append(e['at'])
  results={key:[dict(direction=g['direction'],destination=g['destination'],**summarize(g['times'],start,end,merged)) for g in groups.values()] for key,groups in events.items()}
  return {'schemaVersion':1,'generatedAt':now,'asOf':end,'windowStart':start,'windowEnd':end,'lastPositionAt':self.latest_position,'coverageSeconds':max(0,round(3600-sum(b-a for a,b in merged))),'coverageGaps':merged,'catalog':{r:sorted(stops.values(),key=lambda s:(s['name'],s['id'])) for r,stops in catalog.items()},'results':results,'quality':dict(self.discard),'method':'Intervalli tra passaggi stimati da GPS archiviati: vicinanza entro 80 m o segmento GPS entro 40 m, campioni consecutivi entro 75 s. Una sola osservazione per corsa e sequenza fermata; direzioni e destinazioni separate. Nessuna previsione TripUpdates. Intervalli attraverso lacune GPS esclusi. Non è conferma di sosta o apertura porte.'}
def main():
 lock=(ROOT/'ctm-headway-reader.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text());origin=cfg['siteOrigin']
 if origin!='https://ctm-servizio-live.energeticflounder1.chatgpt.site':raise RuntimeError('Unexpected destination')
 reader=Headways()
 while True:
  try:
   reader.scan();value=reader.payload();req=Request(origin+'/api/headways',data=json.dumps(value,separators=(',',':')).encode(),method='POST',headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
   with urlopen(req,timeout=40) as response:response.read()
   print('HEADWAYS_PUBLISHED',value['asOf'],len(reader.events),len(value['results']),flush=True)
  except Exception as e:print('HEADWAYS_ERROR',type(e).__name__,flush=True)
  time.sleep(30)
if __name__=='__main__':main()
