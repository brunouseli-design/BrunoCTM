import assert from 'node:assert/strict';
import {vehicleDwellStops,vehicleDwellApi} from './vehicle-dwell.mjs';
const stops={O:{name:'Origine',lat:39.2,lon:9.1},S:{name:'Fermata centrale',code:'123',lat:39.21,lon:9.1},D:{name:'Arrivo',lat:39.22,lon:9.1}};
const schedule={date:'2026-11-24',stops,trips:{A:{r:'8',s:[[1,'O'],[2,'S'],[3,'D']]}}};
const p=(at,lat=39.21,trip='A',line='8')=>({at,lat,lon:9.1,trip,line});
const trace=[p(0,39.208),p(30),p(60,39.210005),p(90,39.210002),p(120),p(150,39.212)];
let v=vehicleDwellStops(schedule,trace);assert.equal(v.episodes.length,1);assert.equal(v.episodes[0].seconds,90);assert.equal(v.episodes[0].code,'123');assert.equal(v.episodes[0].stopId,'S');assert.equal(v.episodes[0].maximumCompatibleSeconds,150);
v=vehicleDwellStops(schedule,[p(0,39.2),p(30,39.2),p(60,39.2),p(90,39.2)]);assert.equal(v.episodes.length,0);assert.equal(v.quality.terminalClusters,1);
v=vehicleDwellStops({...schedule,trips:{...schedule.trips,B:{r:'8',s:[[1,'S'],[2,'D']]}}},trace);assert.equal(v.episodes.length,0); // Same-line branch terminus also excluded.
v=vehicleDwellStops(schedule,[p(30),p(60),p(200),p(230)]);assert.equal(v.episodes.length,0);assert(v.quality.sequenceBreaks>0);
v=vehicleDwellStops({...schedule,trips:{...schedule.trips,B:{...schedule.trips.A}}},[p(30),p(60,39.21,'B'),p(90),p(120)]);assert.equal(v.episodes.length,0);
v=vehicleDwellStops(schedule,[p(0,39.2098),p(30,39.2099),p(60,39.21),p(90,39.2101)]);assert.equal(v.episodes.length,0); // Moving slowly through, no stationary footprint.
const ambiguous={...schedule,stops:{...stops,T:{name:'Vicina',lat:39.21004,lon:9.1}},trips:{A:{r:'8',s:[[1,'O'],[2,'S'],[3,'T'],[4,'D']]}}};v=vehicleDwellStops(ambiguous,trace);assert.equal(v.episodes.length,0);assert.equal(v.quality.ambiguousStops,1);
v=vehicleDwellStops(schedule,[...trace,...[p(300),p(330),p(360),p(390),p(420),p(450),p(480)]]);assert.equal(v.episodes[0].seconds,180);assert.equal(v.episodes[1].seconds,90);
v=vehicleDwellStops(schedule,trace,'30');assert.equal(v.episodes.length,0);
v=vehicleDwellStops(schedule,trace.map(p=>({...p,at:p.at+86400})));assert.equal(v.episodes[0].seconds,90);
v=vehicleDwellStops(schedule,trace.slice(1,-1));assert.equal(v.episodes.length,1);assert.equal(v.episodes[0].maximumCompatibleSeconds,null); // Lower observed duration survives missing outer GPS.
const payload={complete:true,generatedAt:123,points:trace},env={BUCKET:{get:async k=>k==='vehicle-track/v1/results/2026-11-24/E110.json'?{json:async()=>payload}:null}};
let r=await vehicleDwellApi(new Request('https://test/api/vehicle-dwell?day=2026-11-24&label=E110&trackAt=123'),env,schedule);assert.equal(r.status,200);assert.equal((await r.json()).episodes[0].seconds,90);
r=await vehicleDwellApi(new Request('https://test/api/vehicle-dwell?day=2026-11-24&label=E110&trackAt=122'),env,schedule);assert.equal(r.status,409);
console.log('PASS dwell: duration/ranking, stop code, all same-line termini excluded, gaps, trip changes, movement, ambiguous stops, overnight, incomplete bounds and map version');
