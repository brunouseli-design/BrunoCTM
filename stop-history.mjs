import {currentSchedule,romeDay} from './backend.mjs';
const shFIRST='2026-11-07',shLAST='2026-12-31';
const shreply=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}});
const shread=async(b,k)=>{const o=await b.get(k);return o?o.json():null;};
const shvalidDate=d=>/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d+'T12:00:00Z'))&&new Date(d+'T12:00:00Z').toISOString().slice(0,10)===d;
export function stopHistoryPlan(s,stop,now){
 const rows=[];for(const [trip,t]of Object.entries(s.trips??{}))for(let i=0;i<t.s.length;i++){const z=t.s[i];if(z[1]!==stop)continue;const planned=s.baseEpoch+(i===0?(z[3]??z[2]):(z[2]??z[3]));if(!Number.isFinite(planned)||planned>now)continue;rows.push({trip,seq:z[0],line:t.r,direction:String(t.direction??''),destination:t.destination||s.stops?.[t.s.at(-1)[1]]?.name||'',planned});}return rows.sort((a,b)=>a.planned-b.planned||a.trip.localeCompare(b.trip));
}
export function validateStopHistory(v,day,stop,now=Date.now()/1000){
 if(!v||v.day!==day||v.stop!==stop||!['ready','processing','error'].includes(v.status)||!Number.isFinite(v.generatedAt)||v.generatedAt>now+60||!Array.isArray(v.rows)||v.rows.length>10000||v.asOf!=null&&(!Number.isFinite(v.asOf)||v.asOf>now+60))return false;
 return v.rows.every(r=>typeof r.trip==='string'&&r.trip.length<=160&&Number.isInteger(r.seq)&&typeof r.label==='string'&&r.label.length<=100&&Number.isFinite(r.at)&&r.at<=now+60&&Number.isFinite(r.distance)&&r.distance>=0&&r.distance<=80&&['gps_near_stop','gps_segment_crossing'].includes(r.basis));
}
export async function stopHistoryApi(request,env,fallback){
 if(request.method!=='GET')return shreply({error:'Metodo non consentito'},405);
 if(!env?.BUCKET)return shreply({error:'Archivio non disponibile'},503);
 const u=new URL(request.url),today=romeDay(),day=u.searchParams.get('day')||today,stop=u.searchParams.get('stop')||'';
 if(!shvalidDate(day)||day<shFIRST||day>shLAST||day>today||stop.length>120||stop&&!/^[\w.-]+$/.test(stop))return shreply({error:'Scegliere una giornata disponibile, dal 7 novembre a oggi, entro il 31 dicembre.'},400);
 try{
 const s=await currentSchedule(env,fallback,day),now=Date.now()/1000;
 if(!stop){const byStop=new Map();for(const t of Object.values(s.trips??{}))for(const z of t.s){const c=s.stops?.[z[1]];if(!c)continue;if(!byStop.has(z[1]))byStop.set(z[1],{id:z[1],name:c.name,lines:new Set()});byStop.get(z[1]).lines.add(t.r);}return shreply({day,today,firstDay:shFIRST,lastDay:shLAST,stops:[...byStop.values()].map(x=>({...x,lines:[...x.lines].sort()})).sort((a,b)=>a.name.localeCompare(b.name,'it')||a.id.localeCompare(b.id))});}
 if(!s.stops?.[stop]||!Object.values(s.trips).some(t=>t.s.some(z=>z[1]===stop)))return shreply({error:'Fermata assente dal programma della giornata'},404);
 const id=day+'/'+stop,key='stop-history/results/'+id+'.json';const value=await shread(env.BUCKET,key),jobKey='stop-history/jobs/'+id+'.json';
 const stale=!value||value.status!=='ready'||!value.complete&&now-value.generatedAt>120;
 if(stale){const job=await shread(env.BUCKET,jobKey);if(!job||now-job.requestedAt>180){const pending=await env.BUCKET.list({prefix:'stop-history/jobs/',limit:21});if(pending.objects.length>=20&&!job)return shreply({error:'Sono già in attesa altre ricerche. Riprovare fra poco.'},429);await env.BUCKET.put(jobKey,JSON.stringify({day,stop,requestedAt:now}));}}
 const heartbeat=await shread(env.BUCKET,'stop-history/reader.json');const readerAvailable=!!heartbeat&&now-heartbeat.at<120;
 const rows=stopHistoryPlan(s,stop,now),allowed=new Set(rows.map(r=>r.trip+'|'+r.seq));
 // A strongly early GPS can precede its planned time; include that visit as observed.
 const allPlan=stopHistoryPlan(s,stop,Infinity),plans=new Map(allPlan.map(r=>[r.trip+'|'+r.seq,r]));
 const observations=(value?.rows??[]).filter(r=>r.at<=now&&plans.has(r.trip+'|'+r.seq));
 for(const r of observations){const k=r.trip+'|'+r.seq;if(!allowed.has(k)){rows.push(plans.get(k));allowed.add(k);}}
 const grouped=new Map();for(const r of observations){const k=r.trip+'|'+r.seq;if(!grouped.has(k))grouped.set(k,[]);grouped.get(k).push(r);}
 return shreply({readerAvailable,day,stop,stopName:s.stops[stop].name,now,status:value?.status||'queued',generatedAt:value?.generatedAt??null,asOf:value?.asOf??null,complete:!!value?.complete,refreshing:stale,progress:value?.progress??null,quality:value?.quality??null,error:value?.status==='error'?'Lettura archivio non disponibile; riprovare.':null,rows:rows.sort((a,b)=>a.planned-b.planned).map(r=>({...r,observations:grouped.get(r.trip+'|'+r.seq)||[]})),limitation:'Riscontri GPS, non passaggi certificati né apertura porte. Gli orari senza riscontro restano solo programmati. Le assenze possono dipendere da lacune o GPS non utilizzabili. Giornata di servizio: incluse le notturne oltre mezzanotte; oggi limitata al momento della consultazione.'});
 }catch{return shreply({error:'Programma congelato della giornata non disponibile. Nessun dato di un altro giorno sostituito.'},503);}
}
export async function stopHistoryWorkApi(request,env){
 const b=env?.BUCKET;if(!b)return shreply({error:'Archivio non disponibile'},503);
 if(request.method==='GET'){await b.put('stop-history/reader.json',JSON.stringify({at:Date.now()/1000}));const list=await b.list({prefix:'stop-history/jobs/',limit:20});const jobs=await Promise.all(list.objects.map(o=>shread(b,o.key)));return shreply({jobs:jobs.filter(Boolean).sort((a,b)=>a.requestedAt-b.requestedAt).slice(0,1)});}
 if(request.method!=='POST')return shreply({error:'Metodo non consentito'},405);
 const raw=await request.text();if(raw.length>2500000)return shreply({error:'Payload troppo grande'},413);let v;try{v=JSON.parse(raw);}catch{return shreply({error:'JSON non valido'},400);}
 const {day,stop}=v;if(!shvalidDate(day)||day<shFIRST||day>shLAST||day>romeDay()||typeof stop!=='string'||!/^[\w.-]{1,120}$/.test(stop)||!validateStopHistory(v,day,stop))return shreply({error:'Risultato non valido'},400);
 const job=await shread(b,'stop-history/jobs/'+day+'/'+stop+'.json');if(!job)return shreply({error:'Ricerca non richiesta'},409);
 await b.put('stop-history/reader.json',JSON.stringify({at:Date.now()/1000}));
 await b.put('stop-history/results/'+day+'/'+stop+'.json',raw,{httpMetadata:{contentType:'application/json'}});
 if(v.status!=='processing')await b.delete('stop-history/jobs/'+day+'/'+stop+'.json');return shreply({status:'stored'});
}
