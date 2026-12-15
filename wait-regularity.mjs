// Verified evidence registry: facts checked read-only against original archive metadata
// and gzip/protobuf samples with matching SHA256. Never infer feed loss from missing visits.
const wrVerifiedFeedGaps=[{day:'2026-11-26',kind:'vehicle-positions',from:Date.parse('2026-11-26T12:22:26+01:00')/1000,to:Date.parse('2026-11-26T15:33:53+01:00')/1000,emptyAcquisitions:384,verifiedOn:'2026-11-27',basis:'archive_metadata_and_protobuf_sha256'}];
export function wrHasVerifiedFeedAbsence(interval,evidence=wrVerifiedFeedGaps){
 return interval.missing>0&&evidence.some(g=>g.day===interval.day&&g.kind==='vehicle-positions'&&g.basis==='archive_metadata_and_protobuf_sha256'&&Number.isFinite(g.from)&&Number.isFinite(g.to)&&g.to>=g.from&&interval.from<g.to&&interval.to>g.from&&(interval.missingPlannedTimes??[]).some(t=>t>=g.from&&t<=g.to));
}
// Client-side descriptive statistics. No collector, archive or existing API changes.
export function wrDates(from,to,today){
 const valid=d=>/^\d{4}-\d{2}-\d{2}$/.test(d)&&Number.isFinite(Date.parse(d+'T12:00:00Z'))&&new Date(d+'T12:00:00Z').toISOString().slice(0,10)===d;
 if(!valid(from)||!valid(to)||from>to||from<'2026-11-07'||to>'2026-12-31'||to>today)throw Error('Scegli date dal 7 novembre al 31 dicembre 2026, non future, in ordine.');
 const days=[];for(let at=Date.parse(from+'T12:00:00Z');at<=Date.parse(to+'T12:00:00Z');at+=86400000)days.push(new Date(at).toISOString().slice(0,10));return days;
}
export function wrGroups(values,line){const groups=new Map();for(const v of values)for(const r of v.rows??[]){if(r.line!==line)continue;const key=JSON.stringify([String(r.direction??''),r.destination??'']);groups.set(key,{key,direction:String(r.direction??''),destination:r.destination??''});}return [...groups.values()].sort((a,b)=>a.destination.localeCompare(b.destination,'it')||a.direction.localeCompare(b.direction));}
export function wrAnalyze(values,line,group){
 const groups=wrGroups(values,line),selected=groups.find(g=>g.key===group);if(!selected)return {groups,events:[],intervals:[],planned:[],hours:[],mean:null,max:null,ambiguous:0,missing:0};
 const events=[],intervals=[],planned=[];let ambiguous=0,missing=0;
 for(const v of values){
  const rows=(v.rows??[]).filter(r=>r.line===line&&String(r.direction??'')===selected.direction&&(r.destination??'')===selected.destination);
  // Repeated visits to one stop on loops stay separate by occurrence ordinal.
  const visits=new Map();for(const r of rows){if(!visits.has(r.trip))visits.set(r.trip,[]);visits.get(r.trip).push(r.seq);}for(const seqs of visits.values())seqs.sort((a,b)=>a-b);
  const byOccurrence=new Map();for(const r of rows){const occurrence=visits.get(r.trip).indexOf(r.seq)+1;if(!byOccurrence.has(occurrence))byOccurrence.set(occurrence,[]);byOccurrence.get(occurrence).push(r);}
  for(const [occurrence,rs]of byOccurrence){rs.sort((a,b)=>a.planned-b.planned||a.trip.localeCompare(b.trip));const usable=[];
   for(let i=0;i<rs.length;i++){const r=rs[i];if(i&&Number.isFinite(r.planned)&&Number.isFinite(rs[i-1].planned))planned.push({day:v.day,occurrence,from:rs[i-1].planned,to:r.planned,seconds:r.planned-rs[i-1].planned});
    const obs=[...new Map((r.observations??[]).filter(o=>Number.isFinite(o.at)&&o.at<=v.now).map(o=>[o.label+'|'+o.at,o])).values()];
    if(obs.length!==1){obs.length?ambiguous++:missing++;continue;}
    const event={...obs[0],day:v.day,trip:r.trip,seq:r.seq,planned:r.planned,occurrence,index:i};events.push(event);usable.push(event);
   }
   usable.sort((a,b)=>a.at-b.at||a.trip.localeCompare(b.trip));
   for(let i=1;i<usable.length;i++){const a=usable[i-1],b=usable[i],seconds=b.at-a.at;if(seconds<=0)continue;const skipped=Math.max(0,b.index-a.index-1),reordered=b.index<=a.index,issue=!!(v.quality?.requestGaps||v.quality?.unreadableFiles||v.quality?.emptyFiles||v.quality?.staleFiles);
    intervals.push({day:v.day,occurrence,from:a.at,to:b.at,seconds,missing:skipped,missingPlannedTimes:!reordered?rs.slice(a.index+1,b.index).map(r=>r.planned):[],reordered,eligible:!skipped&&!reordered,coverageIssue:issue,partial:!v.complete||v.status!=='ready'||!!v.refreshing,plannedSeconds:b.planned-a.planned,fromTrip:a.trip,toTrip:b.trip});
   }
  }
 }
 const used=intervals.filter(i=>i.eligible),hours=new Map(),fmt=new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Rome',hour:'2-digit',hourCycle:'h23'});
 for(const i of used){const h=fmt.format(new Date(i.from*1000));if(!hours.has(h))hours.set(h,[]);hours.get(h).push(i.seconds);}
 return {groups,events:events.sort((a,b)=>a.at-b.at),intervals:intervals.sort((a,b)=>a.from-b.from),planned,hours:[...hours].map(([hour,x])=>({hour,count:x.length,mean:x.reduce((a,b)=>a+b,0)/x.length,max:Math.max(...x)})).sort((a,b)=>b.mean-a.mean),mean:used.length?used.reduce((s,i)=>s+i.seconds,0)/used.length:null,max:used.length?Math.max(...used.map(i=>i.seconds)):null,ambiguous,missing};
}
