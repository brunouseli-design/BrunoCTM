import assert from 'node:assert/strict';import {fleetMissionApi} from './fleet-mission-api.mjs';
const real=Date.now;Date.now=()=>Date.parse('2027-01-01T10:00:00+01:00');
try{
 const qualityByDay=[];for(let day='2026-11-07';day<='2026-12-31';day=new Date(Date.parse(day+'T12:00:00Z')+86400000).toISOString().slice(0,10))qualityByDay.push({serviceDate:day,archivedFiles:2,validSnapshots:2,collectionEnd:new Date(Date.parse(day+'T00:00:00+01:00')+26*3600000).toISOString()});
 const vehicles=Array.from({length:450},(_,i)=>{const staysByDay={},days={};for(const q of qualityByDay){const at=Date.parse(q.serviceDate+'T08:00:00+01:00')/1000;staysByDay[q.serviceDate]=Array.from({length:3},(_,n)=>({line:String(8+n),first:at+n*3600,last:at+n*3600+1800,km:10,seconds:1800}));days[q.serviceDate]={km:30,observableHours:1.5};}return {label:String(1000+i),type:'DIESEL',staysByDay,days,km:1650,observableHours:82.5,shiftCount:165,lineChanges:110,usedDays:55};});
 const payload={status:'complete',periodStart:'2026-11-07',periodEnd:'2026-12-31',generatedAt:new Date(Date.now()).toISOString(),qualityByDay,vehicles};const body=JSON.stringify(payload);assert(body.length>6000000&&body.length<12000000,body.length);
 let saved;const env={BUCKET:{get:async()=>null,put:async(k,v)=>saved=v}};const r=await fleetMissionApi(new Request('https://qa',{method:'POST',body}),env,[]);assert.equal(r.status,200);assert.equal(JSON.parse(saved).vehicles.length,450);
 const tooLarge=await fleetMissionApi(new Request('https://qa',{method:'POST',headers:{'Content-Length':'12000001'},body:'{}'}),env,[]);assert.equal(tooLarge.status,413);console.log('PASS full-period fleet capacity: 450 vehicles, 55 days, 3 stays/day; '+body.length+' bytes accepted; excessive request rejected');
}finally{Date.now=real;}
