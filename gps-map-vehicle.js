// Overlay in the same cartography as the verified line; never snap GPS to its route.
function verifiedVehiclePoint(lat,lon,p){
 if(!Number.isFinite(lat)||!Number.isFinite(lon)||Math.abs(lat)>85||Math.abs(lon)>180)return null;
 const n=2**p.zoom*256;
 return [(lon+180)/360*n-p.left,(1-Math.asinh(Math.tan(lat*Math.PI/180))/Math.PI)/2*n-p.top];
}
const vehicleParams=new URLSearchParams(location.search);
if(vehicleParams.has('lat')&&vehicleParams.has('lon')){
 const lat=Number(vehicleParams.get('lat')),lon=Number(vehicleParams.get('lon'));
 const xy=verifiedVehiclePoint(lat,lon,GPS_MAP_PROJECTION);
 if(xy){
  const svg=document.getElementById('map'),ns='http://www.w3.org/2000/svg';
  const group=document.createElementNS(ns,'g');group.id='vehicle-gps-position';
  const circle=document.createElementNS(ns,'circle');circle.setAttribute('cx',xy[0]);circle.setAttribute('cy',xy[1]);circle.setAttribute('r','11');circle.setAttribute('fill','#b90048');circle.setAttribute('stroke','white');circle.setAttribute('stroke-width','4');
  const title=document.createElementNS(ns,'title');title.textContent='Mezzo '+(vehicleParams.get('label')||'')+' · '+(vehicleParams.get('place')||'Posizione GPS sulla mappa')+' · Prossima fermata: '+(vehicleParams.get('nextStop')||'Non determinabile con affidabilità');circle.append(title);
  const label=document.createElementNS(ns,'text');label.setAttribute('x',xy[0]+16);label.setAttribute('y',xy[1]-12);label.setAttribute('font-size','19');label.setAttribute('font-weight','bold');label.setAttribute('fill','#98003e');label.setAttribute('stroke','white');label.setAttribute('stroke-width','4');label.setAttribute('paint-order','stroke');label.textContent=vehicleParams.get('label')||'Mezzo';group.append(circle,label);svg.append(group);
  const xmin=Math.min(0,xy[0]-60),ymin=Math.min(0,xy[1]-60),width=Math.max(GPS_MAP_PROJECTION.width,xy[0]+100)-xmin,height=Math.max(GPS_MAP_PROJECTION.height,xy[1]+60)-ymin;
  const fit=()=>{box=[xmin,ymin,width,height];show();};fit();document.getElementById('reset').onclick=fit;
  const note=document.createElement('p');note.style.cssText='padding:8px;margin:0;background:#fff0f5;font-weight:bold';const place=document.createElement('div');place.textContent=(vehicleParams.get('label')||'Mezzo')+' · '+(vehicleParams.get('place')||'Posizione GPS sulla mappa');note.append(place);
  const placeNote=document.createElement('small');placeNote.style.display='block';placeNote.textContent=[vehicleParams.get('placeNote'),vehicleParams.get('placeSource')].filter(Boolean).join(' · ');note.append(placeNote);
  const next=document.createElement('div');next.textContent='Prossima fermata: '+(vehicleParams.get('nextStop')||'Non determinabile con affidabilità');note.append(next);
  const nextNote=document.createElement('small');nextNote.style.display='block';nextNote.textContent=vehicleParams.get('nextStopNote')||'';note.append(nextNote);
  const timing=document.createElement('small');timing.style.display='block';timing.textContent=(vehicleParams.get('time')||'Orario non disponibile')+' · età GPS '+(vehicleParams.get('age')||'—')+' s · Magenta: mezzo. Blu: tracciato verificato.';note.append(timing);document.body.prepend(note);
  if(vehicleParams.get('embed')==='1'){const style=document.createElement('style');style.textContent='header,aside,footer{display:none!important}main{display:block!important;padding:0!important}.mapwrap{height:auto!important}#map{width:100%;height:300px}body{margin:0}';document.head.append(style);}
 }
}
