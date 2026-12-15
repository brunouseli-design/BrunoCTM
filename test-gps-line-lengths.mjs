import assert from 'node:assert/strict';import fs from 'node:fs';import crypto from 'node:crypto';
import {gpsLineLengthRows} from './gps-line-lengths.mjs';
const catalog=JSON.parse(fs.readFileSync('gps-line-lengths.json'));const nn=catalog.lines.find(x=>x.line==='NN');assert.equal(nn.variants.length,1);const v=nn.variants[0];assert.equal(v.verifiedLegs,24);assert.equal(v.requiredLegs,24);assert.equal(v.noncoincidentJoins,0);assert.equal(crypto.createHash('sha256').update(fs.readFileSync(v.mapFile)).digest('hex'),v.mapSha256);
assert.match(gpsLineLengthRows('NN',catalog),/7,020 km/);assert.match(gpsLineLengthRows('NN',catalog),/href="\/lunghezze-gps\/NN"/);assert.equal(gpsLineLengthRows('M',catalog),'');
for(const mutate of [x=>x.complete=false,x=>x.audit.passed=false,x=>x.audit.checkedStateSha256='other',x=>x.variants[0].verifiedLegs=23,x=>x.variants[0].noncoincidentJoins=1]){const bad=structuredClone(catalog);mutate(bad.lines[0]);assert.equal(gpsLineLengthRows('NN',bad),'');}
const multi=structuredClone(catalog);multi.lines[0].variants.push({...v,label:'Variante distinta',mapPath:'/lunghezze-gps/NN-variante'});assert.equal((gpsLineLengthRows('NN',multi).match(/<tr/g)||[]).length,2);
console.log('PASS lunghezze GPS: NN completa 24/24, SHA mappa, 7,020 km, link corretto, incomplete escluse, audit diverso escluso, varianti separate.');
