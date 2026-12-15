export function offRouteSummary(data,now=Date.now()/1000){
 const available=Boolean(data&&Number.isFinite(data.now)&&now-data.now<=120&&data.now<=now+60&&data.feeds?.['vehicle-positions']?.fresh&&data.routeWindow?.rule==='ciusa-arrival-dwell-600-v1'&&data.routeWindow.available);
 const all=[...(data?.routes??[]).flatMap(r=>r.vehicles??[]),...(data?.previousService?.vehicles??[])],seen=new Map();
 for(const v of all){const key=v.id||v.label;if(!key||!Number.isFinite(v.age)||v.age+Math.max(0,now-data.now)>120)continue;const old=seen.get(key);if(!old||v.age<old.age)seen.set(key,v);}
 const vehicles=available?[...seen.values()].filter(v=>{const w=v.routeWindow;return w?.criteriaVersion==='ciusa-arrival-dwell-600-v1'&&w.status==='depot_indication'&&w.flagged&&Number.isFinite(w.arrivalAt)&&w.continuousDepotSeconds>=600&&w.samples>=3&&now-w.lastObservation<=90&&w.lastObservation<=now;}):[];
 return {available,total:seen.size,vehicles:vehicles.sort((a,b)=>String(a.route).localeCompare(String(b.route),'it',{numeric:true})||String(a.label).localeCompare(String(b.label),'it',{numeric:true})),reason:data?.routeWindow?.reason??'Dati GPS non disponibili o non recenti.'};
}
