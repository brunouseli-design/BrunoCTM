export function vehicleTrackSegments(points){
 const segments=[],breaks=[];let current=[],previous=null;
 const distance=(a,b)=>{const r=Math.PI/180,x=a.lat*r,y=b.lat*r,h=Math.sin((x-y)/2)**2+Math.cos(x)*Math.cos(y)*Math.sin((a.lon-b.lon)*r/2)**2;return 12742017.6*Math.asin(Math.min(1,Math.sqrt(h)));};
 for(const p of points){if(![p.at,p.lat,p.lon].every(Number.isFinite)){if(current.length)segments.push(current);current=[];previous=null;continue;}
  if(previous){const dt=p.at-previous.at;const reason=p.trip!==previous.trip||p.line!==previous.line?'cambio corsa o linea':dt<=0?'timestamp non crescente':dt>90?'lacuna GPS':distance(previous,p)/dt>100/3.6?'salto GPS oltre 100 km/h':null;
   if(reason){if(current.length)segments.push(current);current=[];breaks.push({before:previous,after:p,reason});}}
  current.push(p);previous=p;
 }
 if(current.length)segments.push(current);return {segments,breaks};
}
