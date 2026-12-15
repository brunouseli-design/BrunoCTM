"""Read-only archive analysis; dedicated process, no collector control."""
import os,json,time,fcntl,subprocess,sys,resource,hashlib
from pathlib import Path
from datetime import datetime,timedelta,date
from zoneinfo import ZoneInfo
from urllib.request import Request,urlopen
ROOT=Path('/var/data');OUT=ROOT/'ctm-fleet-daily';TZ=ZoneInfo('Europe/Rome')
START=date(2026,11,7);END=date(2026,12,31);ORIGIN='https://ctm-servizio-live.energeticflounder1.chatgpt.site'
def atomic(path,value):
 t=path.with_suffix('.tmp');t.write_text(json.dumps(value,separators=(',',':')));t.replace(path)
def target(now):return min(END,now.date()-timedelta(days=1))
def eligible(day,now,plan):return day<=target(now) and now.hour>=6 and datetime.fromisoformat(plan['collection_end']).timestamp()<=now.timestamp()
def compact_day(day,raw):
 assert raw['status']=='complete' and raw['periodStart']==day and raw['periodEnd']==day
 return {'day':day,'quality':raw['qualityByDay'][0],'vehicles':[{'label':v['label'],'type':v['type'],'data':{k:x for k,x in v['days'][day].items() if k!='routes'}|{'routes':{r:{k:x for k,x in z.items() if k!='trips'} for r,z in v['days'][day]['routes'].items()}}} for v in raw['vehicles']]}
def seed():
 cache=OUT/'days';cache.mkdir(exist_ok=True)
 old=json.loads((ROOT/'ctm-fleet-stays/result.json').read_text())
 assert old['status']=='complete'
 for q in old['qualityByDay']:
  day=q['serviceDate'];p=cache/(day+'.json')
  if p.exists():continue
  raw=dict(old,periodStart=day,periodEnd=day,qualityByDay=[q],vehicles=[dict(v,days={day:v['days'][day]}) for v in old['vehicles'] if day in v['days']]);atomic(p,compact_day(day,raw))
def aggregate(end):
 rows={};quality=[]
 for i in range((end-START).days+1):
  day=(START+timedelta(days=i)).isoformat();x=json.loads((OUT/'days'/(day+'.json')).read_text());quality.append(x['quality'])
  for v in x['vehicles']:rows.setdefault(v['label'],{'label':v['label'],'type':v['type'],'days':{},'staysByDay':{}})['days'][day]=v['data']
 for v in rows.values():
  ds=v['days'];v['staysByDay']={d:z['stays'] for d,z in ds.items()};v['usedDays']=len(ds);v['km']=sum(z['km'] for z in ds.values());v['observableHours']=sum(z['seconds'] for z in ds.values())/3600;v['routes']=sorted({r for z in ds.values() for r in z['routes']});v['shiftCount']=sum(len(z['stays']) for z in ds.values());v['lineChanges']=sum(max(0,len(z['stays'])-1) for z in ds.values());v['longGaps']=sum(z['longGaps'] for z in ds.values())
 return {'status':'complete','periodStart':START.isoformat(),'periodEnd':end.isoformat(),'generatedAt':datetime.now(TZ).isoformat(),'qualityByDay':quality,'vehicles':list(rows.values()),'method':{'maximumGapSeconds':90,'maximumSpeedKmh':100,'shiftDefinition':'Permanenza consecutiva sulla stessa linea nella stessa giornata di servizio; lacune non aprono turni.'}}
def send(value):
 cfg=json.loads((ROOT/'.ctm-dashboard-reader.json').read_text());assert cfg['siteOrigin']==ORIGIN
 b=json.dumps(value,separators=(',',':')).encode();req=Request(ORIGIN+'/api/fleet-mission',data=b,method='POST',headers={'Content-Type':'application/json','OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']})
 with urlopen(req,timeout=90) as r:ack=json.load(r)
 with urlopen(Request(ORIGIN+'/api/fleet-mission',headers={'OAI-Sites-Authorization':'Bearer '+cfg['serviceToken']}),timeout=90) as r:read=json.load(r)
 assert ack['periodEnd']==value['periodEnd']==read['periodEnd'] and len(read['vehicles'])==len(value['vehicles'])
 return {'periodEnd':read['periodEnd'],'vehicles':len(read['vehicles']),'verifiedAt':datetime.now(TZ).isoformat(),'sha256':hashlib.sha256(b).hexdigest()}
def cycle():
 now=datetime.now(TZ);end=target(now)
 if end<START:return
 for i in range((end-START).days+1):
  day=(START+timedelta(days=i)).isoformat();cache=OUT/'days'/(day+'.json')
  if cache.exists():continue
  base=ROOT/day
  plan=json.loads((base/'plan.json').read_text())
  if not eligible(date.fromisoformat(day),now,plan):return
  # Reserve memory for collector and live readers; retry later, do not evict them.
  stats=dict(line.split() for line in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines())
  used=int(stats.get('anon',0))+int(stats.get('kernel',0));limit=int(Path('/sys/fs/cgroup/memory.max').read_text())
  if limit-used<140*1024*1024:raise RuntimeError('Insufficient memory headroom for optional analysis')
  out=OUT/'jobs'/day;out.mkdir(parents=True,exist_ok=True)
  env=dict(os.environ,CTM_FLEET_START=day,CTM_FLEET_END=day,CTM_FLEET_OUT=str(out))
  def limit():resource.setrlimit(resource.RLIMIT_AS,(96*1024*1024,96*1024*1024))
  with (out/'analysis.log').open('a') as log:subprocess.run([sys.executable,str(OUT/'analyze.py')],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1800,check=True,preexec_fn=limit)
  raw=json.loads((out/'result.json').read_text());atomic(cache,compact_day(day,raw))
 published=OUT/'published.json'
 if published.exists() and json.loads(published.read_text()).get('periodEnd')==end.isoformat():return
 payload=aggregate(end);atomic(OUT/'latest.json',payload);ack=send(payload);atomic(published,ack);print('CTM_FLEET_DAILY_PUBLISHED',json.dumps(ack),flush=True)
def main():
 OUT.mkdir(exist_ok=True);lock=(OUT/'runner.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);os.nice(15);seed()
 while True:
  try:
   cycle();p=OUT/'published.json';last=json.loads(p.read_text()) if p.exists() else {};now=datetime.now(TZ);state={'status':'waiting','checkedAt':now.isoformat(),'target':target(now).isoformat(),'lastPublication':last,'dailyAt':'06:00 Europe/Rome; retry every 5 minutes','stopAfterServiceDate':END.isoformat()};atomic(OUT/'state.json',state)
   if last.get('periodEnd')==END.isoformat():print('CTM_FLEET_DAILY_FINISHED',flush=True);return
  except Exception as e:
   # Only exception class: network errors may contain private transport information.
   atomic(OUT/'state.json',{'status':'retry','checkedAt':datetime.now(TZ).isoformat(),'errorType':type(e).__name__});print('CTM_FLEET_DAILY_RETRY',type(e).__name__,flush=True)
  time.sleep(300)
if __name__=='__main__':main()
