export function validateFleetMission(v,now=Date.now()){
 const day=s=>typeof s==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&new Date(s+'T12:00:00Z').toISOString().slice(0,10)===s;
 const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(now));
 const finite=x=>typeof x==='number'&&Number.isFinite(x)&&x>=0;
 if(v?.status!=='complete'||v.periodStart!=='2026-11-07'||!day(v.periodEnd)||v.periodEnd<v.periodStart||v.periodEnd>=today||v.periodEnd>'2026-12-31'||!Number.isFinite(Date.parse(v.generatedAt))||Date.parse(v.generatedAt)>now+120000)throw Error('Invalid period');
 const days=[];for(let d=v.periodStart;d<=v.periodEnd;d=new Date(Date.parse(d+'T12:00:00Z')+86400000).toISOString().slice(0,10))days.push(d);
 if(!Array.isArray(v.qualityByDay)||v.qualityByDay.length!==days.length)throw Error('Missing days');
 for(let i=0;i<days.length;i++){const q=v.qualityByDay[i];if(q.serviceDate!==days[i]||!finite(q.archivedFiles)||q.archivedFiles<1||!finite(q.validSnapshots)||!Number.isFinite(Date.parse(q.collectionEnd))||Date.parse(q.collectionEnd)>Date.parse(v.generatedAt))throw Error('Unfinished day');}
 if(!Array.isArray(v.vehicles)||v.vehicles.length>1000)throw Error('Invalid vehicles');const seen=new Set();
 for(const r of v.vehicles){if(typeof r.label!=='string'||!(/^(E\d+|\d+)$/i.test(r.label))||seen.has(r.label)||r.type!==(r.label.toUpperCase().startsWith('E')?'BEV':r.label.startsWith('7')?'FILOBUS':r.label.startsWith('9')?'HYDROGEN':'DIESEL'))throw Error('Invalid label');seen.add(r.label);let km=0,seconds=0,count=0,changes=0;if(!r.staysByDay||!r.days||!Object.keys(r.days).length)throw Error('Missing observations');
 for(const [d,stays] of Object.entries(r.staysByDay)){if(!days.includes(d)||!Array.isArray(stays)||stays.length<1||stays.length>1000||!r.days[d])throw Error('Invalid stays');let previous=null;const epoch=Date.parse(d+'T00:00:00+01:00')/1000,end=Date.parse(v.qualityByDay.find(q=>q.serviceDate===d).collectionEnd)/1000;
 for(const t of stays){if(typeof t.line!=='string'||!t.line||t.line.length>80||!finite(t.first)||!finite(t.last)||t.first>t.last||t.first<epoch-3600||t.last>end+120||t.last>Date.parse(v.generatedAt)/1000+120||!finite(t.km)||!finite(t.seconds)||t.seconds>t.last-t.first+1||previous&&(previous.line===t.line||previous.last>t.first))throw Error('Invalid stay');km+=t.km;seconds+=t.seconds;previous=t;}count+=stays.length;changes+=stays.length-1;}
 if(!finite(r.km)||!finite(r.observableHours)||Math.abs(r.km-km)>.02||Math.abs(r.observableHours-seconds/3600)>.002||r.shiftCount!==count||r.lineChanges!==changes||r.usedDays!==Object.keys(r.staysByDay).length||Object.keys(r.days).length!==r.usedDays)throw Error('Totals mismatch');
 }
 return v;
}
export async function fleetMissionApi(request,env,catalog){
 if(request.method==='POST'){
  if(Number(request.headers.get('Content-Length')||0)>12000000)return new Response('Too large',{status:413});const body=await request.text();if(body.length>12000000)return new Response('Too large',{status:413});let v;try{v=validateFleetMission(JSON.parse(body));}catch{return new Response('Invalid fleet analysis',{status:400});}
  const old=await env.BUCKET.get('fleet-mission/latest.json');if(old){const last=await old.json();if(v.periodEnd<last.periodEnd)return new Response('Older period',{status:409});}
  await env.BUCKET.put('fleet-mission/latest.json',JSON.stringify(v));return Response.json({status:'stored',periodEnd:v.periodEnd,vehicles:v.vehicles.length});
 }
 if(request.method!=='GET')return new Response('Method not allowed',{status:405});
 const obj=await env.BUCKET.get('fleet-mission/latest.json');if(!obj)return new Response('Not ready',{status:404});const value=await obj.json();for(const v of value.vehicles){const f=matchFleet(v.label,catalog);v.brand=f?.brand??null;v.model=f?.model??null;v.lengthMeters=f?.lengthMeters??null;v.fleetSource=f?.source??'Non disponibile';}return Response.json(value,{headers:{'Cache-Control':'no-store'}});
}
