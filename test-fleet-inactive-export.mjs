import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const context={TextEncoder,Date,Intl,Blob,setTimeout:fn=>fn(),esc:s=>String(s),out:null};
const src=fs.readFileSync('fleet-inactivity-client.js','utf8');
const html=fs.readFileSync('fleet-analysis.html','utf8');
const js=html.match(/<script>([\s\S]*?)<\/script>/)[1];
const dashboard=fs.readFileSync('dashboard.html','utf8');
vm.createContext(context);
vm.runInContext(src+'\n'+js.slice(js.indexOf('function missionUsageCell'),js.indexOf('function fleetMissionSort')),context);
const days=Array.from({length:15},(_,i)=>'2026-11-'+String(i+7).padStart(2,'0'));
const vehicle=(label,type,last,extra=[])=>({label,type,staysByDay:Object.fromEntries([...extra,last].map(d=>[d,[{last:Date.parse(d+'T22:45:00Z')/1000}]]))});
const data={status:'complete',periodStart:days[0],periodEnd:days.at(-1),generatedAt:'2026-11-22T06:00:00Z',qualityByDay:days.map(serviceDate=>({serviceDate,validSnapshots:20,emptySnapshots:1,matchedTargetEntities:10})),vehicles:[
 vehicle('E710','BEV',days[7],[days[0],days[3]]), // exactly 7
 vehicle('E711','BEV',days[8]), // 6
 vehicle('E712','BEV',days[5]), // 9, first in export
 vehicle('E713','BEV',days[14],[days[0]]), // back in service
 vehicle('701','FILOBUS',days[7]),
 vehicle('900','HYDROGEN',days[6]),
 vehicle('401','DIESEL',days[0]),
 {label:'402',type:'DIESEL',staysByDay:{}}
]};
function list(d){return JSON.parse(JSON.stringify(context.missionInactiveSheets(d)));}
const report=list(data);
assert.equal(report.count,5);
assert.deepEqual(report.sheets.map(s=>s.name),['Riepilogo','FILOBUS','BEV','IDROGENO','DIESEL']);
assert.deepEqual(report.sheets[2].rows.slice(1).map(r=>[r[0],r[1],r[2],r[4],r[5]]),[['E712',9,'12/11/2026',1,'21/11/2026'],['E710',7,'14/11/2026',3,'21/11/2026']]);
for(const v of data.vehicles){
 const red=context.missionUsageCell(v,data).includes('class="mission-inactive"');
 assert.equal(report.sheets.slice(1).flatMap(s=>s.rows.slice(1)).some(r=>r[0]===v.label),red);
}
const missing=structuredClone(data);missing.qualityByDay.pop();assert.equal(list(missing).count,0);
const empty=structuredClone(data);empty.qualityByDay.at(-1).emptySnapshots=20;assert.equal(list(empty).count,0);
const changed=structuredClone(data);changed.periodEnd=days[13];assert.equal(list(changed).sheets[2].rows.some(r=>r[0]==='E710'),false);
assert.match(dashboard,/id="fleetInactiveExport" disabled>Esporta dati/);assert.match(dashboard,/downloadMissionInactive\(fleetMissionExportData\)/);assert.match(html,/downloadMissionInactive\(data\)/);
let blob,clicked=false,removed=false,revoked=false;const a={click(){clicked=true},remove(){removed=true}};
context.document={createElement:()=>a,body:{appendChild:n=>assert.equal(n,a)}};
context.URL={createObjectURL:b=>(blob=b,'blob:test'),revokeObjectURL:u=>{assert.equal(u,'blob:test');revoked=true}};
assert.equal(context.downloadMissionInactive(data),5);assert(clicked&&removed&&revoked);
assert.equal(a.download,'CTM_mezzi_rossi_2026-11-21.xlsx');assert.equal(blob.type,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
const bytes=Buffer.from(await blob.arrayBuffer());assert.equal(bytes.readUInt32LE(0),0x04034b50);
if(process.argv[2])fs.writeFileSync(process.argv[2],bytes);
console.log('PASS export: 4 trazioni, 5 matricole, parità colori, soglia 6/7/9 giorni, rientro, copertura mancante/vuota, riferimento, ordinamento, download XLSX');
// Exercise the actual dashboard event path using the API response and DOM doubles.
const script=dashboard.match(/<script>\/\* FLEET_INACTIVITY_CLIENT \*\/[\s\S]*?<\/script>/)[0].slice(8,-9).replace('/* FLEET_INACTIVITY_CLIENT */',src);
const elements=new Map(['fleetMissionTotal','fleetMissionInactive','fleetMissionEffective','fleetMissionPeriod','fleetMissionRefresh','fleetInactiveExport','fleetInactiveExportStatus'].map(id=>[id,{disabled:id==='fleetInactiveExport',textContent:''}]));
const tractionButtons=['FILOBUS','BEV','HYDROGEN','DIESEL'].map(type=>({dataset:{missionType:type},counts:Object.fromEntries(['total','inactive','effective'].map(k=>[k,{textContent:''}])),querySelector(selector){return this.counts[selector.match(/=([a-z]+)\]/)[1]];}}));
const mainContext={Date,Intl,TextEncoder,Blob,setTimeout:fn=>fn(),setInterval:()=>{},URL:context.URL,fetch:async()=>({ok:true,json:async()=>data}),document:{getElementById:id=>elements.get(id),querySelectorAll:()=>tractionButtons,createElement:()=>a,body:{appendChild(){}}}};
vm.createContext(mainContext);await vm.runInContext(script+'\nrefreshFleetMissionPeriod()',mainContext);
assert.equal(elements.get('fleetInactiveExport').disabled,false);
assert.equal(elements.get('fleetMissionPeriod').textContent,'07/11/2026 – 21/11/2026');
elements.get('fleetInactiveExport').onclick();
assert.match(elements.get('fleetInactiveExportStatus').textContent,/5 matricole rosse esportate · riferimento 21\/11\/2026/);
assert.equal(a.download,'CTM_mezzi_rossi_2026-11-21.xlsx');
console.log('PASS: dashboard button enables after loaded response, uses same displayed archive date and downloads all four tractions');

assert.equal(elements.get('fleetMissionTotal').textContent,'8');
assert.equal(elements.get('fleetMissionInactive').textContent,'5');
assert.equal(elements.get('fleetMissionEffective').textContent,'3');
for(const [type,total,red,eff] of [['FILOBUS',1,1,0],['BEV',4,2,2],['HYDROGEN',1,1,0],['DIESEL',2,1,1]]){
 const b=tractionButtons.find(b=>b.dataset.missionType===type);
 assert.deepEqual(Object.values(b.counts).map(x=>Number(x.textContent)),[total,red,eff]);
}
for(const d of [data,missing,empty,changed,{...data,vehicles:[]}]){
 const c=mainContext.missionFleetCounts(d),report=mainContext.missionInactiveSheets(d);
 assert.equal(c.inactive,report.count);assert.equal(c.effective,c.total-c.inactive);
 for(const [i,type] of ['FILOBUS','BEV','HYDROGEN','DIESEL'].entries()){
  const x=c.byType[type];assert.equal(x.inactive,report.sheets[i+1].rows.length-1);
  assert.equal(x.effective,x.total-x.inactive);
 }
}
console.log('PASS: total/reds/effective for all tractions, exact agreement with Excel and absence threshold, empty and incomplete windows');
