import assert from 'node:assert/strict';import {archiveSaveApi,validArchiveSave} from './archive-save-api.mjs';
const now=Date.now()/1000;let saved;const env={BUCKET:{get:async()=>saved?{json:async()=>JSON.parse(saved)}:null,put:async(k,v)=>saved=v}};
const v={schema:1,checkedAt:now,feeds:['vehicle-positions','trip-updates'].map(kind=>({kind,savedAt:now-10,verified:true,file:'20261125T090716Z-'+kind+'.pb.gz'}))};
assert(validArchiveSave(v));assert(!validArchiveSave({...v,feeds:[v.feeds[0],v.feeds[0]]}));assert(!validArchiveSave({...v,feeds:v.feeds.map(f=>({...f,savedAt:now+100}))}));
assert.equal((await (await archiveSaveApi(new Request('https://qa'),env)).json()).status,'unavailable');
await archiveSaveApi(new Request('https://qa',{method:'POST',body:JSON.stringify(v)}),env);assert.equal((await (await archiveSaveApi(new Request('https://qa'),env)).json()).status,'ok');
saved=JSON.stringify({...v,checkedAt:now-60});let d=await (await archiveSaveApi(new Request('https://qa'),env)).json();assert.equal(d.status,'stale');assert.equal(d.feeds[0].savedAt,v.feeds[0].savedAt);
saved=JSON.stringify({...v,feeds:v.feeds.map(f=>({...f,savedAt:now-200}))});assert.equal((await (await archiveSaveApi(new Request('https://qa'),env)).json()).status,'attention');console.log('PASS archive confirmation: validation, recent/stale/missing, per-feed timestamps preserved');
