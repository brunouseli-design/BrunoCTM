export function validateHeadways(v,now=Date.now()/1000){
 if(!v||v.schemaVersion!==1||!Number.isFinite(v.generatedAt)||v.generatedAt>now+60||!Number.isFinite(v.asOf)||v.asOf>v.generatedAt+60||v.windowEnd!==v.asOf||v.windowStart!==v.windowEnd-3600||v.lastPositionAt!=null&&(!Number.isFinite(v.lastPositionAt)||v.lastPositionAt>v.generatedAt+60)||!Number.isFinite(v.coverageSeconds)||v.coverageSeconds<0||v.coverageSeconds>3600||!v.catalog||Array.isArray(v.catalog)||Object.keys(v.catalog).length>200||!v.results||Array.isArray(v.results)||Object.keys(v.results).length>30000)return false;
 for(const [r,stops] of Object.entries(v.catalog))if(!r||r.length>80||!Array.isArray(stops)||stops.length>2000||stops.some(s=>typeof s.id!=='string'||s.id.length>120||typeof s.name!=='string'||s.name.length>500))return false;
 for(const [key,groups] of Object.entries(v.results)){if(!Array.isArray(groups)||groups.length>40||key.length>250)return false;for(const g of groups){if(typeof g.direction!=='string'||typeof g.destination!=='string'||g.destination.length>500||!Number.isInteger(g.passages)||g.passages<1||g.passages>500||!Number.isInteger(g.intervals)||g.intervals<0||g.intervals>=g.passages||g.meanSeconds!==null&&(!Number.isFinite(g.meanSeconds)||g.meanSeconds<0||g.meanSeconds>3600)||g.intervals===0&&g.meanSeconds!==null||!Number.isFinite(g.first)||!Number.isFinite(g.last)||g.first<v.windowStart||g.last>v.windowEnd||g.first>g.last)return false;}}
 return true;
}
export async function headwaysApi(request,env){
 if(!env?.BUCKET)return Response.json({error:'Dati non disponibili'},{status:503});
 if(request.method==='POST'){const raw=await request.text();if(raw.length>4*1024*1024)return new Response('Too large',{status:413});let v;try{v=JSON.parse(raw);}catch{return new Response('Invalid JSON',{status:400});}if(!validateHeadways(v))return new Response('Invalid headways',{status:400});await env.BUCKET.put('headways/latest.json',raw,{httpMetadata:{contentType:'application/json'}});return Response.json({status:'stored',asOf:v.asOf});}
 if(request.method!=='GET')return new Response('Method not allowed',{status:405});const obj=await env.BUCKET.get('headways/latest.json');if(!obj)return Response.json({status:'warming_up',catalog:{},results:{}},{headers:{'Cache-Control':'no-store'}});const value=await new Response(obj.body).json();if(!Number.isFinite(value.windowStart)||!Number.isFinite(value.windowEnd))return Response.json(value,{headers:{'Cache-Control':'no-store'}});return Response.json(await withScheduledHeadways(value,env),{headers:{'Cache-Control':'no-store'}});
}

export function scheduledHeadways(value,schedules){
 const start=value.windowStart,end=value.windowEnd,gaps=value.coverageGaps??[],planned={};
 for(const schedule of schedules){for(const t of Object.values(schedule.trips??{})){
  const destination=t.destination||schedule.stops?.[t.s.at(-1)?.[1]]?.name||'',direction=String(t.direction??'');
  for(let i=0;i<t.s.length;i++){const stop=t.s[i],seconds=i===0?(stop[3]??stop[2]):(stop[2]??stop[3]);if(!Number.isFinite(seconds))continue;const at=schedule.baseEpoch+seconds;if(at<start||at>end)continue;const key=t.r+'|'+stop[1],group=direction+'|'+destination;const g=(planned[key]??={})[group]??={direction,destination,times:[]};g.times.push(at);}
 }}
 const results={};for(const key of new Set([...Object.keys(value.results??{}),...Object.keys(planned)])){
  const observed=value.results?.[key]??[],byGroup=planned[key]??{};const labels=new Map();for(const g of observed){const label=g.direction+'|'+g.destination;labels.set(label,(labels.get(label)||0)+1);}
  const groups=observed.map(g=>({...g}));for(const [label,g]of Object.entries(byGroup))if(!labels.has(label))groups.push({direction:g.direction,destination:g.destination,passages:0,intervals:0,excludedIntervals:0,meanSeconds:null,first:null,last:null});
  for(const g of groups){const label=g.direction+'|'+g.destination,p=byGroup[label];g.planned=null;g.plannedReason=schedules.length?'Meno di due passaggi programmati confrontabili':'Statico della finestra non disponibile';if(labels.get(label)>1){g.plannedReason='Abbinamento della destinazione non univoco';continue;}const times=(p?.times??[]).sort((a,b)=>a-b),intervals=[];let excluded=0;for(let i=1;i<times.length;i++){const a=times[i-1],b=times[i];if(gaps.some(([x,y])=>a<y&&b>x))excluded++;else intervals.push(b-a);}g.planned={passages:times.length,intervals:intervals.length,excludedIntervals:excluded,meanSeconds:intervals.length?Math.round(intervals.reduce((a,b)=>a+b,0)/intervals.length*10)/10:null};}
  results[key]=groups;
 }
 return {...value,results,plannedSources:schedules.map(s=>({serviceDate:s.date,sha256:s.provenance?.sha256??null})),plannedPerimeter:'Stessa finestra di 60 minuti e medesime lacune GPS escluse. Prima fermata: partenza programmata; altre fermate: arrivo programmato.'};
}
const headwayScheduleCache=new Map();
export async function withScheduledHeadways(value,env){
 const day=e=>new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(e*1000));const dates=[...new Set([day(value.windowStart),day(value.windowEnd),day(value.windowStart-86400)])],schedules=[];
 for(const date of dates){let schedule=headwayScheduleCache.get(date);if(!schedule){const obj=await env.BUCKET.get('schedule/'+date+'.json');if(obj){schedule=await new Response(obj.body).json();headwayScheduleCache.set(date,schedule);if(headwayScheduleCache.size>3)headwayScheduleCache.delete(headwayScheduleCache.keys().next().value);}}if(schedule)schedules.push(schedule);}
 return scheduledHeadways(value,schedules);
}
