import assert from 'node:assert/strict';
import fs from 'node:fs';
import {decodeFeed,compute} from './backend.mjs';
const s=JSON.parse(fs.readFileSync('schedule.json'));
const states={};for(const kind of ['vehicle-positions','trip-updates']){const b=fs.readFileSync('../istantanea_ctm/'+kind+'.pb');states[kind]={feed:decodeFeed(b,kind),fetched:1793997658000};}
const r=compute(s,states,1793997658);
// The fixture is November 6: never count its vehicles in November 7 service.
assert.equal(r.observed,0);assert.equal(r.staticTrips,3236);assert.equal(r.unmatched+r.otherDay,89);
const sample=states['vehicle-positions'].feed.entities[0];assert.equal(sample.label,'E17');assert.equal(sample.id,'917');
const delays=states['trip-updates'].feed.entities.flatMap(t=>t.stops.flatMap(s=>[s.arrival?.delay,s.departure?.delay]).filter(x=>x!=null));assert(delays.some(x=>x<0));
const tid=Object.keys(s.trips)[0],t=s.trips[tid],epoch=s.baseEpoch+t.a+10;
const fake={'vehicle-positions':{feed:{timestamp:epoch,entities:[{id:'917',label:'E17',timestamp:epoch,trip:{id:tid,date:'20261107'},lat:39.2,lon:9.1}]}},'trip-updates':{feed:{timestamp:epoch,entities:[]}}};
const ok=compute(s,fake,epoch);assert.equal(ok.observed,1);assert.equal(ok.fuel.BEV,1);assert.equal(ok.fuel.Idrogeno,0);
const stale=compute(s,fake,epoch+130);assert.equal(stale.observed,0);assert.equal(stale.stale,1);
console.log('PASS: protobuf int32 negativi, data servizio, matricola label, scadenza GPS e programma 3236 corse');
fs.writeFileSync('fixture-snapshot.json',JSON.stringify(ok));
const {locateVehicle}=await import('./backend.mjs');
const trip={s:[[1,'A',0,0],[2,'B',100,100],[3,'C',200,200]]};
const catalog={A:{name:'Via Roma (lato stazione)',lat:39.2,lon:9.1},B:{name:'Viale Diaz (fronte hotel)',lat:39.201,lon:9.1},C:{name:'Piazza Repubblica',lat:39.202,lon:9.1}};
const near=locateVehicle({lat:39.2,lon:9.1},trip,catalog);assert.equal(near.currentStop.name,'Via Roma (lato stazione)');assert.equal(near.currentStop.basis,'gps_nearby');assert.equal(near.nextStop.name,'Viale Diaz (fronte hotel)');assert(near.nextStop.mapUrl.includes('39.201'));
const stopped=locateVehicle({lat:39.201,lon:9.1,stopId:'B',stopSequence:2,currentStatus:1},trip,catalog);assert.equal(stopped.currentStop.basis,'rt_stopped');assert.equal(stopped.nextStop.id,'C');
const incoming=locateVehicle({lat:39.2,lon:9.1,stopId:'B',stopSequence:2,currentStatus:2},trip,catalog);assert.equal(incoming.nextStop.id,'B');assert.equal(incoming.nextStop.basis,'rt_target');
const off=locateVehicle({lat:40,lon:10},trip,catalog);assert.equal(off.currentStop,null);assert.equal(off.nextStop,null);
console.log('PASS: nomi/coordinate, GPS stimato, fermata RT esplicita, prossima in sequenza, posizione fuori percorso');
const emptyFeeds={'vehicle-positions':{feed:{timestamp:s.baseEpoch,entities:[]}},'trip-updates':{feed:{timestamp:s.baseEpoch,entities:[]}}};
const before=compute(s,emptyFeeds,s.baseEpoch);assert.equal(before.progressive.plannedCompleted,0);assert.equal(before.progressive.actualCompleted,null);
const lastEnd=Math.max(...Object.values(s.trips).map(t=>t.b));const end=compute(s,emptyFeeds,s.baseEpoch+lastEnd);assert.equal(end.progressive.plannedCompleted,3236);assert.equal(end.routes.reduce((n,r)=>n+r.ended,0),3236);assert(end.routes.every(r=>r.actualCompleted===null));
console.log('PASS: progressivi previsti da0 a3236, incluse corse oltre mezzanotte; effettivo sconosciuto distinto da zero');
await import('./regression.mjs');

// Map references must not invent a house number or turn a distant road into an address.
const {streetReference,compactMap}=await import('./map-location.mjs');
const mapFixture=compactMap({elements:[
 {type:'way',nodes:[1,2,3],tags:{highway:'residential',name:'Via Roma'},geometry:[{lat:39.2,lon:9.1},{lat:39.2,lon:9.101},{lat:39.2,lon:9.102}]},
 {type:'way',nodes:[4,2,5],tags:{highway:'residential',name:'Via Milano'},geometry:[{lat:39.199,lon:9.101},{lat:39.2,lon:9.101},{lat:39.201,lon:9.101}]},
 {type:'node',lat:39.20005,lon:9.1002,tags:{'addr:housenumber':'24','addr:street':'Via Roma'}}]});
assert.match(streetReference({lat:39.2,lon:9.1002},mapFixture).text,/civico 24/);
assert.equal(streetReference({lat:39.2,lon:9.101},mapFixture).kind,'junction');
assert.equal(streetReference({lat:39.2,lon:9.1019},mapFixture).kind,'road');
assert.equal(streetReference({lat:39.21,lon:9.11},mapFixture).kind,'unknown');
assert.match(streetReference({lat:39.2,lon:9.1,nearestStop:{name:'Roma (angolo Napoli)',distance:70}},null).text,/Roma/);
console.log('PASS: civico presente, incrocio su nodo condiviso, strada, fallback GTFS e nessun indirizzo inventato');
