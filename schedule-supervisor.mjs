import {spawn as spawnDefault} from 'node:child_process';
import fs from 'node:fs';

const MB=1024*1024;
const CEILING=512*MB;
const HEADROOM=318*MB; // measured child RSS 259MiB + >59MiB for allocator/traffic variation
const STARTUP_DELAY=15000;
const TIMEOUT=160000; // source GET has a 120s timeout; allow bounded parsing/serialization
const successAge=6*3600000;
const retryAge=120000;
export function memorySnapshot(read=fs.readFileSync, parentRss=process.memoryUsage.rss()) {
  const num=p=>{try {const v=Number(read(p,'utf8').trim());return Number.isFinite(v)&&v>0?v:null;}catch{return null;}};
  for (const [live,max] of [['/sys/fs/cgroup/memory.current','/sys/fs/cgroup/memory.max'],['/sys/fs/cgroup/memory/memory.usage_in_bytes','/sys/fs/cgroup/memory/memory.limit_in_bytes']]) {
    const n=num(live), c=num(max); if(n!=null)return {used:Math.max(n,parentRss),limit:Math.min(c??CEILING,CEILING),source:'cgroup'};
  }
  return {used:parentRss,limit:CEILING,source:'rss-only'};
}
export function scheduleCoordinator({
  dir, serviceDay, file, log=console.log, spawn=spawnDefault, now=Date.now,
  setT=setTimeout, clearT=clearTimeout, setI=setInterval, clearI=clearInterval, memory=memorySnapshot, exists=fs.existsSync,
  version=f=>{try{return fs.statSync(f,{bigint:true}).mtimeNs;}catch{return null;}},
  headroom=HEADROOM, onSuccess=()=>{}, timeout=TIMEOUT,
}) {
  let active=null, completedDay=null, lastSuccess=0, lastTry=-Infinity, phase='initializing', detail=null, foregroundBusy=false, stopActive=null, activeDone=null;
  const schedule=g=>file('schedule/'+g+'.json');
  function status(){const g=serviceDay();return {date:g,ready:exists(schedule(g)),phase,detail,lastSuccess:completedDay===g?new Date(lastSuccess).toISOString():null};}
  function refresh({force=false}={}) {
    const g=serviceDay(), t=now();
    if(active) return Promise.resolve('running');
    if(foregroundBusy)return Promise.resolve('foreground_busy');
    if(t-lastTry<retryAge) return Promise.resolve('backoff');
    if(!force&&completedDay===g&&t-lastSuccess<successAge&&exists(file('schedule/'+g+'.json'))) return Promise.resolve('current');
    const mem=memory();
    if(mem.source!=='cgroup'||mem.limit-mem.used<headroom) {
      phase='deferred';detail=mem.source!=='cgroup'?'cgroup_unavailable':'ram_headroom';
      lastTry=t;log('orario rinviato: RAM insufficiente',mem.source,Math.round(mem.used/MB));
      return Promise.resolve('deferred');
    }
    const before=version(schedule(g));
    const base=Date.parse(g+'T12:00:00Z');
    const days=[-1,0,1].map(k=>new Date(base+k*86400000).toISOString().slice(0,10));
    lastTry=t;phase='refreshing';detail=null;
    const completed=new Promise(resolve=>{
      let p;
      try{p=spawn(process.execPath,['--max-old-space-size=160','--expose-gc','orario-cli.mjs',dir,...days],{stdio:'inherit'});}
      catch(e){phase='error';detail='spawn';log('orario errore avvio',e.code??e.name);resolve('failed');return;}
      active=p;
      let done=false, endReason=null;
      const stop=reason=>{if(!done&&!endReason){endReason=reason;p.kill('SIGKILL');}};
      stopActive=stop;
      const timer=setT(()=>stop('timeout'),timeout);
      const monitor=setI(()=>{const m=memory(); if(m.source!=='cgroup'||m.limit-m.used<70*MB)stop(m.source!=='cgroup'?'cgroup_unavailable':'ram_runtime');},250);
      function end(code,signal) {
        if(done)return;done=true;clearT(timer);clearI(monitor);active=null;stopActive=null;activeDone=null;
        if(!endReason&&code===0&&exists(schedule(g))&&version(schedule(g))!==before) {
          completedDay=g;lastSuccess=now();phase='current';detail=null;log('orario aggiornato',days.join(' '));onSuccess();resolve('ok');
        } else {phase='error';detail=endReason??(code===0?'new_timetable_missing':'child_failed');log('orario non aggiornato',code,signal??'',detail);resolve('failed');}
      }
      p.once('error',e=>end('spawn:'+String(e.code??e.name)));
      p.once('exit',end);
    });
    if(active)activeDone=completed;
    return completed;
  }
  async function foreground() {
    if(foregroundBusy || (activeDone && !status().ready)) return null;
    foregroundBusy=true;
    const release=()=>{foregroundBusy=false;};
    if(activeDone) {
      const completed=activeDone;stopActive?.('foreground_priority');
      let timer;
      const settled=await Promise.race([completed.then(()=>true),new Promise(resolve=>{timer=setT(()=>resolve(false),5000);})]);
      clearT(timer);
      if(!settled){release();return null;}
    }
    return release;
  }
  return {refresh, status, foreground, startupDelay:STARTUP_DELAY};
}
