import {currentSchedule,romeDay} from './backend.mjs';
import {loadStreetMap} from './map-location.mjs';
const ahReply=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}});
const ahNorm=s=>String(s).toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9 ]/g,' ').replace(/\b(via|viale|piazza|largo|corso|vico|vicolo|v|pza)\b/g,' ').replace(/\s+/g,' ').trim();
const ahDist=(a,b)=>Math.hypot((a.lat-b.lat)*111195,(a.lon-b.lon)*86140);
const ahRead=async(b,k)=>{const o=await b.get(k);return o?o.json():null;};
export function addressCandidates(map,query,stops={}){
 const cleaned=query.trim().replace(/,?\s*(?:Cagliari|Quartu Sant.?Elena|Quartucciu|Selargius|Monserrato)(?:\s+\d{5})?\s*$/i,''),parts=cleaned.split(/\s+(?:angolo|incrocio(?:\s+con)?)\s+/i),number=parts.length===1?cleaned.match(/(?:,?\s+)(\d+[a-z]?(?:[/-]\w+)?)\s*$/i):null;
 const street=number?cleaned.slice(0,number.index):parts[0],term=ahNorm(street),words=term.split(' ').filter(Boolean),matches=name=>words.length&&words.every(w=>ahNorm(name).split(' ').includes(w)),out=[];
 const add=(p,label,kind)=>{if(!Number.isFinite(p[0])||!Number.isFinite(p[1])||p[0]<39.17||p[0]>39.33||p[1]<8.95||p[1]>9.35||out.some(x=>(x.label===label||kind==='junction')&&ahDist(x,{lat:p[0],lon:p[1]})<15))return;const nearest=Object.entries(stops).map(([id,s])=>({id,...s,d:ahDist({lat:p[0],lon:p[1]},s)})).sort((a,b)=>a.d-b.d)[0];out.push({lat:p[0],lon:p[1],label,kind,reference:nearest&&nearest.d<800?'Vicino a '+nearest.name+' ('+Math.round(nearest.d)+' m)':'Coordinate '+p[0].toFixed(5)+', '+p[1].toFixed(5)});};
 if(parts.length===2){const other=ahNorm(parts[1]).split(' ');for(const j of map.junctions??[])if(j.names.some(matches)&&j.names.some(n=>other.length&&other.every(w=>ahNorm(n).split(' ').includes(w))))add(j.p,j.names.join(' / '),'junction');
 // Some named streets end on an unnamed junction link. Preserve the distinction
 // between a shared-node intersection and a nearby road entrance; never invent a civic.
 {
  const other=ahNorm(parts[1]).split(' ').filter(Boolean),isRoad=(name,q)=>!/^via\b/i.test(q.trim())||!/^vico(?:lo)?\b/i.test(name);
  const first=(map.roads??[]).filter(r=>matches(r.name)&&isRoad(r.name,parts[0]));
  const second=(map.roads??[]).filter(r=>other.length&&other.every(w=>ahNorm(r.name).split(' ').includes(w))&&isRoad(r.name,parts[1]));
  const nearby=[];
  const project=(p,a,b)=>{const dx=(b[1]-a[1])*86140,dy=(b[0]-a[0])*111195,x=(p[1]-a[1])*86140,y=(p[0]-a[0])*111195,f=Math.max(0,Math.min(1,(x*dx+y*dy)/(dx*dx+dy*dy||1)));return {p:[a[0]+f*(b[0]-a[0]),a[1]+f*(b[1]-a[1])],d:Math.hypot(x-f*dx,y-f*dy)};};
  for(const a of first)for(const b of second){
   for(const [end,road] of [[a.points[0],b],[a.points.at(-1),b],[b.points[0],a],[b.points.at(-1),a]])for(let i=1;i<road.points.length;i++){
    const z=project(end,road.points[i-1],road.points[i]);if(z.d>15||out.some(c=>ahDist(c,{lat:z.p[0],lon:z.p[1]})<30))continue;
    nearby.push({p:z.p,d:z.d,label:a.name+' / '+b.name});
   }
  }
  for(const z of nearby.sort((a,b)=>a.d-b.d))if(!out.some(c=>ahDist(c,{lat:z.p[0],lon:z.p[1]})<30))add(z.p,z.label+' · imbocco (posizione approssimata)','near_junction');
 }
}
 else if(number){for(const [name,houses] of Object.entries(map.houses??{}))if(matches(name))for(const p of houses)if(ahNorm(p[2])===ahNorm(number[1]))add(p,name+' '+p[2],'house');}
 else{
  const names=[...new Set((map.roads??[]).map(r=>r.name).filter(matches))];
  for(const name of names.slice(0,8)){
   const road=(map.roads??[]).filter(r=>r.name===name);
   for(const [id,s] of Object.entries(stops))if(matches(s.name.split('(')[0])&&road.some(r=>r.points.some(p=>ahDist(s,{lat:p[0],lon:p[1]})<=90)))add([s.lat,s.lon],name+' · presso fermata '+s.name+' ('+id+')','stop_reference');
  }
 }
 return {candidates:out.slice(0,30),truncated:out.length>30,message:out.length?'Scegli il punto da usare per la ricerca. Sono possibili vie omonime in comuni diversi: verifica il riferimento vicino e le coordinate.':number?'Civico non presente nella cartografia disponibile. Prova un incrocio (es. via Dante angolo via Alghero) oppure la via senza civico per scegliere un riferimento.':'Nessun punto individuato. Specifica via e civico oppure un incrocio, nell’area CTM di Cagliari.'};
}
export function addressWindow(day,time,now=Date.now()/1000){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!/^([01]\d|2[0-3]):[0-5]\d$/.test(time))throw Error('Inserisci giorno e ora validi.');
 const date=new Date(day+'T12:00:00Z');if(!Number.isFinite(date.getTime())||date.toISOString().slice(0,10)!==day||day<'2026-11-07'||day>'2026-12-31'||day>romeDay(now*1000))throw Error('Giornata non disponibile: scegli dal 7 novembre a oggi, entro il 31 dicembre.');
 // Entire collection period is after the 2026 autumn clock change: Europe/Rome is UTC+1.
 const center=Date.parse(day+'T'+time+':00+01:00')/1000;if(center>now)throw Error('Scegli un orario già trascorso: questa ricerca consulta l’archivio GPS.');
 return {center,start:center-900,end:center+900,cutoff:Math.min(now,center+900)};
}
export async function addressHistoryApi(request,env,fallback){
 if(request.method!=='GET')return ahReply({error:'Metodo non consentito'},405);if(!env?.BUCKET)return ahReply({error:'Archivio non disponibile'},503);
 const u=new URL(request.url),query=(u.searchParams.get('address')||'').trim();if(query.length<3||query.length>200)return ahReply({error:'Inserisci un indirizzo tra 3 e 200 caratteri.'},400);
 const day=u.searchParams.get('day')||romeDay(),time=u.searchParams.get('time')||'';let window;try{window=addressWindow(day,time);}catch(e){return ahReply({error:e.message},400);}
 if(!u.searchParams.has('lat')){try{const map=await loadStreetMap(env);if(!map)return ahReply({error:'Cartografia indirizzi temporaneamente non disponibile.'},503);const s=await currentSchedule(env,fallback,day);return ahReply({day,time,address:query,mapDate:map.retrievedAt,attribution:map.attribution,...addressCandidates(map,query,s.stops)});}catch{return ahReply({error:'Cartografia o statico della giornata non disponibili.'},503);}}
 const lat=Number(u.searchParams.get('lat')),lon=Number(u.searchParams.get('lon'));if(!Number.isFinite(lat)||!Number.isFinite(lon)||lat<39.17||lat>39.33||lon<8.95||lon>9.35)return ahReply({error:'Punto fuori dall’area cartografica disponibile.'},400);
 const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode([day,time,lat.toFixed(6),lon.toFixed(6)].join('|'))),id=Array.from(new Uint8Array(digest)).map(n=>n.toString(16).padStart(2,'0')).join('').slice(0,32),key='address-history/jobs/'+id+'.json',now=Date.now()/1000;
 const value=await ahRead(env.BUCKET,'address-history/results/'+id+'.json');const stale=!value||value.status==='error'||value.cutoff<window.cutoff-120;
 if(stale){const job=await ahRead(env.BUCKET,key);if(!job){const pending=await env.BUCKET.list({prefix:'address-history/jobs/',limit:11});if(pending.objects.length>=10)return ahReply({error:'Altre ricerche sono in attesa. Riprova fra poco.'},429);await env.BUCKET.put(key,JSON.stringify({id,day,time,lat,lon,...window,requestedAt:now}));}}
 const heartbeat=await ahRead(env.BUCKET,'address-history/reader.json'),readerAvailable=!!heartbeat&&now-heartbeat.at<120;
 return ahReply({id,day,time,address:query,lat,lon,...window,readerAvailable,status:value?.status||'queued',refreshing:stale,rows:value?.rows??[],quality:value?.quality??null,analyzedUntil:value?.cutoff??null,progress:value?.progress??null,generatedAt:value?.generatedAt??null,error:value?.status==='error'?'Lettura dell’archivio non riuscita. Riprovare.':null,limitation:'Ricerca entro 40 m dal punto scelto, nei 15 minuti prima e dopo l’ora indicata (Europe/Rome, data civile). Oggi fino al momento della lettura. Un campione vicino o un’interpolazione tra GPS non certificano il transito esatto sulla stessa strada, sosta o apertura porte. Le strade parallele possono creare ambiguità. Nessun riscontro non significa assenza di servizio.'});
}
export async function addressHistoryWorkApi(request,env){
 const b=env?.BUCKET;if(!b)return ahReply({error:'Archivio non disponibile'},503);
 if(request.method==='GET'){await b.put('address-history/reader.json',JSON.stringify({at:Date.now()/1000}));const pending=await b.list({prefix:'address-history/jobs/',limit:10});const jobs=await Promise.all(pending.objects.map(o=>ahRead(b,o.key)));return ahReply({jobs:jobs.filter(Boolean).sort((a,b)=>a.requestedAt-b.requestedAt).slice(0,1)});}
 if(request.method!=='POST')return ahReply({error:'Metodo non consentito'},405);const raw=await request.text();if(raw.length>2000000)return ahReply({error:'Risultato troppo grande'},413);let v;try{v=JSON.parse(raw);}catch{return ahReply({error:'JSON non valido'},400);}
 if(!/^[a-f0-9]{32}$/.test(v.id)||!['ready','processing','error'].includes(v.status)||!Number.isFinite(v.generatedAt)||Math.abs(Date.now()/1000-v.generatedAt)>300||!Array.isArray(v.rows)||v.rows.length>1000)return ahReply({error:'Risultato non valido'},400);
 const job=await ahRead(b,'address-history/jobs/'+v.id+'.json');if(!job)return ahReply({error:'Ricerca non richiesta'},409);
 if(v.day!==job.day||v.cutoff!==job.cutoff||!v.rows.every(r=>typeof r.trip==='string'&&r.trip.length<=160&&typeof r.label==='string'&&r.label.length<=100&&typeof r.line==='string'&&r.line.length<=80&&/^2026-\d{2}-\d{2}$/.test(r.serviceDate)&&Number.isFinite(r.at)&&r.at>=job.start&&r.at<=job.cutoff&&Number.isFinite(r.distance)&&r.distance>=0&&r.distance<=40&&['gps_sample','gps_segment'].includes(r.basis)))return ahReply({error:'Osservazioni non valide'},400);
 await b.put('address-history/results/'+v.id+'.json',raw,{httpMetadata:{contentType:'application/json'}});if(v.status!=='processing')await b.delete('address-history/jobs/'+v.id+'.json');return ahReply({status:'stored'});
}
