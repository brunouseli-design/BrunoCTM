import {loadStreetMap,streetReference} from './map-location.mjs';
// Public GTFS endpoints only. No connection to, writes on, or restart of the collector.
const UPSTREAM='https://flashnetctm.miz.it/download/gtfs/gtfs-rt-';
const decoder=new TextDecoder();
function fields(b){let p=0;const out=new Map();const vi=()=>{let v=0n,shift=0n,x;do{if(p>=b.length)throw Error('Protobuf troncato');x=b[p++];v|=BigInt(x&127)<<shift;shift+=7n;if(shift>70n)throw Error('Varint troppo lungo');}while(x&128);return v<=BigInt(Number.MAX_SAFE_INTEGER)?Number(v):v;};while(p<b.length){const tag=vi(),n=Math.floor(tag/8),w=tag&7;let v;if(w===0)v=vi();else if(w===2){const len=vi();v=b.subarray(p,p+len);p+=len;}else if(w===5){v=new DataView(b.buffer,b.byteOffset+p,4).getFloat32(0,true);p+=4;}else if(w===1){v=b.subarray(p,p+8);p+=8;}else throw Error('Protobuf non supportato');if(p>b.length)throw Error('Protobuf troncato');if(!out.has(n))out.set(n,[]);out.get(n).push(v);}return out;}
const first=(m,k,d=null)=>m.get(k)?.[0]??d;
const sub=(m,k)=>fields(first(m,k,new Uint8Array()));
const str=(m,k)=>decoder.decode(first(m,k,new Uint8Array()));
const signed=x=>typeof x==='bigint'?Number(BigInt.asIntN(32,x)):x>2147483647?x-4294967296:x;
const radians=x=>x*Math.PI/180;
function distance(a,b){const lat=radians(b.lat-a.lat),lon=radians(b.lon-a.lon);const h=Math.sin(lat/2)**2+Math.cos(radians(a.lat))*Math.cos(radians(b.lat))*Math.sin(lon/2)**2;return 6371000*2*Math.atan2(Math.sqrt(h),Math.sqrt(1-h));}
export function routePosition(v,trip,schedule){
 const points=schedule.shapes?.[trip.shapeId];
 const unknown=reason=>({status:'unknown',label:'Percorso non determinabile',reason,distance:null});
 if(!Number.isFinite(v.lat)||!Number.isFinite(v.lon))return unknown('GPS non valido');
 if(!Array.isArray(points)||points.length<2)return unknown('Geometria GTFS della corsa non disponibile; le sole fermate non bastano.');
 const scale=Math.cos(radians(v.lat));let nearest=Infinity,maxSegment=0;
 for(let i=1;i<points.length;i++){
  const a=points[i-1],b=points[i];if(![...a,...b].every(Number.isFinite))return unknown('Geometria GTFS non valida');
  const ax=radians(a[1]-v.lon)*6371000*scale,ay=radians(a[0]-v.lat)*6371000;
  const bx=radians(b[1]-v.lon)*6371000*scale,by=radians(b[0]-v.lat)*6371000;
  const dx=bx-ax,dy=by-ay,len=dx*dx+dy*dy;maxSegment=Math.max(maxSegment,Math.sqrt(len));
  const f=len?Math.max(0,Math.min(1,-(ax*dx+ay*dy)/len)):0;
  nearest=Math.min(nearest,Math.hypot(ax+f*dx,ay+f*dy));
 }
 const d=Math.round(nearest);
 if(maxSegment>250)return {...unknown('Geometria GTFS semplificata: confronto non sufficientemente preciso.'),distance:d};
 const status=nearest<=60?'on_route':nearest>150?'off_route':'uncertain';
 return {status,label:status==='on_route'?'Sul percorso di linea · compatibile con GPS':status==='off_route'?'Fuori percorso di linea · possibile scostamento':'Percorso incerto · margine GPS',distance:d,reason:'Distanza dalla geometria GTFS della corsa assegnata. Entro 60 m: compatibile; oltre 150 m: possibile scostamento. Non certifica una deviazione o la direzione di marcia.'};
}
export function locateVehicle(v,trip,catalog){
 const list=trip.s.map((s,i)=>{const c=catalog?.[s[1]];return c?{id:s[1],seq:s[0],index:i,...c,distance:Math.round(distance(v,c))}:null;}).filter(Boolean);
 const named=s=>s?{...s,mapUrl:'https://www.google.com/maps/search/?api=1&query='+s.lat+','+s.lon}:null;
 const explicit=v.stopId?list.find(s=>s.id===v.stopId&&(v.stopSequence==null||s.seq===v.stopSequence)):v.stopSequence!=null?list.find(s=>s.seq===v.stopSequence):null;
 const nearest=list.reduce((best,s)=>!best||s.distance<best.distance?s:best,null);
 let current=null,next=null;
 if(explicit&&v.currentStatus===1)current={...named(explicit),basis:'rt_stopped',description:'Alla fermata · indicata dal feed'};
 else if(nearest&&nearest.distance<=120)current={...named(nearest),basis:'gps_nearby',description:'Nei pressi · stima GPS, non sosta accertata'};
 if(explicit&&[0,2].includes(v.currentStatus))next={...named(explicit),basis:'rt_target',description:v.currentStatus===0?'In avvicinamento · feed':'Destinazione indicata dal feed'};
 else if(current){const n=list.find(s=>s.index>current.index);if(n)next={...named(n),basis:'route_after_nearby',description:'Successiva lungo la corsa · stima'};}
 else {
  // Project GPS onto segments between ordered stops. This is an estimate,
  // not map matching to the full road shape; reject off-route projections.
  let best=null;
  const scale=Math.cos(radians(v.lat));
  for(let i=0;i<list.length-1;i++){
   const a=list[i],b=list[i+1];if(b.index!==a.index+1)continue;
   const ax=radians(a.lon-v.lon)*6371000*scale,ay=radians(a.lat-v.lat)*6371000;
   const bx=radians(b.lon-v.lon)*6371000*scale,by=radians(b.lat-v.lat)*6371000;
   const dx=bx-ax,dy=by-ay,len=dx*dx+dy*dy;if(!len)continue;
   const f=Math.max(0,Math.min(1,-(ax*dx+ay*dy)/len)),d=Math.hypot(ax+f*dx,ay+f*dy);
   if(!best||d<best.d)best={d,stop:b};
  }
  if(best&&best.d<=200)next={...named(best.stop),basis:'gps_segment',description:'Stimata da GPS e sequenza fermate'};
 }
 return {currentStop:current,nextStop:next,nearestStop:named(nearest),vehicleMapUrl:'https://www.google.com/maps/search/?api=1&query='+v.lat+','+v.lon};
}
export function decodeFeed(bytes,kind){const f=fields(bytes),h=sub(f,1);if(!['1.0','2.0'].includes(str(h,1)))throw Error('Versione GTFS-RT non valida');const entities=[];for(const raw of f.get(2)??[]){const e=fields(raw);if(first(e,2,0))continue;const key=kind==='vehicle-positions'?4:3;if(!e.has(key))continue;const x=sub(e,key),t=sub(x,1);const trip={id:str(t,1),date:str(t,3),startTime:str(t,2),relationship:first(t,4,0)};if(key===4){const v=sub(x,8),pos=sub(x,2);entities.push({trip,id:str(v,1),label:str(v,2),timestamp:first(x,5),stopId:str(x,7),stopSequence:first(x,3),currentStatus:first(x,4,2),lat:first(pos,1),lon:first(pos,2)});}else{const stops=[];for(const r of x.get(2)??[]){const s=fields(r),events={};for(const [label,key] of [['arrival',2],['departure',3]])if(s.has(key)){const ev=sub(s,key);events[label]={delay:ev.has(1)?signed(first(ev,1)):null,time:first(ev,2)};}stops.push({seq:first(s,1),id:str(s,4),relationship:first(s,5,0),...events});}entities.push({trip,timestamp:first(x,4),stops});}}return {timestamp:first(h,3),version:str(h,1),entities};}
const snapshots={};let lastRefresh=0,pending=null;
async function refresh(){if(pending)return pending;if(Date.now()-lastRefresh<25000)return;pending=(async()=>{await Promise.all(['vehicle-positions','trip-updates'].map(async kind=>{try{const res=await fetch(UPSTREAM+kind+(globalThis.process?.env?.FEED_VECCHI?'.pb':'_v2.pb'),{signal:AbortSignal.timeout(12000),headers:{'User-Agent':'CTM-Live-Dashboard/1.0'}});if(!res.ok)throw Error('HTTP '+res.status);const bytes=new Uint8Array(await res.arrayBuffer());if(bytes.length>20*1024*1024)throw Error('Risposta troppo grande');snapshots[kind]={feed:decodeFeed(bytes,kind),fetched:Date.now(),error:null};}catch(e){snapshots[kind]={...snapshots[kind],error:String(e.message).slice(0,160)};}}));lastRefresh=Date.now();})().finally(()=>pending=null);return pending;}
export function lineStopCounts(trips,stops={}){
 const paths=trips.map(t=>({trip:t,ids:(t.s??[]).map(x=>x[1]).filter(x=>x!=null&&String(x)!=='').map(String)}));
 if(!paths.length||paths.some(p=>p.ids.length<2))return null;
 const all=new Set(paths.flatMap(p=>p.ids));
 const loops=paths.filter(p=>p.ids[0]===p.ids.at(-1));
 const followsLoop=(ids,ring)=>{for(let start=0;start<ring.length-1;start++){if(ring[start]!==ids[0])continue;let at=start,ok=true;const doubled=ring.slice(0,-1).concat(ring);for(const id of ids.slice(1)){at=doubled.indexOf(id,at+1);if(at<0||at>start+ring.length-1){ok=false;break;}}if(ok)return true;}return false;};
 const circular=loops.length>0&&paths.every(p=>p.ids[0]===p.ids.at(-1)||loops.some(l=>followsLoop(p.ids,l.ids)));
 if(circular)return {total:all.size,circular:true,directions:[],basis:'distinct_stop_ids_in_service_day_including_terminals'};
 const known=paths.every(p=>p.trip.direction!==null&&p.trip.direction!==undefined&&String(p.trip.direction)!=='');
 const terminals=new Set(paths.map(p=>p.ids.at(-1)));const canUseTerminal=!known&&terminals.size===2;
 if(!known&&!canUseTerminal)return {total:all.size,circular:false,directions:[],directionUnavailable:true,basis:'distinct_stop_ids_in_service_day_including_terminals'};
 const groups=new Map();for(const p of paths){const key=known?String(p.trip.direction):p.ids.at(-1);if(!groups.has(key))groups.set(key,{ids:new Set(),terminals:new Map()});const g=groups.get(key);p.ids.forEach(id=>g.ids.add(id));const terminal=p.ids.at(-1);g.terminals.set(terminal,(g.terminals.get(terminal)??0)+1);}
 const directions=[...groups].sort(([a],[b])=>a.localeCompare(b,'it',{numeric:true})).map(([id,g])=>{const names=[...new Set([...g.terminals].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).map(([stop])=>stops[stop]?.name||'capolinea senza nome nel programma'))];return {id,total:g.ids.size,label:'verso '+names[0]+(names.length>1?' (varianti verso '+names.slice(1).join(', ')+')':''),basis:known?'static_direction_id':'static_terminal'};});
 return {total:directions.reduce((sum,d)=>sum+d.total,0),uniqueTotal:all.size,circular:false,directions,basis:'sum_of_direction_stop_counts_including_terminals'};
}
export function compute(schedule,states,epoch){const clock=epoch-schedule.baseEpoch;const ds=schedule.date.replaceAll('-','');const byRoute=new Map();const get=r=>{if(!byRoute.has(r))byRoute.set(r,{id:r,total:0,scheduledStart:null,scheduledEnd:null,actualCompleted:null,scheduledNow:0,next30:0,ended:0,observed:0,early:0,late:0,forecastCount:0,vehicles:[],forecasts:[],nextDepartures:[],profile:Array(28).fill(0)});return byRoute.get(r);};const index=new Map();
for(const [id,t] of Object.entries(schedule.trips)){const r=get(t.r);r.total++;if(Number.isFinite(t.a))r.scheduledStart=r.scheduledStart==null?t.a:Math.min(r.scheduledStart,t.a);if(Number.isFinite(t.b))r.scheduledEnd=r.scheduledEnd==null?t.b:Math.max(r.scheduledEnd,t.b);if(t.a<=clock&&clock<t.b)r.scheduledNow++;if(t.b<=clock)r.ended++;if(t.a>clock&&t.a<=clock+1800){r.next30++;r.nextDepartures.push({trip:id,time:t.a});}index.set(id,t);}
// Hourly maximum concurrent trips; stops and inter-trip layovers are not included.
for(const r of byRoute.values()){const trips=Object.values(schedule.trips).filter(t=>t.r===r.id);r.stopCounts=lineStopCounts(trips,schedule.stops);for(let h=0;h<28;h++){const a=h*3600,b=a+3600,events=[];for(const t of trips)if(t.a<b&&t.b>a&&t.b>t.a)events.push([Math.max(a,t.a),1],[Math.min(b,t.b),-1]);events.sort((x,y)=>x[0]-y[0]||x[1]-y[1]);let n=0;for(const [,d]of events){n+=d;r.profile[h]=Math.max(r.profile[h],n);}}}
const vp=states['vehicle-positions']?.feed,tu=states['trip-updates']?.feed;
const fresh=stamp=>Number.isFinite(stamp)&&epoch-stamp>=-60&&epoch-stamp<=120;
let stale=0,unmatched=0,otherDay=0;const vehicles=new Map(),presentTrips=new Set();const fuel={BEV:0,Filobus:0,Idrogeno:0,Diesel:0,'Non classificato':0};
for(const v of vp?.entities??[]){const resolved=resolveTrip(v.trip,[schedule],v.timestamp??vp.timestamp);if(!resolved.match){if(resolved.reason==='unknown_trip')unmatched++;else otherDay++;continue;}const t=index.get(v.trip.id);if(!t){unmatched++;continue;}if(!fresh(vp.timestamp)||!fresh(v.timestamp??vp.timestamp)){stale++;continue;}if(!Number.isFinite(v.lat)||!Number.isFinite(v.lon)||Math.abs(v.lat)>90||Math.abs(v.lon)>180)continue;const key=v.id||v.label||v.trip.id;if(vehicles.has(key))continue;const type=!v.label?'Non classificato':/^e/i.test(v.label)?'BEV':/^7[0-9]*$/.test(v.label)?'Filobus':/^9[0-9]*$/.test(v.label)?'Idrogeno':'Diesel';const row={label:v.label||('ID '+v.id),id:v.id,trip:v.trip.id,route:t.r,fuel:type,age:Math.round(epoch-(v.timestamp??vp.timestamp)),inSchedule:t.a<=clock&&clock<t.b,lat:v.lat,lon:v.lon,positionTimestamp:v.timestamp??vp.timestamp,...locateVehicle(v,t,schedule.stops)};vehicles.set(key,row);presentTrips.add(v.trip.id);fuel[type]++;get(t.r).vehicles.push(row);}
let cancellationSignals=0;const cancellations=[];for(const u of tu?.entities??[]){if(u.trip.relationship===3&&u.trip.date===ds&&index.has(u.trip.id)&&fresh(tu.timestamp)&&fresh(u.timestamp??tu.timestamp)){const t=index.get(u.trip.id);cancellationSignals++;cancellations.push({serviceDate:schedule.date,trip:u.trip.id,route:t.r,timestamp:u.timestamp??tu.timestamp});continue;}if(!resolveTrip(u.trip,[schedule],u.timestamp??tu.timestamp).match||!fresh(tu.timestamp)||!fresh(u.timestamp??tu.timestamp))continue;const t=index.get(u.trip.id);if(!t)continue;if(u.trip.relationship===3){cancellationSignals++;cancellations.push({serviceDate:schedule.date,trip:u.trip.id,route:t.r,timestamp:u.timestamp??tu.timestamp});continue;}if(u.trip.relationship!==0||!presentTrips.has(u.trip.id))continue;let best=null;for(const s of u.stops){if(s.relationship!==0)continue;const match=s.seq!=null?t.s.find(x=>x[0]===s.seq):t.s.filter(x=>x[1]===s.id).length===1?t.s.find(x=>x[1]===s.id):null;if(!match||s.id&&match[1]!==s.id)continue;for(const [kind,i]of [['arrival',2],['departure',3]]){const ev=s[kind];if(!ev||match[i]==null)continue;const planned=schedule.baseEpoch+match[i],predicted=ev.time??(ev.delay!=null?planned+ev.delay:null);if(predicted==null||predicted<epoch||predicted>epoch+3600)continue;if(!best||predicted<best.predicted)best={trip:u.trip.id,stop:match[1],stopName:schedule.stops?.[match[1]]?.name??match[1],event:kind,planned,predicted,delay:predicted-planned};}}if(best){const r=get(t.r);r.forecasts.push(best);}}
for(const r of byRoute.values()){r.observed=r.vehicles.length;r.forecastCount=r.forecasts.length;r.early=r.forecasts.filter(f=>f.delay< -60).length;r.late=r.forecasts.filter(f=>f.delay>300).length;const ds=r.forecasts.map(f=>f.delay).sort((a,b)=>a-b);r.medianDelay=ds.length?ds[Math.floor(ds.length/2)]:null;r.nextDepartures.sort((a,b)=>a.time-b.time);r.vehicles.sort((a,b)=>a.label.localeCompare(b.label,'it',{numeric:true}));r.status=!vp||!fresh(vp.timestamp)?'stale':r.scheduledNow>0&&!r.observed?'check':r.late?'late':r.early?'early':r.observed?'live':r.ended===r.total?'ended':'waiting';}
const routes=[...byRoute.values()].sort((a,b)=>a.id.localeCompare(b.id,'it',{numeric:true}));return {now:epoch,baseEpoch:schedule.baseEpoch,serviceDate:schedule.date,staticSource:schedule.sourceLabel,staticTrips:index.size,progressive:{plannedCompleted:routes.reduce((n,r)=>n+r.ended,0),actualCompleted:null,asOf:epoch,historyStatus:'not_connected',definition:'Corse con ultimo arrivo entro l’ora di interrogazione'},staticRoutes:routes.length,staticLastArrival:Math.max(...Object.values(schedule.trips).map(t=>t.b)),scheduledNow:routes.reduce((n,r)=>n+r.scheduledNow,0),observed:vehicles.size,observedInScheduledWindow:[...vehicles.values()].filter(v=>v.inSchedule).length,forecastCount:routes.reduce((n,r)=>n+r.forecastCount,0),early:routes.reduce((n,r)=>n+r.early,0),late:routes.reduce((n,r)=>n+r.late,0),fuel,stale,unmatched,otherDay,cancellationSignals,cancellations,routes,feeds:Object.fromEntries(['vehicle-positions','trip-updates'].map(k=>[k,{timestamp:states[k]?.feed?.timestamp??null,age:states[k]?.feed?.timestamp?Math.round(epoch-states[k].feed.timestamp):null,fresh:fresh(states[k]?.feed?.timestamp),fetched:states[k]?.fetched??null,error:states[k]?.error??null,entities:states[k]?.feed?.entities.length??0}]))};}
export async function api(schedule,context=[schedule]){await refresh();const filtered=Object.fromEntries(Object.entries(snapshots).map(([kind,state])=>[kind,{...state,feed:state.feed?{...state.feed,entities:state.feed.entities.flatMap(e=>{const match=resolveTrip(e.trip,context,e.timestamp??state.feed.timestamp).match;return match?.serviceDate===schedule.date?[{...e,trip:{...e.trip,id:match.id,date:schedule.date.replaceAll('-','')}}]:[];})}:null}]));const data=compute(schedule,filtered,Date.now()/1000);for(const k of Object.keys(data.feeds)){data.feeds[k].entities=snapshots[k]?.feed?.entities.length??0;data.feeds[k].matchedEntities=filtered[k]?.feed?.entities.length??0;}return data;}

