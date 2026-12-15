const shClockFormat=new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Rome',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
export function shWithinTime(at,time){
 if(!time)return true;if(!/^([01]\d|2[0-3]):[0-5]\d$/.test(time)||!Number.isFinite(at))return false;
 const parts=Object.fromEntries(shClockFormat.formatToParts(new Date(at*1000)).map(p=>[p.type,p.value]));
 const [hour,minute]=time.split(':').map(Number),clock=Number(parts.hour)*3600+Number(parts.minute)*60+Number(parts.second),delta=Math.abs(clock-hour*3600-minute*60);
 return Math.min(delta,86400-delta)<=900;
}
export function shRowsForTime(rows,line,time){
 return rows.filter(r=>!line||r.line===line).map(r=>!time?r:{...r,observations:(r.observations??[]).filter(o=>shWithinTime(o.at,time))}).filter(r=>!time||shWithinTime(r.planned,time)||r.observations.length);
}
