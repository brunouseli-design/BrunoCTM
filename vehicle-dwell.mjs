import {currentSchedule} from './backend.mjs';
import {vehicleTrackKey} from './vehicle-track.mjs';
const vdsDistance=(a,b)=>{const r=Math.PI/180,x=a.lat*r,y=b.lat*r,h=Math.sin((x-y)/2)**2+Math.cos(x)*Math.cos(y)*Math.sin((a.lon-b.lon)*r/2)**2;return 12742017.6*Math.asin(Math.min(1,Math.sqrt(h)));};
export function vehicleDwellStops(schedule,points,line=''){
 const episodes=[],quality={shortOrMovingClusters:0,terminalClusters:0,ambiguousStops:0,farFromStops:0,unknownTripPoints:0,sequenceBreaks:0},terminals=new Map();
 for(const t of Object.values(schedule.trips||{})){const key=String(t.r),v=terminals.get(key)||{ids:new Set(),coordinates:[]};for(const s of [t.s?.[0],t.s?.at(-1)]){const stop=s&&schedule.stops?.[s[1]];if(s){const fresh=!v.ids.has(s[1]);v.ids.add(s[1]);if(stop&&fresh)v.coordinates.push(stop);}}terminals.set(key,v);}
 function finish(cluster,before,after){
  if(!cluster.length)return;
  if(cluster.length<3||cluster.at(-1).at-cluster[0].at<40){quality.shortOrMovingClusters++;return;}
  const first=cluster[0],last=cluster.at(-1),trip=schedule.trips[first.trip],duration=last.at-first.at;
  let path=0;for(let i=1;i<cluster.length;i++)path+=vdsDistance(cluster[i-1],cluster[i]);
  if(vdsDistance(first,last)>10||path/duration*3.6>2){quality.shortOrMovingClusters++;return;}
  const centre={lat:cluster.reduce((n,p)=>n+p.lat,0)/cluster.length,lon:cluster.reduce((n,p)=>n+p.lon,0)/cluster.length},ends=terminals.get(first.line);
  if(ends?.coordinates.some(s=>vdsDistance(s,centre)<=120)){quality.terminalClusters++;return;}
  const candidates=[...new Set(trip.s.slice(1,-1).map(s=>s[1]))].filter(id=>!ends?.ids.has(id)).map(id=>({id,...schedule.stops[id]})).filter(s=>Number.isFinite(s.lat)&&Number.isFinite(s.lon)).map(s=>({...s,distance:vdsDistance(s,centre)})).sort((a,b)=>a.distance-b.distance);
  if(!candidates.length||candidates[0].distance>35){quality.farFromStops++;return;}
  if(candidates[1]&&candidates[1].distance-candidates[0].distance<15){quality.ambiguousStops++;return;}
  const stop=candidates[0],validBoundary=p=>p&&p.trip===first.trip&&p.line===first.line&&Math.abs(p.at-(p.at<first.at?first.at:last.at))<=90;
  const previous=validBoundary(before)?before:null,next=validBoundary(after)?after:null;
  episodes.push({trip:first.trip,line:first.line,direction:String(trip.direction??''),stopId:stop.id,code:stop.code||stop.id,name:stop.name,lat:stop.lat,lon:stop.lon,first:first.at,last:last.at,seconds:duration,samples:cluster.length,distance:Math.round(stop.distance),beforeAt:previous?.at??null,afterAt:next?.at??null,maximumCompatibleSeconds:previous&&next?next.at-previous.at:null,openStart:!previous,openEnd:!next,basis:'stationary_gps_near_scheduled_stop'});
 }
 let cluster=[],before=null,previous=null,span=null;
 for(const p of points){
  if(line&&p.line!==line){finish(cluster,before,null);cluster=[];before=null;previous=null;span=null;continue;}
  const trip=schedule.trips?.[p.trip];
  if(!trip||String(trip.r)!==p.line||![p.at,p.lat,p.lon].every(Number.isFinite)){finish(cluster,before,null);cluster=[];before=null;previous=null;span=null;quality.unknownTripPoints++;continue;}
  const dt=previous?p.at-previous.at:null,broken=previous&&(p.trip!==previous.trip||p.line!==previous.line||dt<=0||dt>90||vdsDistance(previous,p)/dt>100/3.6);
  if(broken){finish(cluster,before,null);cluster=[];before=null;span=null;quality.sequenceBreaks++;}
  const x=p.lon*86140,y=p.lat*111195,next=span?[Math.min(span[0],x),Math.max(span[1],x),Math.min(span[2],y),Math.max(span[3],y)]:[x,x,y,y];
  if(cluster.length&&Math.hypot(next[1]-next[0],next[3]-next[2])>20){finish(cluster,before,p);before=previous;cluster=[];span=null;}
  span=span?next:[x,x,y,y];cluster.push(p);previous=p;
 }
 finish(cluster,before,null);episodes.sort((a,b)=>b.seconds-a.seconds||a.first-b.first);return {episodes:episodes.map((e,i)=>({...e,rank:i+1})),quality,thresholds:{minimumSeconds:40,minimumSamples:3,maximumDiameterMeters:20,maximumStopDistanceMeters:35,terminalExclusionMeters:120,maximumGapSeconds:90,maximumAverageSpeedKmh:2}};
}
export async function vehicleDwellApi(request,env,fallback){
 const reply=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}});if(request.method!=='GET')return reply({error:'Metodo non consentito'},405);
 const u=new URL(request.url),day=u.searchParams.get('day')||'',label=(u.searchParams.get('label')||'').trim().toUpperCase(),line=u.searchParams.get('line')||'';let id;try{id=vehicleTrackKey(day,label);if(line.length>80)throw Error();}catch{return reply({error:'Matricola, giorno o linea non valida.'},400);}
 const object=await env?.BUCKET?.get('vehicle-track/v1/results/'+id+'.json');if(!object)return reply({error:'Prima attendi i GPS della mappa.'},409);const value=await object.json();
 if(u.searchParams.has('trackAt')&&Number(u.searchParams.get('trackAt'))!==value.generatedAt)return reply({error:'La traccia è stata aggiornata: aggiorna la mappa e ricalcola.',code:'TRACK_UPDATED'},409);
 try{const schedule=await currentSchedule(env,fallback,day);return reply({day,label,line,trackGeneratedAt:value.generatedAt,partial:!value.complete||!!value.quality?.truncated,source:'GTFS RT VehiclePositions AVM archiviati: coordinate e timestamp GPS della matricola. Nome, stop_id e codice dalla fermata prevista nella stessa corsa del GTFS statico congelato.',...vehicleDwellStops(schedule,value.points||[],line),method:'Permanenze GPS compatibili con sosta, non soste certificate: almeno 3 campioni distinti per almeno 40 s, diametro massimo 20 m, spostamento fra estremi massimo 10 m e velocità media sul piccolo percorso GPS non oltre 2 km/h. Fermata prevista nella stessa corsa entro 35 m dal centro; esclusi abbinamenti ambigui. Esclusi tutti i capolinea delle varianti della stessa linea e le aree entro 120 m da essi. Nessuna unione attraverso cambi corsa/linea, lacune oltre 90 s o salti oltre 100 km/h. Durata osservata fra primo e ultimo campione del gruppo; può sottostimare la permanenza reale. La finestra massima compatibile, se presente, include l’incertezza fra GPS precedenti e successivi e non è una durata esatta. Coda, semaforo o GPS congelato possono produrre segnali simili; sosta commerciale e apertura porte non sono verificabili da questi soli dati.'});}catch{return reply({error:'Statico congelato della giornata non disponibile: calcolo sospeso.'},503);}
}
