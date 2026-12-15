const fpFIRST='2026-11-07',fpLAST='2026-12-31',fpTypes=['BEV','FILOBUS','HYDROGEN','DIESEL'];
function fpDayOK(d){return typeof d==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d+'T12:00:00Z'))&&new Date(d+'T12:00:00Z').toISOString().slice(0,10)===d&&d>=fpFIRST&&d<=fpLAST&&d<new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());}
export function validateFleetPeaks(v){
 const count=c=>c&&fpTypes.every(k=>Number.isInteger(c[k])&&c[k]>=0&&c[k]<=1000)&&c.total===fpTypes.reduce((s,k)=>s+c[k],0);
 const peak=p=>p===null||count(p)&&Number.isFinite(p.at)&&p.at>=v.serviceStart-120&&p.at<=v.serviceEnd+120&&Number.isFinite(p.feedAt)&&typeof p.file==='string'&&p.file.length<300&&/^[a-f0-9]{64}$/.test(p.sha256);
 if(v?.schemaVersion!==1||!fpDayOK(v.day)||!Number.isFinite(v.generatedAt)||v.generatedAt>Date.now()/1000+120||!Number.isFinite(v.serviceStart)||!Number.isFinite(v.serviceEnd)||v.serviceEnd<v.serviceStart||v.serviceEnd-v.serviceStart>72*3600||!count(v.unique)||!peak(v.peak)||!Array.isArray(v.hours)||v.hours.length<1||v.hours.length>72||!v.quality)throw Error('Invalid peaks');
 const bounded=(small,big)=>['total',...fpTypes].every(k=>small[k]<=big[k]);
 const ordered=[...v.hours].sort((a,b)=>a.from-b.from),seen=new Set();let edge=v.serviceStart,max=null;
 for(const h of ordered){
  if(!Number.isInteger(h.hour)||h.hour<0||h.hour>72||seen.has(h.hour)||!count(h.unique)||!peak(h.peak)||!Number.isFinite(h.from)||!Number.isFinite(h.to)||h.to<h.from||h.from!==edge||h.to>v.serviceEnd||!bounded(h.unique,v.unique)||h.peak&&(!bounded(h.peak,h.unique)||h.peak.at<h.from-120||h.peak.at>h.to+120))throw Error('Invalid hour');
  if(seen.size&&h.hour!==ordered[seen.size-1].hour+1)throw Error('Invalid hour sequence');
  seen.add(h.hour);edge=h.to;if(h.peak&&(max===null||h.peak.total>max))max=h.peak.total;
 }
 if(edge!==v.serviceEnd||(v.peak?.total??null)!==max||v.peak&&!bounded(v.peak,v.unique))throw Error('Inconsistent peaks');
 return v;
}
// Read already published service-day observations; never enqueue archive jobs.
export function fleetMorningSummary(day,fleet){
 const from=Date.parse(day+'T00:00:00+01:00')/1000,to=Date.parse(day+'T09:00:00+01:00')/1000;
 const quality=fleet?.qualityByDay?.find(q=>q.serviceDate===day);
 if(fleet?.status!=='complete'||!quality)return {status:'unavailable',message:'Dettaglio matricole della giornata non ancora disponibile.'};
 const found=new Map();
 for(const v of fleet.vehicles??[]){
  const label=String(v.label??'').trim().toUpperCase(),data=v.days?.[day],stays=v.staysByDay?.[day]??data?.stays??[];
  if(!/^(?:E\d+|H\d+|\d+)$/.test(label)||!data)continue;
  const firsts=[data.first,...stays.map(x=>x.first)].filter(t=>Number.isFinite(t)&&t>=from&&t<=to);
  if(!firsts.length)continue;
  const first=Math.min(...firsts),type=label.startsWith('E')?'BEV':label.startsWith('H')||label.startsWith('9')?'HYDROGEN':label.startsWith('7')?'FILOBUS':'DIESEL';
  const old=found.get(label);if(!old||first<old.first)found.set(label,{label,type,first});
 }
 const vehicles=[...found.values()].sort((a,b)=>a.first-b.first||a.label.localeCompare(b.label,'it',{numeric:true})),counts={total:vehicles.length,...Object.fromEntries(fpTypes.map(t=>[t,vehicles.filter(v=>v.type===t).length]))};
 return {status:'ready',from,to,counts,vehicles,generatedAt:fleet.generatedAt,source:'Prime osservazioni GPS nel consuntivo della giornata di servizio',quality,method:'Matricole distinte osservate fino alle 09:00 incluse, ora di Roma; prima osservazione disponibile, non orario certificato di uscita dal deposito. Le notturne assegnate al servizio precedente restano escluse.'};
}
export async function fleetPeaksApi(request,env){
 const reply=(v,s=200)=>Response.json(v,{status:s,headers:{'Cache-Control':'no-store'}});if(!env?.BUCKET)return reply({error:'Archivio non disponibile'},503);
 if(request.method==='POST'){const raw=await request.text();if(raw.length>200000)return reply({error:'Troppo grande'},413);let v;try{v=validateFleetPeaks(JSON.parse(raw));}catch{return reply({error:'Risultato non valido'},400);}await env.BUCKET.put('fleet-peaks/'+v.day+'.json',raw);return reply({stored:v.day});}
 if(request.method!=='GET')return reply({error:'Metodo non consentito'},405);
 const day=new URL(request.url).searchParams.get('day');if(day){if(!fpDayOK(day))return reply({error:'Scegli una giornata conclusa dal 7 novembre al 31 dicembre.'},400);const o=await env.BUCKET.get('fleet-peaks/'+day+'.json');return o?reply(await o.json()):reply({day,status:'pending',message:'Giornata in elaborazione separata: nessuno zero sostituisce dati mancanti.'});}
 const fleetObject=await env.BUCKET.get('fleet-mission/latest.json'),fleet=fleetObject?await fleetObject.json():null;
 const list=await env.BUCKET.list({prefix:'fleet-peaks/',limit:60}),rows=[];for(const item of list.objects){const obj=await env.BUCKET.get(item.key);if(!obj)continue;const v=await obj.json();rows.push({day:v.day,peak:v.peak,unique:v.unique,morning:fleetMorningSummary(v.day,fleet),partial:v.partial,quality:v.quality,generatedAt:v.generatedAt});}return reply({days:rows.sort((a,b)=>b.day.localeCompare(a.day))});
}
