import assert from 'node:assert/strict';
import {deviationsApi,deviationWorkApi} from './deviations.mjs';
const now=Date.now()/1000,day='2026-11-20',memory=new Map();
const b={get:async k=>memory.has(k)?{json:async()=>JSON.parse(memory.get(k))}:null,put:async(k,v)=>memory.set(k,v),delete:async k=>memory.delete(k),list:async({prefix,limit})=>({objects:[...memory.keys()].filter(k=>k.startsWith(prefix)).slice(0,limit).map(key=>({key}))})};
const env={BUCKET:b},fallback={date:day,provenance:{sha256:'frozen'},trips:{},stops:{}};
const request=d=>new Request('https://test/api/deviations'+(d?'?day='+d:''));
let r=await deviationsApi(request(day),env,fallback),v=await r.json();assert.equal(v.status,'queued');assert.equal(v.events.length,0);assert(memory.has('deviations/v1/jobs/'+day+'.json'));
let jobs=await(await deviationWorkApi(new Request('https://test/api/deviation-work'),env)).json();assert.equal(jobs.jobs[0].day,day);
const payload={schema:1,day,status:'ready',generatedAt:now,complete:true,staticSha256:'frozen',events:[],ordinaryShapes:{},quality:{usablePoints:0}};
r=await deviationWorkApi(new Request('https://test/api/deviation-work',{method:'POST',body:JSON.stringify(payload)}),env);assert.equal(r.status,200);assert(!memory.has('deviations/v1/jobs/'+day+'.json'));
v=await(await deviationsApi(request(day),env,fallback)).json();assert.equal(v.status,'ready');assert.equal(v.complete,true);assert.equal(v.events.length,0);assert.equal(v.refreshing,false);
for(const d of ['2026-11-06','2026-11-31','2027-01-01','bad'])assert.equal((await deviationsApi(request(d),env,fallback)).status,400);
assert.equal((await deviationsApi(request('2026-11-19'),env,fallback)).status,503); // Never substitutes another day's schedule.
memory.set('schedule/2026-11-19.json',JSON.stringify({...fallback,date:'2026-11-19'}));v=await(await deviationsApi(request('2026-11-19'),env,fallback)).json();assert.equal(v.day,'2026-11-19');assert.equal(v.events.length,0);assert.equal(v.status,'queued');
memory.set('deviations/v1/results/'+day+'.json',JSON.stringify({...payload,staticSha256:'different'}));assert.equal((await deviationsApi(request(day),env,fallback)).status,503);
assert.equal((await deviationWorkApi(new Request('https://test/api/deviation-work',{method:'POST',body:JSON.stringify({...payload,day:'2026-11-18'})}),env)).status,409);
console.log('PASS: archive jobs, date isolation, empty evidence, completed result, provenance mismatch, unsolicited writes');
