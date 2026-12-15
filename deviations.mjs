import {currentSchedule,romeDay,passageFeedStates,resolveTrip} from './backend.mjs';
const deviationFirst='2026-11-07',deviationLast='2026-12-31';
const deviationValidDay=d=>/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d+'T12:00:00Z'))&&new Date(d+'T12:00:00Z').toISOString().slice(0,10)===d;
const deviationRead=async(b,k)=>{const o=await b.get(k);return o?o.json():null;};
const deviationReply=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}});
export async function deviationsApi(request,env,fallback){
 if(request.method!=='GET')return deviationReply({error:'Metodo non consentito'},405);
 const u=new URL(request.url),day=u.searchParams.get('day')||romeDay(),now=Date.now()/1000;
 if(!deviationValidDay(day)||day<deviationFirst||day>deviationLast||day>romeDay(now*1000))return deviationReply({error:'Scegliere una giornata dal 7 novembre a oggi, entro il 31 dicembre 2026.'},400);
 if(!env?.BUCKET)return deviationReply({error:'Archivio non disponibile.'},503);
 try{
  const schedule=await currentSchedule(env,fallback,day),b=env.BUCKET;
  const value=await deviationRead(b,'deviations/v1/results/'+day+'.json'),heartbeat=await deviationRead(b,'deviations/v1/reader.json');
  const readerAvailable=!!heartbeat&&now-heartbeat.at<150;
  const failure=await deviationRead(b,'deviations/v1/failure/'+day+'.json'),failed=failure&&failure.generatedAt>(value?.generatedAt||0);
  const stale=(!value||value.status==='error'||!value.complete&&now-value.generatedAt>120)&&(!failed||now-failure.generatedAt>120);
  if(stale){const key='deviations/v1/jobs/'+day+'.json',old=await deviationRead(b,key);if(!old){const pending=await b.list({prefix:'deviations/v1/jobs/',limit:13});if(pending.objects.length>=12)return deviationReply({error:'Altre giornate sono in analisi. Riprova fra poco.'},429);await b.put(key,JSON.stringify({day,requestedAt:now}));}}
  const sha=schedule.provenance?.sha256;
  if(value&&sha&&value.staticSha256&&sha!==value.staticSha256)return deviationReply({error:'Lo statico del risultato non coincide con quello congelato della giornata. Analisi sospesa.'},503);
  return deviationReply({day,today:day===romeDay(now*1000),generatedAt:value?.generatedAt||null,readerAvailable,status:failed?'error':value?.status||'queued',refreshing:stale,complete:!!value?.complete,events:value?.events||[],ordinaryShapes:value?.ordinaryShapes||{},quality:value?.quality||null,progress:value?.progress||null,method:value?.method||null,lineCoverage:value?.lineCoverage||[],error:failed?failure.error:value?.error||null,collectionEnd:value?.collectionEnd||null,staticSha256:value?.staticSha256||null});
 }catch(e){return deviationReply({error:e.code==='SCHEDULE_UNAVAILABLE'?'Statico congelato della giornata non disponibile: analisi sospesa.':String(e.message)},503);}
}
export async function deviationWorkApi(request,env){
 const b=env?.BUCKET;if(!b)return deviationReply({error:'Archivio non disponibile'},503);
 if(request.method==='GET'){
  await b.put('deviations/v1/reader.json',JSON.stringify({at:Date.now()/1000}));
  const pending=await b.list({prefix:'deviations/v1/jobs/',limit:12}),jobs=(await Promise.all(pending.objects.map(o=>deviationRead(b,o.key)))).filter(Boolean);
  return deviationReply({jobs:jobs.sort((a,b)=>a.requestedAt-b.requestedAt).slice(0,1)});
 }
 if(request.method!=='POST')return deviationReply({error:'Metodo non consentito'},405);
 const raw=await request.text();if(raw.length>12000000)return deviationReply({error:'Risultato troppo grande'},413);let v;try{v=JSON.parse(raw);}catch{return deviationReply({error:'JSON non valido'},400);}
 if(v.schema!==1||!deviationValidDay(v.day)||v.day<deviationFirst||v.day>deviationLast||v.day>romeDay()||!['processing','ready','error'].includes(v.status)||!Number.isFinite(v.generatedAt)||Math.abs(Date.now()/1000-v.generatedAt)>300||!Array.isArray(v.events)||v.events.length>500||!v.ordinaryShapes||typeof v.ordinaryShapes!=='object')return deviationReply({error:'Risultato non valido'},400);
 const job=await deviationRead(b,'deviations/v1/jobs/'+v.day+'.json');if(!job)return deviationReply({error:'Analisi non richiesta'},409);
 if(!v.events.every(e=>typeof e.id==='string'&&typeof e.line==='string'&&typeof e.trip==='string'&&typeof e.label==='string'&&['observed_departure_return','persistent_offroute'].includes(e.classification)&&Number.isFinite(e.start)&&Number.isFinite(e.end)&&e.end>=e.start&&Array.isArray(e.points)&&e.points.length>=3&&e.points.length<=122&&e.points.every(p=>Number.isFinite(p.at)&&Number.isFinite(p.lat)&&Number.isFinite(p.lon)&&p.lat>=38&&p.lat<=41&&p.lon>=7&&p.lon<=11)))return deviationReply({error:'Evidenze non valide'},400);
 const key='deviations/v1/results/'+v.day+'.json',old=await deviationRead(b,key);
 if(old&&old.generatedAt>v.generatedAt)return deviationReply({status:'older_result_ignored'});
 if(v.status!=='error')await b.put(key,raw,{httpMetadata:{contentType:'application/json'}});
 else await b.put('deviations/v1/failure/'+v.day+'.json',raw);
 await b.put('deviations/v1/reader.json',JSON.stringify({at:Date.now()/1000}));
 if(v.status!=='processing')await b.delete('deviations/v1/jobs/'+v.day+'.json');return deviationReply({status:'stored'});
}
