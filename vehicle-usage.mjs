import {romeDay} from './backend.mjs';
const vuReply=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}});
const vuRead=async(b,k)=>{const o=await b.get(k);return o?o.json():null;};
const vuDay=d=>/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d+'T12:00:00Z'))&&new Date(d+'T12:00:00Z').toISOString().slice(0,10)===d;
export function vehicleUsageTotals(stays){return {seconds:stays.reduce((n,s)=>n+s.seconds,0),km:stays.reduce((n,s)=>n+s.km,0),lines:[...new Set(stays.map(s=>s.line))],first:stays.length?Math.min(...stays.map(s=>s.first)):null,last:stays.length?Math.max(...stays.map(s=>s.last)):null};}
export async function vehicleUsageApi(request,env){
 if(request.method!=='GET')return vuReply({error:'Metodo non consentito'},405);
 const u=new URL(request.url),label=(u.searchParams.get('label')||'').trim().toUpperCase(),day=u.searchParams.get('day')||romeDay(),now=Date.now()/1000;
 if(!/^(E\d{1,8}|\d{1,8})$/.test(label))return vuReply({error:'Inserisci la matricola esatta, compresa la E se presente (es. E139 o 538).'},400);
 if(!vuDay(day)||day<'2026-11-07'||day>'2026-12-31'||day>romeDay())return vuReply({error:'Scegli una giornata dal 7 novembre a oggi, entro il 31 dicembre 2026.'},400);
 const b=env?.BUCKET;if(!b)return vuReply({error:'Archivio non disponibile'},503);
 const today=day===romeDay(),resultKey='vehicle-usage/v1/results/'+day+'.json';
 if(!today){
  const fleet=await vuRead(b,'fleet-mission/latest.json'),quality=fleet?.qualityByDay?.find(q=>q.serviceDate===day);
  if(fleet?.status==='complete'&&quality){
   const vehicle=fleet.vehicles.find(v=>v.label.toUpperCase()===label),data=vehicle?.days?.[day],stays=vehicle?.staysByDay?.[day]||data?.stays||[];
   return vuReply({day,label,today:false,status:'ready',complete:true,readerAvailable:true,source:'Consuntivo flotta già pubblicato',generatedAt:Date.parse(fleet.generatedAt)/1000,asOf:quality.lastRequest??null,quality,stays,vehicle:data?{label:vehicle.label,samples:data.samples,...vehicleUsageTotals(stays),longGaps:data.longGaps??0}:null,refreshing:false,method:'Somma GPS geodetica per segmenti della stessa corsa e matricola, intervallo massimo 90 s e velocità massima 100 km/h. Tempo osservabile: somma dei soli intervalli utilizzabili. Le permanenze consecutive sulla stessa linea possono contenere lacune; non sono turni macchina certificati. Nessuna distanza aggiunta ai cambi corsa o attraverso lacune.'});
  }
 }
 const value=await vuRead(b,resultKey),heartbeat=await vuRead(b,'vehicle-usage/v1/reader.json'),failure=await vuRead(b,'vehicle-usage/v1/failure/'+day+'.json');
 const failed=failure&&failure.generatedAt>(value?.generatedAt||0),readerAvailable=!!heartbeat&&now-heartbeat.at<150;
 const stale=(!value||!value.complete&&now-value.generatedAt>120)&&(!failed||now-failure.generatedAt>120);
 if(stale){const key='vehicle-usage/v1/jobs/'+day+'.json';if(!await vuRead(b,key)){const jobs=await b.list({prefix:'vehicle-usage/v1/jobs/',limit:13});if(jobs.objects.length>=12)return vuReply({error:'Altre giornate sono in elaborazione. Riprova fra poco.'},429);await b.put(key,JSON.stringify({day,requestedAt:now}));}}
 const vehicle=value?.vehicles?.find(v=>v.label.toUpperCase()===label)||null,stays=vehicle?.stays||[];
 return vuReply({day,label,today,status:failed?'error':value?.status||'queued',complete:!!value?.complete,readerAvailable,source:'Lettura GPS dell’archivio della giornata',generatedAt:value?.generatedAt??null,asOf:value?.quality?.lastRequest??null,quality:value?.quality??null,progress:value?.progress??null,stays,vehicle:vehicle?{...vehicle,...vehicleUsageTotals(stays)}:null,refreshing:stale,error:failed?failure.error:null,method:'Segmenti geodetici GPS della stessa corsa e matricola, massimo 90 s e 100 km/h; timestamp del mezzo fresco entro 120 s. Data di servizio esplicita oppure inferita solo se univoca tra i programmi adiacenti. Tempo osservabile = somma dei soli intervalli validi, inclusi quelli a mezzo fermo. Le finestre prima–ultima osservazione possono contenere soste e lacune: non sono ore di guida o turni macchina. Corse elencate = osservate, non corse concluse.'});
}
export async function vehicleUsageWorkApi(request,env){
 const b=env?.BUCKET;if(!b)return vuReply({error:'Archivio non disponibile'},503);
 if(request.method==='GET'){await b.put('vehicle-usage/v1/reader.json',JSON.stringify({at:Date.now()/1000}));const list=await b.list({prefix:'vehicle-usage/v1/jobs/',limit:12}),jobs=(await Promise.all(list.objects.map(o=>vuRead(b,o.key)))).filter(Boolean);return vuReply({jobs:jobs.sort((a,b)=>a.requestedAt-b.requestedAt).slice(0,1)});}
 if(request.method!=='POST')return vuReply({error:'Metodo non consentito'},405);const raw=await request.text();if(raw.length>6000000)return vuReply({error:'Risultato troppo grande'},413);let v;try{v=JSON.parse(raw);}catch{return vuReply({error:'JSON non valido'},400);}
 if(v.schema!==1||!vuDay(v.day)||v.day<'2026-11-07'||v.day>'2026-12-31'||v.day>romeDay()||!['ready','processing','error'].includes(v.status)||!Number.isFinite(v.generatedAt)||Math.abs(Date.now()/1000-v.generatedAt)>300||!Array.isArray(v.vehicles)||v.vehicles.length>1000)return vuReply({error:'Risultato non valido'},400);
 if(!await vuRead(b,'vehicle-usage/v1/jobs/'+v.day+'.json'))return vuReply({error:'Giornata non richiesta'},409);
 if(!v.vehicles.every(x=>typeof x.label==='string'&&/^(E\d{1,8}|\d{1,8})$/i.test(x.label)&&Array.isArray(x.stays)&&x.stays.length<=2000&&x.stays.every(s=>typeof s.line==='string'&&s.line.length<=80&&[s.first,s.last,s.seconds,s.km].every(Number.isFinite)&&s.last>=s.first&&s.seconds>=0&&s.seconds<=s.last-s.first+1&&s.km>=0)))return vuReply({error:'Osservazioni non valide'},400);
 const key='vehicle-usage/v1/results/'+v.day+'.json',old=await vuRead(b,key);if(old?.generatedAt>v.generatedAt)return vuReply({status:'older_result_ignored'});
 await b.put(v.status==='error'?'vehicle-usage/v1/failure/'+v.day+'.json':key,raw);await b.put('vehicle-usage/v1/reader.json',JSON.stringify({at:Date.now()/1000}));if(v.status!=='processing')await b.delete('vehicle-usage/v1/jobs/'+v.day+'.json');return vuReply({status:'stored'});
}
