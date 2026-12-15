import assert from 'node:assert/strict';import {validDepotBoundary,depotArea,depotEvidence,summarizeRouteWindow} from './route-window.mjs';
const b={verified:true,source:'Test sintetico, non perimetro reale',polygon:[[39.23,9.12],[39.23,9.124],[39.234,9.124],[39.234,9.12],[39.23,9.12]]};
assert(validDepotBoundary(b));assert(!validDepotBoundary({...b,verified:false}));assert.equal(depotArea(39.232,9.122,b),'inside');assert.equal(depotArea(39.23,9.122,b),'boundary');assert.equal(depotArea(39.229,9.122,b),'outside');
const p=(at,lat=39.232,lon=9.122,status='off_route')=>({key:'id42',day:'2026-11-16',line:'5',at,lat,lon,status});const v={id:'id42',serviceDate:'2026-11-16',route:'5'};
let prev=depotEvidence(p(1000,39.229),null,b);const samples=[prev];for(let at=1030;at<=1630;at+=30){prev=depotEvidence(p(at),prev,b);samples.push(prev);}
const yes=summarizeRouteWindow(samples,v,1630,b);assert(yes.flagged);assert.equal(yes.continuousDepotSeconds,600);assert.equal(yes.arrivalAt,1030);assert(!summarizeRouteWindow(samples.slice(0,-1),v,1600,b).flagged);
let no=null;const noArrival=[];for(let at=1000;at<=1660;at+=30){no=depotEvidence(p(at),no,b);noArrival.push(no);}assert(!summarizeRouteWindow(noArrival,v,1660,b).flagged);
for(const patch of [{status:'on_route'},{status:'unknown'},{line:'9'},{day:'2026-11-15'},{lat:39.229}]){const broken=depotEvidence({...p(1660),...patch},prev,b);assert(!summarizeRouteWindow([...samples,broken],v,1660,b).flagged);}
assert(!summarizeRouteWindow([...samples,depotEvidence(p(1800),prev,b)],v,1800,b).flagged);assert(!summarizeRouteWindow(samples,v,1800,b).flagged);assert(!summarizeRouteWindow(samples,v,1630,{verified:false}).flagged);
console.log('PASS regola deposito: perimetro, confine, arrivo, permanenza 600/570 s, assenza prova arrivo, GPS incerto, linea/giorno, uscita e lacune. Dati sintetici.');
