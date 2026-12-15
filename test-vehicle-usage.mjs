import assert from 'node:assert/strict';
import {vehicleUsageApi,vehicleUsageWorkApi} from './vehicle-usage.mjs';
const mem=new Map(),b={get:async k=>mem.has(k)?{json:async()=>JSON.parse(mem.get(k))}:null,put:async(k,v)=>mem.set(k,v),delete:async k=>mem.delete(k),list:async({prefix,limit})=>({objects:[...mem.keys()].filter(k=>k.startsWith(prefix)).slice(0,limit).map(key=>({key}))})};
const env={BUCKET:b},req=(label,day)=>new Request('https://test/api/vehicle-usage?label='+label+'&day='+day);
const day='2026-11-20',stay={line:'1',first:100,last:200,seconds:50,km:.4,samples:4};
mem.set('fleet-mission/latest.json',JSON.stringify({status:'complete',generatedAt:new Date().toISOString(),qualityByDay:[{serviceDate:day,lastRequest:300}],vehicles:[{label:'E01',days:{[day]:{samples:4}},staysByDay:{[day]:[stay]}}]}));
let v=await(await vehicleUsageApi(req('e01',day),env)).json();assert.equal(v.vehicle.label,'E01');assert.equal(v.vehicle.seconds,50);assert.equal(v.vehicle.km,.4);assert.equal(v.stays.length,1);assert.equal(v.complete,true);assert.equal(mem.size,1);
v=await(await vehicleUsageApi(req('01',day),env)).json();assert.equal(v.vehicle,null); // Exact registration; do not silently add E or drop leading zero.
assert.equal((await vehicleUsageApi(req('E','2026-11-20'),env)).status,400);assert.equal((await vehicleUsageApi(req('1','2026-11-31'),env)).status,400);
v=await(await vehicleUsageApi(req('538','2026-11-19'),env)).json();assert.equal(v.status,'queued');assert.equal(v.vehicle,null);assert(mem.has('vehicle-usage/v1/jobs/2026-11-19.json'));
let body={schema:1,day:'2026-11-19',status:'ready',generatedAt:Date.now()/1000,complete:true,vehicles:[{label:'538',stays:[stay]}]};
assert.equal((await vehicleUsageWorkApi(new Request('https://test/api/vehicle-usage-work',{method:'POST',body:JSON.stringify(body)}),env)).status,200);
v=await(await vehicleUsageApi(req('538','2026-11-19'),env)).json();assert.equal(v.vehicle.seconds,50);assert.equal(v.day,'2026-11-19');assert.equal(v.refreshing,false);
assert.equal((await vehicleUsageWorkApi(new Request('https://test/api/vehicle-usage-work',{method:'POST',body:JSON.stringify({...body,day:'2026-11-18'})}),env)).status,409);
console.log('PASS vehicle usage: historical reuse, exact labels, date isolation, queued archive, totals and work validation');
