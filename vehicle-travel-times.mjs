import {currentSchedule} from './backend.mjs';
import {vehicleTrackKey} from './vehicle-track.mjs';
const vtmDistance=(a,b)=>{const r=Math.PI/180,x=a.lat*r,y=b.lat*r,h=Math.sin((x-y)/2)**2+Math.cos(x)*Math.cos(y)*Math.sin((a.lon-b.lon)*r/2)**2;return 12742017.6*Math.asin(Math.min(1,Math.sqrt(h)));};
export function vehicleTravelTimes(schedule,points,line=''){
 const byTrip=new Map(),excluded=[],runs=[],groups=new Map();
 for(const p of points){if(line&&p.line!==line)continue;const a=byTrip.get(p.trip)||[];a.push(p);byTrip.set(p.trip,a);}
 const reject=(trip,l,reason)=>excluded.push({trip,line:l,reason});
 for(const [trip,raw] of byTrip){
  const t=schedule.trips?.[trip],l=raw[0].line;
  if(!t||String(t.r)!==l){reject(trip,l,'Corsa non abbinabile al GTFS statico della giornata');continue;}
  const stops=t.s.map(s=>({id:s[1],...schedule.stops?.[s[1]]})),origin=stops[0],destination=stops.at(-1),usable=s=>s&&Number.isFinite(s.lat)&&Number.isFinite(s.lon);
  if(!usable(origin)||!usable(destination)||stops.length<3){reject(trip,l,'Coordinate dei capolinea o sequenza GTFS insufficienti');continue;}
  const a=raw.filter(p=>[p.at,p.lat,p.lon].every(Number.isFinite)).sort((x,y)=>x.at-y.at);
  if(a.length<4){reject(trip,l,'Campioni GPS insufficienti');continue;}
  const anchors=stops.slice(1,-1).filter(usable).filter(s=>vtmDistance(s,origin)>250&&vtmDistance(s,destination)>250);
  const middle=a.findIndex(p=>anchors.some(s=>vtmDistance(p,s)<=120));
  if(middle<0){reject(trip,l,'Progresso intermedio della corsa non osservato');continue;}
  let departure=-1;for(let i=0;i<middle;i++)if(vtmDistance(a[i],origin)<=120)departure=i;
  if(departure<0){reject(trip,l,'Capolinea di partenza non osservato');continue;}
  let exit=-1;for(let i=departure+1;i<=middle;i++)if(vtmDistance(a[i],origin)>150){exit=i;break;}
  if(exit<0){reject(trip,l,'Uscita dal capolinea non determinabile');continue;}
  if(a[exit].at-a[departure].at>90){reject(trip,l,'Finestra di uscita dal capolinea oltre 90 s');continue;}
  const approachStop=[...stops.slice(1,-1)].reverse().find(s=>usable(s)&&vtmDistance(s,destination)>200);
  const approach=approachStop?a.findIndex((p,i)=>i>=Math.max(exit,middle)&&vtmDistance(p,approachStop)<=120):-1;
  if(approach<0){reject(trip,l,'Avvicinamento alle ultime fermate non osservato');continue;}
  const arrival=a.findIndex((p,i)=>i>approach&&vtmDistance(p,destination)<=120);
  if(arrival<0){reject(trip,l,'Capolinea di arrivo non osservato');continue;}
  const end=a[arrival],start=a[departure];let invalid=null;
  const window=points.filter(p=>p.at>=start.at&&p.at<=end.at);
  if(window.some(p=>p.trip!==trip||p.line!==l))invalid='Cambio corsa o linea nella finestra';
  for(let i=departure+1;i<=arrival&&!invalid;i++){const dt=a[i].at-a[i-1].at;if(dt<=0||dt>90)invalid='Lacuna GPS oltre 90 s o timestamp incoerenti';else if(vtmDistance(a[i-1],a[i])/dt>100/3.6)invalid='Salto GPS oltre 100 km/h';}
  if(invalid){reject(trip,l,invalid);continue;}
  const departureWindow=[start.at,a[exit].at],arrivalWindow=[a[arrival-1].at,end.at],seconds=(arrivalWindow[0]+arrivalWindow[1]-departureWindow[0]-departureWindow[1])/2;
  if(seconds<=0){reject(trip,l,'Finestre dei capolinea non ordinabili');continue;}
  const pattern=t.s.map(s=>s[1]).join('|')+'|'+(t.shapeId||''),key=[l,origin.id,destination.id,t.direction??'',pattern].join('~');
  const run={trip,line:l,direction:String(t.direction??''),origin:{id:origin.id,name:origin.name},destination:{id:destination.id,name:destination.name},departureWindow,arrivalWindow,seconds,lowerSeconds:Math.max(0,arrivalWindow[0]-departureWindow[1]),upperSeconds:arrivalWindow[1]-departureWindow[0],samples:arrival-departure+1};runs.push(run);
  const group=groups.get(key)||{line:l,direction:run.direction,origin:run.origin,destination:run.destination,runs:[]};group.runs.push(run);groups.set(key,group);
 }
 const rows=[...groups.values()].map((g,i)=>({...g,variant:i+1,count:g.runs.length,meanSeconds:g.runs.reduce((n,r)=>n+r.seconds,0)/g.runs.length,lowerMeanSeconds:g.runs.reduce((n,r)=>n+r.lowerSeconds,0)/g.runs.length,upperMeanSeconds:g.runs.reduce((n,r)=>n+r.upperSeconds,0)/g.runs.length,minSeconds:Math.min(...g.runs.map(r=>r.seconds)),maxSeconds:Math.max(...g.runs.map(r=>r.seconds))}));
 return {groups:rows,runs,excluded,observedTrips:byTrip.size,usedTrips:runs.length,excludedTrips:excluded.length};
}
export async function vehicleTravelTimesApi(request,env,fallback){
 const reply=(v,status=200)=>Response.json(v,{status,headers:{'Cache-Control':'no-store'}});
 if(request.method!=='GET')return reply({error:'Metodo non consentito'},405);
 const u=new URL(request.url),day=u.searchParams.get('day')||'',label=(u.searchParams.get('label')||'').trim().toUpperCase(),line=u.searchParams.get('line')||'';let id;try{id=vehicleTrackKey(day,label);if(line.length>80)throw Error();}catch{return reply({error:'Matricola, giornata o linea non valida.'},400);}
 const object=await env?.BUCKET?.get('vehicle-track/v1/results/'+id+'.json');if(!object)return reply({error:'Prima attendi la ricostruzione GPS della mappa.'},409);const value=await object.json();
 if(u.searchParams.has('trackAt')&&Number(u.searchParams.get('trackAt'))!==value.generatedAt)return reply({error:'La traccia è stata aggiornata. Aggiorna la mappa e ricalcola.',code:'TRACK_UPDATED'},409);
 try{const s=await currentSchedule(env,fallback,day);if(s.date!==day)throw Error();return reply({day,label,line,generatedAt:Date.now()/1000,trackGeneratedAt:value.generatedAt,partial:!value.complete||!!value.quality?.truncated,quality:value.quality,source:'GTFS RT VehiclePositions AVM archiviati: timestamp GPS della matricola selezionata. Capolinea, direzione e variante dal GTFS statico congelato della giornata.',staticSha256:s.provenance?.sha256||null,...vehicleTravelTimes(s,value.points||[],line),method:'Media aritmetica delle durate GPS delle corse utilizzabili, separate per linea, capolinea, direzione e variante GTFS. Partenza stimata al punto medio fra ultimo GPS entro 120 m dal capolinea iniziale e primo GPS oltre 150 m. Arrivo stimato al punto medio fra ultimo GPS prima e primo GPS entro 120 m dal capolinea finale, dopo progresso intermedio e avvicinamento alle ultime fermate. Intervalli fra GPS massimo 90 s, velocità massimo 100 km/h; esclusi cambi corsa/linea nella finestra. L’intervallo esposto riflette il campionamento, non è un intervallo di confidenza statistico. Non certifica apertura porte o arrivo AVM e non modifica il contatore delle corse concluse. Non usa i tempi programmati rossi per stimare le durate.'});}catch{return reply({error:'Statico congelato della giornata non disponibile: calcolo sospeso.'},503);}
}
