"""Read-only GTFS archive reconciliation. Never writes to the collector archive."""
import csv,gzip,io,json,math,sqlite3,time,zipfile
from collections import Counter
from datetime import datetime,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
TZ=ZoneInfo('Europe/Rome')
def distance(lat,lon,target):
 a,b=map(math.radians,(lat,target[0])); h=math.sin((b-a)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(target[1]-lon)/2)**2
 return 12742000*math.atan2(math.sqrt(h),math.sqrt(max(0,1-h)))
def load_trips(base):
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  trips={t:{'route':r,'stops':[]} for t,r in db.execute('SELECT trip,route FROM trips')}
  for t,seq,stop,a,d in db.execute('SELECT trip,seq,stop,arrival,departure FROM stops ORDER BY trip,seq'):trips[t]['stops'].append((seq,stop,a,d))
 for t in trips.values():
  times=[x for s in t['stops'] for x in s[2:] if x is not None];t.update(start=min(times),end=max(times))
 return trips
def load_bounds(base):
 # Adjacent dates are used only to resolve identity/time, never stop geometry.
 with sqlite3.connect('file:'+str(base/'schedule.sqlite')+'?mode=ro',uri=True) as db:
  return {t:{'start':a,'end':b} for t,a,b in db.execute('SELECT trip,min(coalesce(arrival,departure)),max(coalesce(departure,arrival)) FROM stops GROUP BY trip')}
