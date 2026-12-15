// Street references supplement, and never replace, the original AVM GPS point.
const MAP_KEY='maps/cagliari-street-reference-v1.json';
let localMap=null,mapPending=null,mapChecked=0;
const spatialMaps=new WeakMap();
function indexedMap(map){
 if(!map)return {cells:new Map(),wide:[],junctions:new Map()};
 if(spatialMaps.has(map))return spatialMaps.get(map);
 const idx={cells:new Map(),wide:[],junctions:new Map()};
 for(const r of map.roads??[]){const a=r.points.map(p=>p[0]),b=r.points.map(p=>p[1]),y0=Math.floor(Math.min(...a)*200),y1=Math.floor(Math.max(...a)*200),x0=Math.floor(Math.min(...b)*200),x1=Math.floor(Math.max(...b)*200);if((y1-y0+1)*(x1-x0+1)>400){idx.wide.push(r);continue;}for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){const k=y+','+x;if(!idx.cells.has(k))idx.cells.set(k,[]);idx.cells.get(k).push(r);}}
 for(const j of map.junctions??[])for(const name of j.names){if(!idx.junctions.has(name))idx.junctions.set(name,[]);idx.junctions.get(name).push(j);}
 spatialMaps.set(map,idx);return idx;
}
const metres=(a,b)=>Math.hypot((a[0]-b[0])*111195,(a[1]-b[1])*111195*Math.cos(a[0]*Math.PI/180));
function segmentDistance(p,a,b){const k=Math.cos(p[0]*Math.PI/180),x=(b[1]-a[1])*k,y=b[0]-a[0],u=(p[1]-a[1])*k,v=p[0]-a[0],t=Math.max(0,Math.min(1,(u*x+v*y)/(x*x+y*y||1)));return Math.hypot(u-t*x,v-t*y)*111195;}
export function compactMap(raw){
 if(raw.remark)throw Error('Estrazione OSM incompleta');
 const roads=[],houses={},nodes=new Map();let addressCount=0;
 for(const e of raw.elements??[]){const t=e.tags??{};
  if(e.type==='way'&&t.highway&&t.name&&e.geometry?.length>1){const points=e.geometry.map(p=>[p.lat,p.lon]);roads.push({name:t.name,points});for(let i=0;i<e.nodes.length;i++){const id=e.nodes[i],p=points[i];if(!p)continue;let n=nodes.get(id);if(!n){n={p,names:new Set()};nodes.set(id,n);}n.names.add(t.name);}}
  if(t['addr:housenumber']&&t['addr:street']){let p=e.lat!=null?[e.lat,e.lon]:e.center?[e.center.lat,e.center.lon]:null;if(!p&&e.geometry?.length){const g=e.geometry;p=[g.reduce((n,x)=>n+x.lat,0)/g.length,g.reduce((n,x)=>n+x.lon,0)/g.length];}if(p){const key=t['addr:street'].toLowerCase();(houses[key]??=[]).push([p[0],p[1],t['addr:housenumber']]);addressCount++;}}
 }
 return {version:2,retrievedAt:new Date().toISOString(),attribution:'© OpenStreetMap contributors · ODbL',roads,houses,addressCount,junctions:[...nodes.values()].filter(x=>x.names.size>1).map(x=>({p:x.p,names:[...x.names]}))};
}
export function streetReference(v,map){
 const p=[v.lat,v.lon];if(!p.every(Number.isFinite))return null;
 const idx=indexedMap(map),candidates=new Set(idx.wide),cy=Math.floor(p[0]*200),cx=Math.floor(p[1]*200);for(let y=cy-1;y<=cy+1;y++)for(let x=cx-1;x<=cx+1;x++)for(const r of idx.cells.get(y+','+x)??[])candidates.add(r);
 let road=null,d=Infinity;
 for(const r of candidates){for(let i=1;i<r.points.length;i++){const a=r.points[i-1],b=r.points[i];if(Math.min(a[0],b[0])-0.001>p[0]||Math.max(a[0],b[0])+0.001<p[0]||Math.min(a[1],b[1])-0.0015>p[1]||Math.max(a[1],b[1])+0.0015<p[1])continue;const n=segmentDistance(p,a,b);if(n<d){d=n;road=r.name;}}}
 if(road&&d<=60){
  const houses=(map.houses?.[road.toLowerCase()]??[]).map(a=>({number:a[2],d:metres(p,a)})).sort((a,b)=>a.d-b.d);
  if(houses[0]?.d<=35)return {kind:'house',text:road+' · all’altezza del civico '+houses[0].number,note:'Civico cartografico nelle vicinanze ('+Math.round(houses[0].d)+' m); posizione del mezzo dal GPS AVM.',source:'OpenStreetMap',distance:Math.round(d)};
  const junctions=(idx.junctions.get(road)??[]).map(j=>({...j,d:metres(p,j.p)})).sort((a,b)=>a.d-b.d);
  if(junctions[0]?.d<=45){const j=junctions[0];return {kind:'junction',text:road+' · incrocio con '+j.names.filter(n=>n!==road).join(' / '),note:'Nei pressi dell’incrocio ('+Math.round(j.d)+' m); riferimento cartografico stimato.',source:'OpenStreetMap',distance:Math.round(d)};}
  const s=v.nearestStop;
  return {kind:'road',text:road+(s&&s.distance<=200?' · all’altezza della fermata '+s.name:''),note:'Strada più vicina al punto GPS; civico non individuato.'+(s&&s.distance<=200?' Fermata a circa '+s.distance+' m.':''),source:'OpenStreetMap'+(s&&s.distance<=200?' + GTFS CTM':''),distance:Math.round(d)};
 }
 const s=v.nearestStop??v.currentStop;
 if(s&&s.distance<=250)return {kind:'stop',text:'All’altezza della fermata '+s.name,note:'Riferimento GTFS a circa '+s.distance+' m dal mezzo; via e civico non accertati.',source:'GTFS CTM',distance:s.distance};
 return {kind:'unknown',text:'Posizione del mezzo indicata sulla mappa',note:'Nessun riferimento stradale sufficientemente vicino; civico non disponibile.',source:'GPS AVM'};
}
export async function loadStreetMap(env){if(localMap)return localMap;if(!env?.BUCKET||Date.now()-mapChecked<30000)return null;if(mapPending)return mapPending;mapChecked=Date.now();mapPending=(async()=>{try{const o=await env.BUCKET.get(MAP_KEY);if(o)localMap=await o.json();}catch{}return localMap;})().finally(()=>mapPending=null);return mapPending;}
export async function bootstrapStreetMap(env){
 if(!env?.BUCKET)return Response.json({error:'Storage non disponibile'},{status:503});
 const old=await env.BUCKET.get(MAP_KEY);if(old){localMap=await old.json();return Response.json({status:'already_loaded',roads:localMap.roads.length,addresses:localMap.addressCount});}
 // One bounded, cached extraction. No periodic reverse-geocoding of buses.
 const q='[out:json][timeout:45];(way[highway][name][highway!~"footway|path|steps|cycleway|track"](39.17,8.95,39.33,9.35);node["addr:housenumber"]["addr:street"](39.17,8.95,39.33,9.35);way["addr:housenumber"]["addr:street"](39.17,8.95,39.33,9.35););out geom;';
 try{const r=await fetch('https://overpass-api.de/api/interpreter?data='+encodeURIComponent(q),{headers:{'User-Agent':'CTM-Private-Service-Dashboard/1.0'},signal:AbortSignal.timeout(55000)});if(!r.ok)throw Error('OSM HTTP '+r.status);const text=await r.text();if(text.length>24*1024*1024)throw Error('Estrazione troppo grande');const value=compactMap(JSON.parse(text));if(!value.roads.length)throw Error('Nessuna strada ricevuta');await env.BUCKET.put(MAP_KEY,JSON.stringify(value),{httpMetadata:{contentType:'application/json'}});localMap=value;return Response.json({status:'loaded',roads:value.roads.length,addresses:value.addressCount,junctions:value.junctions.length});}catch(e){return Response.json({error:String(e.message)},{status:502});}
}

export async function importStreetMap(request,env){
 if(!env?.BUCKET)return Response.json({error:'Storage non disponibile'},{status:503});
 const text=await request.text();if(text.length>16*1024*1024)return new Response('Too large',{status:413});
 let value;try{value=JSON.parse(text);}catch{return new Response('Invalid JSON',{status:400});}
 if(value.version!==2||!Array.isArray(value.roads)||value.roads.length<1||value.roads.length>50000||!value.houses||typeof value.houses!=='object'||!Array.isArray(value.junctions)||!value.retrievedAt)return new Response('Invalid map reference',{status:400});
 await env.BUCKET.put(MAP_KEY,text,{httpMetadata:{contentType:'application/json'}});localMap=value;
 return Response.json({status:'loaded',roads:value.roads.length,addresses:value.addressCount,junctions:value.junctions.length});
}
