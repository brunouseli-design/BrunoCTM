import {currentSchedule,liveSchedule,romeDay,passageFeedStates,resolveTrip,locateVehicle} from './backend.mjs';
const MAX_AGE=120,SLOTS=24,SPAN=300;
const fresh=(t,n)=>Number.isFinite(t)&&n-t>=-60&&n-t<=MAX_AGE;
const dist=(a,b)=>{const rad=x=>x*Math.PI/180,x=rad(b.lat-a.lat),y=rad(b.lon-a.lon),h=Math.sin(x/2)**2+Math.cos(rad(a.lat))*Math.cos(rad(b.lat))*Math.sin(y/2)**2;return 12742000*Math.atan2(Math.sqrt(h),Math.sqrt(Math.max(0,1-h)));};
export function forecastPassages(schedules,states,q,now){
 const vp=states['vehicle-positions']?.feed,tu=states['trip-updates']?.feed,vehicles=new Map(),updates=new Map(),directions=new Map(),rows=[],later=[];
 if(fresh(vp?.timestamp,now))for(const v of vp.entities??[]){if(!fresh(v.timestamp??vp.timestamp,now)||![v.lat,v.lon].every(Number.isFinite))continue;const m=resolveTrip(v.trip,schedules,v.timestamp??vp.timestamp).match;if(m)vehicles.set(m.key,v);}
 if(fresh(tu?.timestamp,now))for(const u of tu.entities??[]){if(!fresh(u.timestamp??tu.timestamp,now))continue;const m=resolveTrip(u.trip,schedules,u.timestamp??tu.timestamp).match;if(m)updates.set(m.key,u);}
 for(const s of schedules)for(const [id,t] of Object.entries(s.trips??{})){
  if(t.r!==q.line)continue;const dest=t.destination||s.stops?.[t.s.at(-1)?.[1]]?.name||'Destinazione non disponibile',direction=String(t.direction??''),group=direction+'|'+dest;
  const visits=t.s.map((x,i)=>({x,i})).filter(({x})=>x[1]===q.stop);if(!visits.length)continue;directions.set(group,{id:group,direction,destination:dest});if(q.direction&&q.direction!==group)continue;
  const key=s.date+'|'+id,v=vehicles.get(key),u=updates.get(key),located=v?locateVehicle(v,t,s.stops):null;
  for(const {x,i} of visits){const planned=s.baseEpoch+(i===0?(x[3]??x[2]):(x[2]??x[3]));if(!Number.isFinite(planned)||planned<now-900)continue;if(planned>now+5400){if(planned<=now+20*3600&&i<t.s.length-1)later.push({key:key+'|'+x[0],serviceDate:s.date,trip:id,seq:x[0],line:t.r,stop:q.stop,group,direction,destination:dest,planned,predicted:null,basis:'scheduled_later',reason:null,delay:null,label:null,positionAt:null,positionStop:null,anchor:null,window:null});continue;}
   const repeated=visits.length>1;const matchStop=a=>a.seq!=null?a.seq===x[0]&&(!a.id||a.id===x[1]):!repeated&&a.id===x[1];const target=u?.stops?.find(matchStop);
   let at=null,basis='scheduled',anchor=null,reason=null;
   const cancelled=u?.trip?.relationship===3,skipped=target?.relationship===1;
   const passed=v&&located?.currentStop?.index>i||v&&located?.nextStop?.index>i&&located?.currentStop?.index!==i;
   if(passed)continue;
   if(cancelled||skipped){basis=cancelled?'cancelled':'skipped';reason=cancelled?'Cancellazione esplicita nel feed':'Fermata saltata esplicitamente nel feed';}
   else if(target&&(target.relationship??0)===0){const ev=i===0?(target.departure??target.arrival):(target.arrival??target.departure);if(ev){const n=ev.time??(Number.isFinite(ev.delay)?planned+ev.delay:null);if(Number.isFinite(n)&&n>=now-15&&n<=now+5400){at=n;basis='rt_stop';}}}
   if(!at&&!cancelled&&!skipped&&v&&u&&(u.trip.relationship??0)===0){
    // Propagate only a fresh upcoming event upstream of this visit, on the same trip.
    const candidates=[];for(const a of u.stops??[]){if((a.relationship??0)!==0)continue;const indices=t.s.map((x,j)=>({x,j})).filter(({x})=>a.seq!=null?x[0]===a.seq&&(!a.id||x[1]===a.id):x[1]===a.id);if(indices.length!==1)continue;const {x:z,j}=indices[0];if(j>i||(located?.currentStop?located.currentStop.index>j:located?.nextStop?.index>j))continue;const ev=a.arrival??a.departure,base=s.baseEpoch+(a.arrival?z[2]:z[3]);if(!ev||!Number.isFinite(base))continue;const predicted=ev.time??(Number.isFinite(ev.delay)?base+ev.delay:null);if(!Number.isFinite(predicted)||predicted<now-15||predicted>now+3600)continue;candidates.push({predicted,delay:predicted-base,index:j,stop:s.stops?.[z[1]]?.name??z[1]});}
    candidates.sort((a,b)=>a.predicted-b.predicted);const a=candidates[0];
    if(a&&(located?.currentStop||located?.nextStop)){at=planned+a.delay;if(at>=now-15&&at<=now+5400){basis='derived';anchor=a;}else at=null;}
   }
   if(at===null&&basis==='scheduled'&&planned<now)continue;
   const delta=at===null?null:at-planned;
   rows.push({key:key+'|'+x[0],serviceDate:s.date,trip:id,seq:x[0],line:t.r,stop:q.stop,group,direction,destination:dest,planned,predicted:at,basis,reason,delay:delta,label:v?.label||null,positionAt:v?.timestamp??null,positionStop:located?.currentStop?.name??located?.nextStop?.name??null,anchor:anchor?{stop:anchor.stop,delay:anchor.delay}:null,window:at!==null&&basis==='derived'?[at-60,at+120]:null});
  }
 }
 // Con meno di 3 passaggi entro 90 minuti (sera, linee poco frequenti) si completano le 3 schede con le corse successive da orario.
 later.sort((a,b)=>a.planned-b.planned);
 for(const g of new Set([...rows,...later].map(r=>r.group))){let n=rows.filter(r=>r.group===g&&(r.predicted??r.planned)>=now-15).length;for(const r of later){if(n>=3)break;if(r.group===g){rows.push(r);n++;}}}
 rows.sort((a,b)=>(a.predicted??a.planned)-(b.predicted??b.planned));
 return {now,line:q.line,stop:q.stop,stopName:schedules.map(s=>s.stops?.[q.stop]?.name).find(Boolean)||q.stop,directions:[...directions.values()],rows:rows.slice(0,12),feeds:Object.fromEntries([['vehicle-positions',vp],['trip-updates',tu]].map(([k,f])=>[k,{timestamp:f?.timestamp??null,fresh:fresh(f?.timestamp,now),error:states[k]?.error??null}])),method:'Previsione alla fermata se disponibile; altrimenti orario statico + scarto del prossimo evento a monte della stessa corsa. Finestra prudenziale, non intervallo statistico calibrato.'};
}
export async function recordPassageSamples(data,env){
 if(!env?.BUCKET)return;const now=data.now;if(data.serviceDate!==romeDay(now*1000))return;
 const bucket=Math.floor(now/SPAN),key='passage-support/slot-'+(bucket%SLOTS)+'.json';
 const positions=[...data.routes.flatMap(r=>r.vehicles),...(data.previousService?.vehicles??[])].filter(v=>fresh(v.positionTimestamp,now)&&v.label&&[v.lat,v.lon].every(Number.isFinite)).map(v=>({serviceDate:v.serviceDate,trip:v.trip,label:v.label,at:v.positionTimestamp,lat:v.lat,lon:v.lon}));
 if(!positions.length)return;
 const old=await env.BUCKET.get(key);let value=old?await old.json():null;if(!value||value.bucket!==bucket)value={bucket,startedAt:now,lastReadAt:now,points:[]};
 const seen=new Set(value.points.map(p=>[p.serviceDate,p.trip,p.label,p.at].join('|')));let added=0;for(const p of positions){const k=[p.serviceDate,p.trip,p.label,p.at].join('|');if(!seen.has(k)){value.points.push(p);seen.add(k);added++;}}
 if(!added)return;value.lastReadAt=now;if(value.points.length>10000)value.points=value.points.slice(-10000);
 await env.BUCKET.put(key,JSON.stringify(value),{onlyIf:old?.etag?{etagMatches:old.etag}:undefined,httpMetadata:{contentType:'application/json'}});
}
export function observedPassages(schedules,buckets,q,now){
 const byTrip=new Map(),starts=[];for(const b of buckets){if(!b||!Number.isFinite(b.startedAt)||b.lastReadAt<now-7200||b.startedAt>now+60)continue;starts.push(b.startedAt);for(const p of b.points??[]){if(p.at<now-3600||p.at>now+60)continue;const s=schedules.find(s=>s.date===p.serviceDate),t=s?.trips?.[p.trip];if(!t||t.r!==q.line)continue;const dest=t.destination||s.stops?.[t.s.at(-1)?.[1]]?.name||'Destinazione non disponibile',group=String(t.direction??'')+'|'+dest;if(q.direction&&q.direction!==group)continue;const visits=t.s.map((x,i)=>({x,i,at:s.baseEpoch+(x[2]??x[3])})).filter(z=>z.x[1]===q.stop&&Math.abs(z.at-p.at)<=1800);if(visits.length!==1)continue;const target=s.stops?.[q.stop];if(!target)continue;const z=visits[0],key=[p.serviceDate,p.trip,z.x[0],p.label].join('|'),a=byTrip.get(key)||{key,serviceDate:p.serviceDate,trip:p.trip,label:p.label,seq:z.x[0],planned:z.at,group,destination:dest,points:[]};if(!a.points.some(x=>x.at===p.at))a.points.push({...p,distance:dist(p,target)});byTrip.set(key,a);}}
 const rows=[];for(const a of byTrip.values()){a.points.sort((x,y)=>x.at-y.at);const nearest=a.points.reduce((a,b)=>a.distance<b.distance?a:b);if(nearest.distance>40)continue;const i=a.points.indexOf(nearest),before=a.points[i-1],after=a.points[i+1];rows.push({...a,points:undefined,observedAt:nearest.at,distance:Math.round(nearest.distance),delay:nearest.at-a.planned,before:before?{at:before.at,distance:Math.round(before.distance)}:null,after:after?{at:after.at,distance:Math.round(after.distance)}:null,basis:'gps_near_stop',samplingGap:before&&after?after.at-before.at:null});}
 rows.sort((a,b)=>b.observedAt-a.observedAt);return {rows:rows.slice(0,12),startedAt:starts.length?Math.min(...starts):null,windowStart:now-3600,windowEnd:now,limitation:'Campione GPS più vicino entro 40 m: non certifica attraversamento esatto, direzione, sosta o apertura porte. Solo letture della dashboard conservate nelle ultime 2 ore; consultazione ultimi 60 minuti. Prima dell’attivazione o fra letture possono mancare dati. Non modifica le corse concluse.'};
}
export async function passagesApi(request,env,fallback){
 if(request.method!=='GET')return new Response('Method not allowed',{status:405});const u=new URL(request.url),q={line:u.searchParams.get('line')||'',stop:u.searchParams.get('stop')||'',direction:u.searchParams.get('direction')||''};
 if(!q.line||q.line.length>80||!q.stop||q.stop.length>120||q.direction.length>600)return Response.json({error:'Selezionare linea e fermata valide'},{status:400});
 try{const now=Date.now()/1000,primary=await liveSchedule(env,fallback,now),day=primary.date,schedules=[primary];for(const n of [-1,1]){const d=new Date(Date.parse(day+'T12:00:00Z')+n*86400000).toISOString().slice(0,10);try{schedules.push(await currentSchedule(env,fallback,d));}catch{}}
 const states=await passageFeedStates(),result=forecastPassages(schedules,states,q,now);let buckets=[];if(env?.BUCKET){const end=Math.floor(now/SPAN);buckets=await Promise.all(Array.from({length:14},async(_,i)=>{try{const b=await env.BUCKET.get('passage-support/slot-'+((end-i)%SLOTS)+'.json');return b?await b.json():null;}catch{return null;}}));}result.observations=observedPassages(schedules,buckets,q,now);return Response.json(result,{headers:{'Cache-Control':'no-store'}});
 }catch(e){return Response.json({error:'Passaggi temporaneamente non disponibili',code:e.code||'PASSAGES_ERROR'},{status:503,headers:{'Cache-Control':'no-store'}});}
}