class Reader:
 def __init__(self,base):
  self.base=Path(base);self.plan=json.loads((self.base/'plan.json').read_text());self.day=self.plan['service_date'];self.date=datetime.fromisoformat(self.day).replace(tzinfo=TZ);self.midnight=self.date.timestamp();self.trips=load_trips(self.base)
  with zipfile.ZipFile(self.base/'static.zip') as z:self.coords={r['stop_id']:(float(r['stop_lat']),float(r['stop_lon'])) for r in csv.DictReader(io.TextIOWrapper(z.open('stops.txt'),encoding='utf-8-sig'))}
  self.replay_complete=False;self.states={};self.processed=set();self.cancellations={};self.discard=Counter();self.feeds={k:{'lastRequest':None,'lastHeader':None,'lastValidAcquisition':None,'lastNonempty':None,'emptySnapshots':0,'invalidSnapshots':0} for k in ('vehicle-positions','trip-updates')};self.previous={};self.first_requests={};self.gaps=[];self.matched=0;self.candidates=0;self.inferred=0;self.duplicates=0;self.observations={};self.last_usable=None;self.adjacent={};self.adjacent_checked={}
 def match(self,desc,stamp):
  # Re-read adjacent immutable schedules when they become available; never cache absence.
  choices=[]
  for offset in (-1,0,1):
   date=self.date+timedelta(days=offset);day=date.strftime('%Y-%m-%d');base=self.base.parent/day
   if offset==0:trips=self.trips
   elif (base/'schedule.sqlite').exists():
    if day not in self.adjacent:self.adjacent[day]=load_bounds(base)
    trips=self.adjacent[day]
   else:continue
   t=trips.get(desc.trip_id)
   if not t:continue
   if not date.timestamp()+t['start']-1800<=stamp<=date.timestamp()+t['end']+3600:continue
   sd=desc.start_date;own=day.replace('-','');civil=datetime.fromtimestamp(stamp,TZ).strftime('%Y%m%d')
   shifted=False
   if sd and sd!=own:
    try:h,m,s=map(int,desc.start_time.split(':'));start=h*3600+m*60+s
    except (ValueError,AttributeError):continue
    shifted=t['start']>=86400 and sd==civil and start==t['start']%86400
    if not shifted:continue
   choices.append((day,not sd or shifted))
  if len(choices)!=1:return None,'ambiguous_day' if choices else 'undetermined_day'
  return choices[0][0], 'inferred' if choices[0][1] else 'explicit'
 def observe(self,v,ts):
  t=self.trips[v.trip.trip_id];tid=v.trip.trip_id
  st=self.states.setdefault(tid,{'route':t['route'],'firstSeen':ts,'lastSeen':ts,'gpsSeen':False,'awaySeen':False,'approachAt':None,'confirmedAt':None,'maxSeq':None,'progressAt':None,'vehicleLabels':[]})
  st['firstSeen']=min(st['firstSeen'],ts);st['lastSeen']=max(st['lastSeen'],ts)
  if v.vehicle.label and v.vehicle.label not in st['vehicleLabels']:st['vehicleLabels'].append(v.vehicle.label)
  lat,lon=v.position.latitude,v.position.longitude;last=t['stops'][-1];target=self.coords.get(last[1]);seq=v.current_stop_sequence if v.HasField('current_stop_sequence') else None
  if not target:return
  d=distance(lat,lon,target);st['gpsSeen']=True
  if d<=250 and st['awaySeen'] and ts>=self.midnight+t['end']-1800:st['approachAt']=st['approachAt'] or ts
  allowed={x[0] for x in t['stops']}
  if seq is not None and seq not in allowed:self.discard['invalid_stop_sequence']+=1;return
  coherent=seq==last[0] and (not v.stop_id or v.stop_id==last[1])
  progress=st['maxSeq'] is not None and st['maxSeq']<last[0] and st['progressAt']<ts and st['maxSeq']>=t['stops'][max(0,len(t['stops'])-4)][0]
  temporal=self.midnight+max(t['start'],t['end']-900)<=ts<=self.midnight+t['end']+3600
  if coherent and v.HasField('current_status') and v.current_status==pb.VehiclePosition.STOPPED_AT and d<=120 and progress and temporal:
   st['confirmedAt']=st['confirmedAt'] or ts
  if seq is not None and seq<last[0] and (st['maxSeq'] is None or seq>=st['maxSeq']):st['maxSeq']=seq;st['progressAt']=ts
  if d>500:st['awaySeen']=True
 def scan(self,max_seconds=None):
  begun=time.monotonic();self.replay_complete=True
  for p in sorted((self.base/'snapshots').rglob('*.json')):
   if max_seconds is not None and time.monotonic()-begun>=max_seconds:self.replay_complete=False;break
   if str(p) in self.processed:continue
   kind=next((k for k in self.feeds if p.name.endswith('-'+k+'.json')),None)
   if not kind:continue
   try:
    m=json.loads(p.read_text());req=datetime.fromisoformat(m['requested_at']).timestamp();self.first_requests.setdefault(kind,req);fstate=self.feeds[kind];prev=self.previous.get(kind);interval=m.get('target_interval_seconds',60)
    if prev and req-prev[0]>max(interval,prev[1])+15:self.gaps.append({'feed':kind,'from':prev[0],'to':req,'seconds':round(req-prev[0],2)})
    self.previous[kind]=(req,interval);fstate['lastRequest']=max(fstate['lastRequest'] or req,req)
    if not m.get('valid_gtfs_rt'):fstate['invalidSnapshots']+=1;self.processed.add(str(p));continue
    f=pb.FeedMessage();f.ParseFromString(gzip.decompress(p.with_suffix('.pb.gz').read_bytes()));stamp=f.header.timestamp;fstate['lastHeader']=max(fstate['lastHeader'] or stamp,stamp)
    if not -60<=req-stamp<=120:self.discard['stale_header']+=1;self.processed.add(str(p));continue
    fstate['lastValidAcquisition']=req
    if not f.entity:fstate['emptySnapshots']+=1
    else:fstate['lastNonempty']=stamp
    for e in f.entity:
     if e.is_deleted:continue
     isvp=kind=='vehicle-positions'
     if not e.HasField('vehicle' if isvp else 'trip_update'):continue
     v=e.vehicle if isvp else e.trip_update;ts=v.timestamp if v.HasField('timestamp') else stamp;self.candidates+=1
     if not -60<=req-ts<=120:self.discard['stale_entity']+=1;continue
     if not isvp and v.trip.schedule_relationship==pb.TripDescriptor.CANCELED and v.trip.start_date==self.day.replace('-','') and v.trip.trip_id in self.trips:
      tid=v.trip.trip_id;self.cancellations[tid]={'serviceDate':self.day,'trip':tid,'route':self.trips[tid]['route'],'timestamp':ts};self.matched+=1;continue
     day,reason=self.match(v.trip,ts)
     if day!=self.day:self.discard['other_service_day' if day else reason]+=1;continue
     if reason=='inferred':self.inferred+=1
     tid=v.trip.trip_id
     if isvp:
      if not v.HasField('position'):self.discard['missing_position']+=1;continue
      lat,lon=v.position.latitude,v.position.longitude
      if not all(map(math.isfinite,(lat,lon))) or not(-90<=lat<=90 and -180<=lon<=180):self.discard['invalid_position']+=1;continue
      key=(tid,ts,v.vehicle.id,lat,lon,v.current_stop_sequence,v.current_status)
      if self.observations.get((tid,v.vehicle.id))==key:self.duplicates+=1;continue
      self.observations[(tid,v.vehicle.id)]=key;self.matched+=1;self.last_usable=max(self.last_usable or ts,ts);self.observe(v,ts)
     else:
      self.matched+=1;t=self.trips[tid];st=self.states.setdefault(tid,{'route':t['route'],'firstSeen':ts,'lastSeen':ts,'gpsSeen':False,'awaySeen':False,'approachAt':None,'confirmedAt':None,'maxSeq':None,'progressAt':None,'vehicleLabels':[]});st['lastSeen']=max(st['lastSeen'],ts)
      if v.trip.schedule_relationship==pb.TripDescriptor.CANCELED:self.cancellations[tid]={'serviceDate':self.day,'trip':tid,'route':t['route'],'timestamp':ts}
    self.processed.add(str(p))
   except Exception as e:self.discard['unreadable_'+type(e).__name__]+=1
 def payload(self):
  now=time.time();vp=self.feeds['vehicle-positions'];routes={r:{'completed':0,'seenTrips':0,'gpsApproaches':0,'observedButCompletionUnconfirmed':0} for r in {t['route'] for t in self.trips.values()}};completions={};approaches={};trips={}
  for tid,s in self.states.items():
   r=routes[s['route']];r['seenTrips']+=1;status='observed'
   if s['confirmedAt'] is not None:r['completed']+=1;completions[tid]={'route':s['route'],'at':s['confirmedAt'],'basis':'rt_final_confirmed_v2'};status='confirmed'
   elif s['approachAt'] is not None:r['gpsApproaches']+=1;approaches[tid]={'route':s['route'],'at':s['approachAt'],'basis':'gps_approach_only'};status='gps_approach'
   if status!='confirmed':r['observedButCompletionUnconfirmed']+=1
   trips[tid]={'status':status,'firstSeen':s['firstSeen'],'lastSeen':s['lastSeen'],'gpsSeen':s['gpsSeen'],'confirmedAt':s['confirmedAt'],'approachAt':s['approachAt'],'vehicleLabels':s['vehicleLabels'],'explicitCancellation':tid in self.cancellations}
  finish=datetime.fromisoformat(self.plan['collection_end']).timestamp();boundary_gaps=[]
  begin=datetime.fromisoformat(self.plan.get('collection_start',self.date.isoformat())).timestamp()
  for kind,feed in self.feeds.items():
   first=self.first_requests.get(kind)
   if first and first-begin>90:boundary_gaps.append({'feed':kind,'from':begin,'to':first,'seconds':round(first-begin,2),'boundary':'initial'})
   last=feed.get('lastRequest')
   if self.replay_complete and now>finish+90 and last and finish-last>90:boundary_gaps.append({'feed':kind,'from':last,'to':finish,'seconds':round(finish-last,2),'boundary':'final'})
  all_gaps=self.gaps+boundary_gaps
  lastreq=vp['lastRequest'];lastvalid=vp['lastValidAcquisition'];headers=[x['lastHeader'] for x in self.feeds.values() if x['lastHeader']]
  return {'schemaVersion':2,'serviceDate':self.day,'generatedAt':now,'asOf':max(headers) if headers else None,'lastValidAcquisition':lastvalid,'lastUsablePositionAt':self.last_usable,'feeds':self.feeds,'finished':now>=finish+60 and (lastreq or 0)>=finish-90,'archiveLastRequest':lastreq,'processedVehicleSnapshots':sum('vehicle-positions' in x for x in self.processed),'actualCompleted':len(completions),'routes':routes,'completions':completions,'approaches':approaches,'trips':trips,'cancellations':list(self.cancellations.values()),'quality':{'replayInProgress':not self.replay_complete,'discarded':dict(self.discard),'matchedObservations':self.matched,'candidateObservations':self.candidates,'inferredServiceDate':self.inferred,'duplicateObservations':self.duplicates,'longCollectionGaps':len(all_gaps),'gaps':all_gaps[-100:],'maximumRequestGapSeconds':max((g['seconds'] for g in all_gaps),default=0)},'method':'v2: arrivo finale con STOPPED_AT, sequenza e fermata finali coerenti, GPS entro 120 m, progresso precedente sulle ultime fermate e finestra temporale. Avvicinamenti GPS separati.','limitations':'Arrivo confermato dalle evidenze AVM, non certificazione aziendale. GPS vicino non prova conclusione. Assenze e lacune non sono soppressioni. Previsioni non sono passaggi osservati.'}
