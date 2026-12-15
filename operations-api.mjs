export function validOperations(v,now=Date.now()/1000){
 return v?.schemaVersion===1&&Number.isFinite(v.generatedAt)&&v.generatedAt<=now+60&&v.generatedAt>=now-300&&typeof v.collectorLockHeld==='boolean'&&Array.isArray(v.days)&&v.days.length<=54&&new Set(v.days.map(d=>d.serviceDate)).size===v.days.length&&v.days.every(d=>typeof d.serviceDate==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(d.serviceDate)&&Number.isFinite(Date.parse(d.serviceDate+'T12:00:00Z'))&&new Date(d.serviceDate+'T12:00:00Z').toISOString().slice(0,10)===d.serviceDate&&d.serviceDate>='2026-11-08'&&d.serviceDate<='2026-12-31'&&typeof d.active==='boolean'&&typeof d.stale==='boolean'&&(d.lastCycle===null||Number.isFinite(d.lastCycle)&&d.lastCycle<=now+60))&&Number.isFinite(v.freeBytes)&&v.freeBytes>=0;
}
export async function operationsApi(request,env){
 if(!env?.BUCKET)return Response.json({status:'unavailable'},{status:503});
 const key='operations/current.json';
 if(request.method==='POST'){
  const body=await request.text();if(body.length>16384)return new Response('Too large',{status:413});
  let v;try{v=JSON.parse(body);}catch{return new Response('Invalid JSON',{status:400});}
  if(!validOperations(v))return new Response('Invalid operations',{status:400});
  const old=await env.BUCKET.get(key);if(old&&(await old.json()).generatedAt>v.generatedAt)return Response.json({status:'older_payload_ignored'});
  // Fixed allowlist: no arbitrary process arguments, environment or secrets.
  const clean={schemaVersion:1,generatedAt:v.generatedAt,collectorLockHeld:v.collectorLockHeld,collectionFinished:v.collectionFinished===true,days:v.days.map(d=>({serviceDate:d.serviceDate,active:d.active,stale:d.stale,lastCycle:d.lastCycle,ageSeconds:d.ageSeconds,collectionEnd:d.collectionEnd})),freeBytes:v.freeBytes,memory:{usedBytes:v.memory?.['memory.current']??null,limitBytes:v.memory?.['memory.max']??null,oomKills:v.memory?.events?.oom_kill??null},stopAt:v.stopAt};
  await env.BUCKET.put(key,JSON.stringify(clean));return Response.json({status:'stored'});
 }
 if(request.method!=='GET')return new Response('Method not allowed',{status:405});
 const obj=await env.BUCKET.get(key);if(!obj)return Response.json({status:'unavailable',reason:'Sorveglianza non ancora disponibile'},{headers:{'Cache-Control':'no-store'}});
 const v=await obj.json(),now=Date.now()/1000,stale=now-v.generatedAt>90,active=v.days.filter(d=>d.active),ended=now>v.stopAt||v.collectionFinished===true&&!active.length;
 return Response.json({...v,status:ended?'finished':stale?'stale':!v.collectorLockHeld||active.some(d=>d.stale)?'attention':'ok',monitorStale:stale},{headers:{'Cache-Control':'no-store'}});
}
