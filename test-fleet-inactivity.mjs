import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const h=fs.readFileSync('fleet-analysis.html','utf8');
const js=h.match(/<script>([\s\S]*?)<\/script>/)[1];
new vm.Script(js);
const ctx={esc:s=>String(s).replaceAll('<','&lt;')};vm.createContext(ctx);
vm.runInContext(fs.readFileSync('fleet-inactivity-client.js','utf8')+'\n'+js.slice(js.indexOf('function missionUsageCell'),js.indexOf('function fleetMissionSort')),ctx);
const makeDay=i=>'2026-11-'+String(i).padStart(2,'0');
const dataset={periodStart:makeDay(7),periodEnd:makeDay(20),qualityByDay:Array.from({length:14},(_,i)=>({serviceDate:makeDay(i+7),validSnapshots:100,emptySnapshots:5,matchedTargetEntities:100}))};
const vehicle=(...days)=>({label:'E642',staysByDay:Object.fromEntries(days.map(i=>[makeDay(i),[{},{}]]))});
for(const [last,red] of [[20,false],[14,false],[13,true],[12,true],[7,true]]){
 const v=vehicle(7,last);
 assert.equal(ctx.missionUsageStatus(v,dataset).inactive,red);
 assert.equal(ctx.missionUsageStatus(v,dataset).days,last===7?1:2);
 assert.equal(ctx.missionUsageCell(v,dataset).includes('class="mission-inactive"'),red);
}
const v=vehicle(7,13);const missing=structuredClone(dataset);missing.qualityByDay.pop();
assert.equal(ctx.missionUsageStatus(v,missing).inactive,false);assert.equal(ctx.missionUsageStatus(v,missing).unknown,true);
const empty=structuredClone(dataset);empty.qualityByDay.at(-1).emptySnapshots=100;assert.equal(ctx.missionUsageStatus(v,empty).inactive,false);
const zero=structuredClone(dataset);zero.qualityByDay.at(-1).matchedTargetEntities=0;assert.equal(ctx.missionUsageStatus(v,zero).inactive,false);
assert.equal(ctx.missionUsageStatus(vehicle(7,13,21),dataset).days,2);
assert.equal(ctx.missionUsageStatus(vehicle(),dataset).inactive,false);
const actual=JSON.parse(js.match(/let data=(.*?);let type=/s)[1]);
for(const v of actual.vehicles){assert.equal(ctx.missionUsageStatus(v,actual).days,v.usedDays);}
console.log('PASS: 6/7/8-day boundary, day counts, return to service, missing/empty/unmatched archive, future excluded, 178 historic fixture rows');
