export function planRoute(label,aliases={}){const raw=String(label).trim().toUpperCase();return aliases[raw]??raw.replace(/^0+/,'');}
export function planProfile(day){const n=new Date(day+'T12:00:00Z').getUTCDay();return n===0?'holiday':n===6?'saturday':'weekday';}
function planEpoch(day){const zero=Date.parse(day+'T00:00:00Z'),hour=Number(new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Rome',hour:'2-digit',hourCycle:'h23'}).format(zero));return zero/1000-hour*3600;}
export function vehicleComparison(data,plan,override=null){
 const manual=['weekday','saturday','holiday'].includes(override)?override:null;const scopes=[{serviceDate:data.serviceDate,vehicles:data.routes.flatMap(r=>r.vehicles)},...(data.previousService?[data.previousService]:[])],byRoute={},shared=[],active=[],sources=[],identities=new Set(),seen=new Set();let unavailable=false;
 const route=id=>byRoute[id]??={id,plannedDedicated:0,shared:[],observed:0,origins:{}};
 for(let index=0;index<scopes.length;index++){
  const scope=scopes[index],day=scope.serviceDate,valid=day>=plan.validFrom&&day<=plan.validTo,profile=index===0&&manual?manual:planProfile(day);sources.push({serviceDate:day,profile,sheet:plan.profiles[profile]?.sheet,valid});if(!valid){unavailable=true;continue;}
  const clock=data.now-planEpoch(day);
  for(const shift of plan.profiles[profile].shifts){if(!(shift.start<=clock&&clock<shift.end))continue;const key=day+'|'+shift.tm;if(seen.has(key))continue;seen.add(key);const ids=[...new Set(shift.sourceLine.split(/\s+/).map(x=>planRoute(x,plan.routeAliases)))];const item={...shift,key,serviceDate:day,routes:ids};active.push(item);
   if(ids.length===1){const r=route(ids[0]);r.plannedDedicated++;const o=r.origins[day]??={plannedDedicated:0,observed:0};o.plannedDedicated++;}
   else{shared.push(item);for(const id of ids)route(id).shared.push({key,label:ids.join(' / '),serviceDate:day,tm:shift.tm});}
  }
 }
 for(const scope of scopes)for(const v of scope.vehicles??[]){const id=v.id?'id:'+v.id:v.label?'label:'+v.label:scope.serviceDate+'|'+v.trip;if(identities.has(id))continue;identities.add(id);const r=route(v.route);r.observed++;const o=r.origins[scope.serviceDate]??={plannedDedicated:0,observed:0};o.observed++;}
 return {now:data.now,planned:unavailable?null:active.length,plannedKnown:active.length,plannedDedicated:active.length-shared.length,sharedCount:shared.length,sharedGroups:shared,observed:identities.size,routes:byRoute,sources,sourceFile:plan.sourceFile,sha256:plan.sha256,validFrom:plan.validFrom,validTo:plan.validTo,definition:plan.definition,profileRule:plan.profileRule,selectedProfile:sources[0]?.profile,override:manual};
}
