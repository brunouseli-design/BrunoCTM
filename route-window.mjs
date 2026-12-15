// Depot-specific evidence only. Missing boundary must never become zero confirmed cases.
export function validDepotBoundary(b){
 if(b?.verified!==true||typeof b.source!=='string'||!b.source.trim()||!Array.isArray(b.polygon)||b.polygon.length<4||b.polygon.length>1000)return false;
 if(!b.polygon.every(p=>Array.isArray(p)&&p.length===2&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&p[0]>39.22&&p[0]<39.25&&p[1]>9.10&&p[1]<9.15))return false;
 const a=b.polygon[0],z=b.polygon.at(-1);if(a[0]!==z[0]||a[1]!==z[1])return false;
 const area=b.polygon.slice(1).reduce((n,p,i)=>n+p[1]*b.polygon[i][0]-b.polygon[i][1]*p[0],0);return Math.abs(area)>1e-9;
}
const depotMeters=(a,b)=>Math.hypot((a[0]-b[0])*111195,(a[1]-b[1])*111195*Math.cos(a[0]*Math.PI/180));
export function depotArea(lat,lon,boundary){
 if(!validDepotBoundary(boundary)||!Number.isFinite(lat)||!Number.isFinite(lon))return 'unknown';
 const pts=boundary.polygon;let inside=false,edge=Infinity;const scale=Math.cos(lat*Math.PI/180);
 for(let i=1;i<pts.length;i++){
  const a=pts[i-1],b=pts[i];if((a[0]>lat)!==(b[0]>lat)&&lon<(b[1]-a[1])*(lat-a[0])/(b[0]-a[0])+a[1])inside=!inside;
  const ax=(a[1]-lon)*scale*111195,ay=(a[0]-lat)*111195,dx=(b[1]-a[1])*scale*111195,dy=(b[0]-a[0])*111195;
  const f=Math.max(0,Math.min(1,-(ax*dx+ay*dy)/(dx*dx+dy*dy||1)));edge=Math.min(edge,Math.hypot(ax+f*dx,ay+f*dy));
 }
 return edge<=20?'boundary':inside?'inside':'outside';
}
export function depotEvidence(p,prev,boundary){
 const area=depotArea(p.lat,p.lon,boundary),same=prev&&p.key===prev.key&&p.day===prev.day&&p.line===prev.line&&p.at>prev.at&&p.at-prev.at<=90;
 const outsideAt=area==='outside'?p.at:same&&p.at-prev.outsideAt<=180?prev.outsideAt:null;
 const stop=area==='inside'&&p.status==='off_route';
 const retained=stop&&same&&prev.area==='inside'&&prev.status==='off_route';
 const anchor=retained?prev.anchor:[p.lat,p.lon];
 const stationary=retained&&Array.isArray(anchor)&&depotMeters([p.lat,p.lon],anchor)<=30;
 const arrivalAt=stationary?prev.arrivalAt:stop&&same&&Number.isFinite(prev.outsideAt)&&p.at-prev.outsideAt<=180?p.at:null;
 return {...p,area,outsideAt,anchor:stationary?anchor:[p.lat,p.lon],arrivalAt,insideSince:stationary?prev.insideSince:stop?p.at:null,insideSamples:stationary?(prev.insideSamples??0)+1:stop?1:0};
}
export function summarizeRouteWindow(samples,vehicle,now,boundary){
 const available=validDepotBoundary(boundary);
 const found=samples.filter(p=>p.key===(vehicle.id||vehicle.label)&&p.at<=now&&p.at>=now-900).sort((a,b)=>a.at-b.at).at(-1);
 const fresh=found&&found.day===vehicle.serviceDate&&found.line===vehicle.route&&now-found.at<=90,seconds=found&&Number.isFinite(found.insideSince)?found.at-found.insideSince:0;
 const flagged=Boolean(available&&fresh&&found.area==='inside'&&found.status==='off_route'&&Number.isFinite(found.arrivalAt)&&seconds>=600&&found.insideSamples>=3);
 return {criteriaVersion:'ciusa-arrival-dwell-600-v1',status:flagged?'depot_indication':available?'not_selected':'unavailable',flagged,label:flagged?'Fuori linea · indizio di rientro al deposito Ciusa da approfondire':null,arrivalAt:found?.arrivalAt??null,firstObservation:found?.insideSince??null,lastObservation:found?.at??null,continuousDepotSeconds:seconds,samples:found?.insideSamples??0,boundarySource:boundary?.source??null,rule:'Arrivo GPS documentato dall’esterno all’interno del perimetro verificato del deposito Ciusa; almeno 10 minuti consecutivi nello stesso punto entro 30 m, con aggancio alla stessa linea e giornata AVM e GPS fuori dal tracciato della corsa. Margine interno dal confine: 20 m. Lacune oltre 90 s, uscita, cambio linea/giornata o punti incerti interrompono la sequenza. Solo indizio da approfondire, non prova di corsa non svolta.'};
}
export async function applyRouteWindow(data,env){
 const boundary=typeof CIUSA_BOUNDARY!=='undefined'?CIUSA_BOUNDARY:null;
 const vehicles=[...data.routes.flatMap(r=>r.vehicles),...(data.previousService?.vehicles??[])];const now=data.now,stamp=data.feeds?.['vehicle-positions']?.timestamp;
 if(!validDepotBoundary(boundary)){
  for(const v of vehicles)v.routeWindow=summarizeRouteWindow([],v,now,boundary);
  data.routeWindow={rule:'ciusa-arrival-dwell-600-v1',available:false,reason:'Perimetro interno del deposito Ciusa non ancora verificato. La sola vicinanza alla fermata non basta.',source:'Solo acquisizioni GPS della dashboard; nessuna modifica al collector.'};return data;
 }
 const snapshots=await Promise.all(Array.from({length:32},async(_,i)=>{const obj=await env.BUCKET.get('depot-window/v1/'+i+'.json');return obj?obj.json():null;}));
 const all=snapshots.filter(x=>x&&x.at>=now-960&&x.at<=now),old=all.flatMap(x=>x.samples??[]);
 if(data.feeds?.['vehicle-positions']?.fresh&&Number.isFinite(stamp)&&!all.some(x=>x.at===stamp)){
  const entry={at:stamp,samples:vehicles.map(v=>{const p={key:v.id||v.label,day:v.serviceDate,line:v.route,trip:v.trip,lat:v.lat,lon:v.lon,at:v.positionTimestamp??now-v.age,status:v.routePosition?.status??'unknown'};const prev=old.filter(s=>s.key===p.key&&s.at<p.at).sort((a,b)=>a.at-b.at).at(-1);return depotEvidence(p,prev,boundary);})};
  const slot=Math.floor(stamp/30)%32;if(!snapshots[slot]||snapshots[slot].at<stamp)await env.BUCKET.put('depot-window/v1/'+slot+'.json',JSON.stringify(entry));all.push(entry);
 }
 const samples=all.flatMap(x=>x.samples??[]);for(const v of vehicles)v.routeWindow=summarizeRouteWindow(samples,v,now,boundary);
 data.routeWindow={rule:'ciusa-arrival-dwell-600-v1',available:true,boundarySource:boundary.source,windowStart:now-600,windowEnd:now,source:'Acquisizioni GPS della dashboard durante le consultazioni; non lettura retroattiva dell’archivio Render.'};return data;
}
