import assert from 'node:assert/strict';
import fs from 'node:fs';
import {execFileSync} from 'node:child_process';
import {vehicleComparison,planProfile} from './vehicle-plan.mjs';
const plan=JSON.parse(fs.readFileSync('vehicle-plan.json'));
const old=JSON.parse(execFileSync('git',['show','9f25c52a2db38810b336dfbfbfa07d039ad4022b:vehicle-plan.json'],{encoding:'utf8'}));
assert.equal(plan.validFrom,old.validFrom);assert.equal(plan.validTo,'2026-12-31');
assert.equal(plan.sourceValidityThroughMonth,'2027-05');
for(const k of Object.keys(old))if(k!=='validTo')assert.deepEqual(plan[k],old[k],k+' non deve cambiare');
const data=day=>({serviceDate:day,now:Date.parse(day+'T12:00:00+01:00')/1000,routes:[]});
const compare=x=>{const {validTo,...rest}=x;return rest;};
for(let day=1;day<=30;day++){
 const date='2026-11-'+String(day).padStart(2,'0');
 assert.deepEqual(compare(vehicleComparison(data(date),plan)),compare(vehicleComparison(data(date),old)));
}
for(let day=1;day<=31;day++){
 const date='2026-12-'+String(day).padStart(2,'0');
 const result=vehicleComparison(data(date),plan);
 assert.equal(typeof result.planned,'number');assert(result.sources.every(s=>s.valid));
 assert.equal(result.planned,result.plannedDedicated+result.sharedCount);
}
for(const date of ['2026-10-31','2027-01-01','2027-05-15'])assert.equal(vehicleComparison(data(date),plan).planned,null);
// Real year-end shifts retain their after-midnight portion under serviceDate 31/12.
const now=Date.parse('2027-01-01T00:01:00+01:00')/1000;
const active=plan.profiles[planProfile('2026-12-31')].shifts.filter(s=>s.start<=86460&&86460<s.end);
assert(active.length>0,'deve esistere una coda reale da controllare');
const night=vehicleComparison({...data('2026-12-31'),now},plan);
assert.equal(night.planned,active.length);assert(night.sources.every(s=>s.valid));
// Existing manual holiday selection remains available; no new calendar rule.
const holiday=vehicleComparison(data('2026-12-25'),plan,'holiday');assert.equal(holiday.selectedProfile,'holiday');
assert.equal(holiday.planned,plan.profiles.holiday.shifts.filter(s=>s.start<=43200&&43200<s.end).length);
assert.equal(planProfile('2026-12-25'),'weekday');
console.log('PASS validità: 30 giornate novembre invarianti; 31 dicembre disponibili; limiti ottobre/gennaio/maggio; coda reale 31/12 oltre mezzanotte; selezione manuale festivo; tutti i dati sorgente invariati.');
