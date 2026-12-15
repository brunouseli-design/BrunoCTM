import assert from 'node:assert/strict';import fs from 'node:fs';import vm from 'node:vm';import worker from './worker/index.js';import {gpsVehicleReferences} from './gps-line-lengths.mjs';
const catalog=JSON.parse(fs.readFileSync('gps-line-lengths.json'));const nn=catalog.lines[0];assert.equal(gpsVehicleReferences('NN',catalog).length,1);assert.deepEqual(gpsVehicleReferences('M',catalog),[]);
for(const change of [x=>x.complete=false,x=>x.audit.checkedStateSha256='bad',x=>x.variants[0].verifiedLegs=23]){const bad=structuredClone(catalog);change(bad.lines[0]);assert.deepEqual(gpsVehicleReferences('NN',bad),[]);}
const multi=structuredClone(catalog);multi.lines[0].variants.push({...nn.variants[0],label:'Ritorno',mapPath:'/altro'});assert.equal(gpsVehicleReferences('NN',multi).length,2);
const source=fs.readFileSync('gps-map-vehicle.js','utf8');const ctx={};vm.createContext(ctx);vm.runInContext(source.split('const vehicleParams=')[0],ctx);
const xy=ctx.verifiedVehiclePoint(39.217,9.114,nn.variants[0].projection);assert(xy[0]>0&&xy[0]<930&&xy[1]>0&&xy[1]<1060);assert.equal(ctx.verifiedVehiclePoint(NaN,9,nn.variants[0].projection),null);
// Position is projected directly, including when outside the route viewport.
assert(ctx.verifiedVehiclePoint(39.3,9.2,nn.variants[0].projection)[0]>930);
const page=await worker.fetch(new Request('https://test/lunghezze-gps/NN?lat=39.217&lon=9.114&label=E12'),{});assert.equal(page.status,200);const html=await page.text();assert(html.includes('vehicle-gps-position'));assert(html.includes('8813108'));assert(html.includes('textContent=vehicleParams'));
const dash=fs.readFileSync('dashboard.html','utf8');assert(dash.includes('vehicleMap(v,id)'));assert(dash.includes('gpsVehicleReferences(line??v.route,GPS_LINE_LENGTHS)'));
console.log('PASS riferimento mezzi: audit/completamento, varianti distinte, proiezione GPS senza snapping, mappa e overlay serviti, collegamento dal dettaglio linea.');
