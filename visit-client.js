// Session timing excludes owner server-side. This script never reads the visitor identity.
(()=>{
 let id=null,disabled=false,busy=false,pending=false,ended=false;
 const endpoint='/api/visit-event';
 async function pulse(event='pulse'){
  if(disabled||ended)return;if(busy){pending=true;return;}busy=true;
  try{
   const r=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({event:id?event:'start',id,visible:document.visibilityState==='visible'}),cache:'no-store',keepalive:true});
   if(r.status===204){disabled=true;return;}
   if(r.ok){id=(await r.json()).id;}else if(r.status===404){id=null;}
  }catch{}finally{busy=false;if(pending){pending=false;pulse();}}
 }
 pulse();setInterval(()=>{if(document.visibilityState==='visible')pulse();},30000);
 document.addEventListener('visibilitychange',()=>pulse());
 addEventListener('pagehide',()=>{if(!disabled&&id){navigator.sendBeacon(endpoint,new Blob([JSON.stringify({event:'end',id,visible:false})],{type:'application/json'}));ended=true;}});
 addEventListener('pageshow',e=>{if(e.persisted){id=null;ended=false;pulse();}});
})();
