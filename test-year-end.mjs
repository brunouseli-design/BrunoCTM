import assert from 'node:assert/strict';import fs from 'node:fs';
import {stopHistoryApi,stopHistoryPlan} from './stop-history.mjs';import {lineUsageApi,lineCrossingsWork} from './line-usage.mjs';import {addressWindow} from './address-history.mjs';
const actual=Date.now;Date.now=()=>Date.parse('2027-01-01T10:00:00+01:00');
try{
 const day='2026-12-31',epoch=Date.parse(day+'T00:00:00+01:00')/1000;
 const schedule={date:day,baseEpoch:epoch,trips:{T:{r:'8',s:[[1,'A',90000,90000]]}},stops:{A:{name:'Fermata notturna'}}};
 const mem=new Map([['schedule/'+day+'.json',JSON.stringify(schedule)],['fleet-mission/latest.json',JSON.stringify({periodStart:'2026-11-07',periodEnd:day,vehicles:[],qualityByDay:[]})]]);
 const env={BUCKET:{get:async k=>mem.has(k)?{json:async()=>JSON.parse(mem.get(k))}:null,put:async(k,v)=>mem.set(k,v),list:async()=>({objects:[]})}};
 assert.equal((await stopHistoryApi(new Request('https://qa?day='+day),env,schedule)).status,200);
 const visits=stopHistoryPlan(schedule,'A',Infinity);assert.equal(visits[0].planned,epoch+90000);assert.equal(new Date(visits[0].planned*1000).toISOString().slice(0,10),'2027-01-01');
 assert.equal((await lineUsageApi(new Request('https://qa?line=8&day='+day),env,schedule)).status,200);
 assert.equal((await lineCrossingsWork(new Request('https://qa',{method:'POST',body:JSON.stringify({schema:1,day,status:'day_complete',generatedAt:Date.now()/1000,quality:{}})}),env)).status,200);
 assert.equal(addressWindow(day,'23:55').end-addressWindow(day,'23:55').center,900);
 assert.throws(()=>addressWindow('2027-01-01','01:00'));
 for(const date of ['2027-01-01','2026-12-32','2026-11-31'])assert.equal((await stopHistoryApi(new Request('https://qa?day='+date),env,schedule)).status,400);
 for(const f of ['dashboard.html','stop-history-client.js','address-history-client.js','line-usage-client.js','fleet-analysis.html','fleet-mission-api.mjs','line-usage.mjs','stop-history.mjs','address-history.mjs','operations-api.mjs'])assert(!fs.readFileSync(f,'utf8').includes('2026-12-06'),f);
 console.log('PASS year end: Dec31 query/write acceptance; Jan1 overnight retained; future/out-of-period rejected; UI and API caps aligned');
}finally{Date.now=actual;}