export function validDay(day){return typeof day==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(day)&&!isNaN(Date.parse(day+'T12:00:00Z'))&&new Date(day+'T12:00:00Z').toISOString().slice(0,10)===day;}
export function baseForDay(day){const zero=Date.parse(day+'T00:00:00Z');const hour=Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Rome',hour:'2-digit',hourCycle:'h23'}).format(zero));return zero/1000-hour*3600;}
export function tripKey(day,id){return day+'|'+id;}
export function resolveTrip(desc,schedules,stamp){
 // Feed _v2 dell'AVM (dicembre 2026): codice corsa a 17 cifre; le ultime 7 sono quelle del codice dello statico, uniche nella giornata.
 if(desc?.id&&desc.id.length===17){for(const s of schedules){const m=s.__coda7??=Object.fromEntries(Object.keys(s.trips??{}).map(k=>[k.slice(-7),k]));const id=m[desc.id.slice(-7)];if(id){desc={...desc,id};break;}}}
 const candidates=schedules.flatMap(s=>{const t=s.trips?.[desc.id];if(!t||!Number.isFinite(stamp))return [];const start=s.baseEpoch+t.a,end=s.baseEpoch+t.b;if(stamp<start-1800||stamp>end+3600)return [];const d=desc.date,own=s.date.replaceAll('-',''),civil=romeDay(stamp*1000).replaceAll('-','');const shifted=t.a>=86400&&d===civil&&d!==own;const clock=x=>{const m=/^(\d{1,3}):(\d{2}):(\d{2})$/.exec(x||'');return m?Number(m[1])*3600+Number(m[2])*60+Number(m[3]):null;};if(d&&d!==own&&!(shifted&&clock(desc.startTime)===t.a%86400))return [];return [{serviceDate:s.date,id:desc.id,trip:t,key:tripKey(s.date,desc.id),inferred:!d||shifted}];});
 return candidates.length===1?{match:candidates[0]}:{match:null,reason:candidates.length?'ambiguous_day':schedules.some(s=>s.trips?.[desc.id])?'undetermined_day':'unknown_trip'};
}
export function validateSchedule(s,now=Date.now()/1000){
 if(!s||!validDay(s.date)||s.date>romeDay((now+86400)*1000)||!Number.isFinite(s.baseEpoch)||s.baseEpoch!==baseForDay(s.date)||!s.trips||Array.isArray(s.trips)||!s.stops||Object.keys(s.trips).length>20000||!Object.keys(s.trips).length)return false;
 for(const [id,t]of Object.entries(s.trips)){if(!id||id.length>200||typeof t.r!=='string'||!Number.isFinite(t.a)||!Number.isFinite(t.b)||t.a<0||t.b<t.a||t.b>259200||!Array.isArray(t.s)||!t.s.length||t.s.length>2000)return false;let seq=-1;for(const stop of t.s){if(!Array.isArray(stop)||stop.length!==4||!Number.isInteger(stop[0])||stop[0]<=seq||!s.stops[stop[1]]||stop.slice(2).some(x=>x!==null&&(!Number.isFinite(x)||x<t.a||x>t.b)))return false;seq=stop[0];}}
 return Object.values(s.stops).every(x=>typeof x.name==='string'&&Number.isFinite(x.lat)&&Math.abs(x.lat)<=90&&Number.isFinite(x.lon)&&Math.abs(x.lon)<=180);
}
export function validateHistory(h,s,now=Date.now()/1000){
 if(!h||h.serviceDate!==s.date||!validDay(h.serviceDate)||!Number.isFinite(h.generatedAt)||h.generatedAt>now+60||h.generatedAt<s.baseEpoch||h.asOf!==null&&!Number.isFinite(h.asOf)||h.asOf>h.generatedAt+60||h.asOf!==null&&h.asOf<s.baseEpoch-1800||!h.completions||Array.isArray(h.completions)||Object.keys(h.completions).length>20000)return false;
 const last=Math.max(...Object.values(s.trips).map(t=>t.b));if(h.asOf>s.baseEpoch+last+5400)return false;
 for(const [id,e]of Object.entries(h.completions)){const t=s.trips[id];if(!t||!Number.isFinite(e.at)||e.at>s.baseEpoch+t.b+3600||e.at<s.baseEpoch+t.a||e.at>h.generatedAt+60||h.asOf!==null&&e.at>h.asOf+60)return false;}
 for(const stamp of [h.lastValidAcquisition,h.lastUsablePositionAt,h.archiveLastRequest])if(stamp!=null&&(!Number.isFinite(stamp)||stamp>h.generatedAt+60||stamp<s.baseEpoch-1800||stamp>s.baseEpoch+last+5400))return false;
 for(const [id,e]of Object.entries(h.trips??{})){const t=s.trips[id];if(!t||!['observed','gps_approach','confirmed'].includes(e.status))return false;for(const ts of [e.firstSeen,e.lastSeen,e.confirmedAt,e.approachAt])if(ts!=null&&(!Number.isFinite(ts)||ts<s.baseEpoch+t.a-1800||ts>s.baseEpoch+t.b+3600||ts>h.generatedAt+60))return false;if(e.firstSeen>e.lastSeen||h.asOf!==null&&e.lastSeen>h.asOf+60)return false;if(e.status==='confirmed'&&(!h.completions[id]||h.completions[id].basis!=='rt_final_confirmed_v2'||h.completions[id].at!==e.confirmedAt))return false;if(e.status==='gps_approach'&&(!h.approaches?.[id]||h.approaches[id].at!==e.approachAt))return false;}
 for(const [id,e]of Object.entries(h.approaches??{})){const t=s.trips[id];if(!t||!Number.isFinite(e.at)||e.at<s.baseEpoch+t.a-1800||e.at>s.baseEpoch+t.b+3600||e.at>h.generatedAt+60||h.asOf!==null&&e.at>h.asOf+60)return false;}
 for(const e of h.cancellations??[]){const t=s.trips[e.trip];if(!t||e.serviceDate!==s.date||e.route!==t.r||!Number.isFinite(e.timestamp)||e.timestamp<s.baseEpoch-1800||e.timestamp>s.baseEpoch+last+5400||e.timestamp>h.generatedAt+60)return false;}
 return true;
}
export function applyHistory(schedule,data,history){
 if(!validateHistory(history,schedule,data.now)){data.progressive.historyStatus='invalid_or_missing';return data;}
 const confirmed={},approaches={};for(const [id,e]of Object.entries(history.completions)){const target=e.basis==='rt_final_confirmed_v2'?confirmed:approaches;target[id]=e;}
 for(const [id,e]of Object.entries(history.approaches??{})){const t=schedule.trips[id];if(t&&Number.isFinite(e.at)&&e.at>=schedule.baseEpoch+t.a-1800&&e.at<=schedule.baseEpoch+t.b+3600&&e.at<=data.now+60)approaches[id]=e;}
 for(const id of Object.keys(confirmed))delete approaches[id];
 for(const r of data.routes){r.actualCompleted=Object.keys(confirmed).filter(id=>schedule.trips[id].r===r.id).length;r.gpsApproaches=Object.keys(approaches).filter(id=>schedule.trips[id].r===r.id).length;r.seenTrips=history.routes?.[r.id]?.seenTrips??null;}
 Object.assign(data.progressive,{actualCompleted:Object.keys(confirmed).length,gpsApproaches:Object.keys(approaches).length,historyStatus:'connected',actualAsOf:history.asOf,historyGeneratedAt:history.generatedAt,readerStale:data.now-history.generatedAt>90,historyStale:!history.finished&&(history.lastUsablePositionAt==null||data.now-history.lastUsablePositionAt>120),lastValidAcquisition:history.lastValidAcquisition??null,lastUsablePositionAt:history.lastUsablePositionAt??null,observedTrips:Object.values(history.routes??{}).reduce((n,r)=>n+(r.seenTrips||0),0),historyMethod:history.method,historyLimitations:history.limitations,historyQuality:history.quality,historyFeeds:history.feeds});
 data.historyDetailAvailable=history.schemaVersion===2;data.tripHistory=history.trips??{};data.archivedCancellations=history.cancellations??[];data.historyFinished=history.finished;return data;
}
export async function snapshotWithHistory(schedule,env,previous=null,context=null){
 context=context??[schedule,...(previous?[previous]:[])];const data=await api(schedule,context);const streetMap=await loadStreetMap(env);for(const r of data.routes)for(const v of r.vehicles){v.serviceDate=schedule.date;v.key=tripKey(schedule.date,v.trip);v.locationReference=streetReference(v,streetMap);v.fleetInfo=matchFleet(v.label,typeof FLEET!=='undefined'?FLEET:null);}
 if(env?.BUCKET){try{const obj=await env.BUCKET.get('history/'+schedule.date+'.json');if(obj)applyHistory(schedule,data,await obj.json());}catch{data.progressive.historyError='Storico temporaneamente non disponibile';}}
 data.provenance=schedule.provenance??null;const canceledIds=new Set([...(data.archivedCancellations??[]),...(data.cancellations??[])].map(c=>c.trip));data.tripDetails=Object.entries(schedule.trips).map(([id,t])=>({id,key:tripKey(schedule.date,id),serviceDate:schedule.date,route:t.r,start:t.a,end:t.b,direction:t.direction??null,destination:t.destination||schedule.stops[t.s.at(-1)[1]]?.name,stops:t.s.map(x=>({id:x[1],name:schedule.stops[x[1]]?.name})),...(data.tripHistory?.[id]??{}),explicitCancellation:canceledIds.has(id)}));
 data.network=Object.entries(schedule.trips).reduce((out,[id,t])=>{const k=t.r+'|'+(t.direction??'')+'|'+t.s.map(x=>x[1]).join(',');if(!out[k])out[k]={route:t.r,direction:t.direction,points:schedule.shapes?.[t.shapeId]??t.s.map(x=>schedule.stops[x[1]]).filter(Boolean).map(x=>[x.lat,x.lon])};return out;},{});
 if(previous){const prev=await snapshotWithHistory(previous,env,null,context);const now=data.now;data.previousService={serviceDate:previous.date,activeTrips:prev.tripDetails.filter(t=>previous.baseEpoch+t.start<=now&&now<previous.baseEpoch+t.end),vehicles:prev.routes.flatMap(r=>r.vehicles),progressive:prev.progressive};const candidates=[...data.routes.flatMap(r=>r.vehicles),...data.previousService.vehicles];const seen=new Set();for(const v of candidates){const key=v.id||v.label;if(seen.has(key)){data.previousService.vehicles=data.previousService.vehicles.filter(x=>x!==v);}seen.add(key);}}
 return data;
}
export async function storeHistory(request,env){
 if(!env?.BUCKET)return new Response('Storage unavailable',{status:503});const body=await request.text();if(body.length>6*1024*1024)return new Response('Too large',{status:413});let h;try{h=JSON.parse(body);}catch{return new Response('Invalid JSON',{status:400});}if(!validDay(h.serviceDate))return new Response('Invalid date',{status:400});if(h.quality?.replayInProgress)return new Response('Replay incomplete; previous history preserved',{status:409});const schedule=await env.BUCKET.get('schedule/'+h.serviceDate+'.json');if(!schedule||!validateHistory(h,await schedule.json()))return new Response('Invalid history',{status:400});const key='history/'+h.serviceDate+'.json';const old=await env.BUCKET.get(key);if(old&&(await old.json()).generatedAt>h.generatedAt)return Response.json({status:'older_payload_ignored'});await env.BUCKET.put(key,body,{httpMetadata:{contentType:'application/json'}});return Response.json({status:'stored',asOf:h.asOf,completed:Object.keys(h.completions).length});
}

export function matchFleet(label,catalog){
 const m=String(label??'').trim().toUpperCase().match(/^(E?)([0-9]+)$/);if(!m||!catalog)return null;
 const confirmed=catalog.overrides?.[m[1]+String(Number(m[2]))];if(confirmed)return {...confirmed,confirmedByUser:true};
 const n=Number(m[2]),r=catalog.ranges.find(x=>x.prefix===m[1]&&n>=x.first&&n<=x.last);
 return r?{brand:r.brand,model:r.model,lengthMeters:r.lengthMeters,source:catalog.source,method:catalog.method}:null;
}

export function romeDay(epoch=Date.now()){return new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(epoch));}
export async function currentSchedule(env,fallback,day=romeDay()){if(!validDay(day))throw Error('Data non valida');if(day===fallback.date){const obj=await env?.BUCKET?.get('schedule/'+day+'.json');return obj?obj.json():fallback;}const obj=await env?.BUCKET?.get('schedule/'+day+'.json');if(!obj){const e=Error('Programma della giornata '+day+' non ancora disponibile; confronto sospeso, nessun valore di ieri sostituito');e.code='SCHEDULE_UNAVAILABLE';throw e;}return obj.json();}
export async function storeSchedule(request,env){if(!env?.BUCKET)return new Response('Storage unavailable',{status:503});const raw=await request.text();if(raw.length>12*1024*1024)return new Response('Too large',{status:413});let s;try{s=JSON.parse(raw);}catch{return new Response('Invalid JSON',{status:400});}if(!validateSchedule(s))return new Response('Invalid schedule',{status:400});await env.BUCKET.put('schedule/'+s.date+'.json',raw,{httpMetadata:{contentType:'application/json'}});return Response.json({status:'stored',serviceDate:s.date,trips:Object.keys(s.trips).length});}

export async function passageFeedStates(){await refresh();return snapshots;}

export async function liveSchedule(env,fallback,now=Date.now()/1000){
 const today=romeDay(now*1000),previousDay=new Date(Date.parse(today+'T12:00:00Z')-86400000).toISOString().slice(0,10);
 let previous=null;try{previous=await currentSchedule(env,fallback,previousDay);}catch{}
 if(previous){const end=previous.baseEpoch+Math.max(0,...Object.values(previous.trips).map(t=>t.b))+1800;if(now<end)return previous;}
 return currentSchedule(env,fallback,today);
}
