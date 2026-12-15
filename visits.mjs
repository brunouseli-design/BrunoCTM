const VISIT_OWNER='bruno.useli@gmail.com';
const VISIT_PREFIX='visitor-sessions/v1/';
const visitNoStore={'Cache-Control':'private, no-store','Content-Type':'application/json'};
const visitOwner=req=>req.headers.get('oai-authenticated-user-email')?.toLowerCase()===VISIT_OWNER;
async function visitorHash(req){
 const id=req.headers.get('oai-authenticated-user-id')||req.headers.get('oai-authenticated-user-email')?.toLowerCase();
 if(!id)return null;
 return [...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(id)))].map(x=>x.toString(16).padStart(2,'0')).join('');
}
export async function visitEvent(request,env,now=Date.now()){
 if(request.method!=='POST')return new Response('Method not allowed',{status:405});
 const origin=request.headers.get('Origin');if(origin&&origin!==new URL(request.url).origin)return new Response('Forbidden',{status:403});
 if(visitOwner(request))return new Response(null,{status:204,headers:visitNoStore});
 const who=await visitorHash(request);if(!who)return new Response('Forbidden',{status:403});
 const raw=await request.text();if(raw.length>1024)return new Response('Too large',{status:413});
 let input;try{input=JSON.parse(raw);}catch{return new Response('Invalid JSON',{status:400});}
 if(!['start','pulse','end'].includes(input.event)||typeof input.visible!=='boolean')return new Response('Invalid event',{status:400});
 let row,key;
 if(input.event==='start'){
  const id=crypto.randomUUID();key=VISIT_PREFIX+id+'.json';row={id,who,start:now,last:now,visible:input.visible,activeSeconds:0,ended:false,approximate:false};
 }else{
  if(typeof input.id!=='string'||!(/^[0-9a-f-]{36}$/i.test(input.id)))return new Response('Invalid session',{status:400});
  key=VISIT_PREFIX+input.id+'.json';const obj=await env.BUCKET.get(key);if(!obj)return new Response('Session unavailable',{status:404});
  row=await obj.json();if(row.who!==who)return new Response('Forbidden',{status:403});
  if(row.ended)return Response.json({id:row.id,ended:true},{headers:visitNoStore});
  const delta=Math.max(0,(now-row.last)/1000);
  if(delta>60)row.approximate=true;
  if(row.visible)row.activeSeconds+=Math.min(60,delta);
  row.last=Math.max(row.last,now);row.visible=input.visible;row.ended=input.event==='end';
 }
 await env.BUCKET.put(key,JSON.stringify(row),{customMetadata:{start:String(row.start),last:String(row.last),active:String(Math.round(row.activeSeconds)),ended:String(row.ended),approximate:String(row.approximate)},httpMetadata:{contentType:'application/json'}});
 return Response.json({id:row.id},{headers:visitNoStore});
}
const visitEsc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const visitWhen=t=>new Date(t).toLocaleString('it-IT',{timeZone:'Europe/Rome',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
const visitDuration=s=>{s=Math.max(0,Math.floor(s));return Math.floor(s/3600)+' h '+Math.floor(s%3600/60)+' min '+s%60+' s';};
export async function visitsPage(request,env,now=Date.now()){
 if(!visitOwner(request))return new Response('Accesso riservato al proprietario',{status:403});
 const rows=[];let cursor;do{const page=await env.BUCKET.list({prefix:VISIT_PREFIX,limit:1000,cursor,include:['customMetadata']});for(const o of page.objects){const m=o.customMetadata;if(m?.start)rows.push({start:Number(m.start),last:Number(m.last),active:Number(m.active),ended:m.ended==='true',approximate:m.approximate==='true'});}cursor=page.truncated?page.cursor:undefined;}while(cursor);
 // Preserve earlier guest visits, whose duration was never collected. Owner records are excluded.
 let legacy=0;cursor=undefined;do{const page=await env.BUCKET.list({prefix:'visits/',limit:1000,cursor});for(const o of page.objects){if(o.key.split('/')[2]!=='guest')continue;legacy++;if(rows.length<500){const obj=await env.BUCKET.get(o.key);if(obj){const at=Date.parse(await obj.text());if(Number.isFinite(at))rows.push({start:at,legacy:true});}}}cursor=page.truncated?page.cursor:undefined;}while(cursor);
 const count=rows.filter(r=>!r.legacy).length+legacy;
 rows.sort((a,b)=>b.start-a.start);const visible=rows.slice(0,500);
 return new Response(`<!doctype html><html lang="it"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>CTM SpA · Accessi riservati</title><style>body{font:16px/1.6 system-ui;background:#f3f6f7;color:#17313d;margin:0;padding:24px}main{max-width:1100px;margin:auto;background:white;padding:28px;border-radius:16px}strong{color:#087c78;font-size:32px}td,th{text-align:left;padding:12px;border-bottom:1px solid #ddd;vertical-align:top}table{width:100%;border-collapse:collapse}.scroll{overflow:auto}small{display:block;color:#617484}a{color:#087c78}td:first-child{white-space:nowrap}@media(max-width:600px){body{padding:12px}main{padding:18px}td,th{padding:8px}}</style></head><body><main><h1>CTM SpA · Accessi degli utenti autorizzati</h1><p>Consultazione riservata a Bruno Useli · accessi del proprietario esclusi.</p><p><strong>${count}</strong> visite registrate degli altri utenti autorizzati</p><p>Orari di Cagliari · Europe/Rome. Una nuova apertura o ricarica completa della dashboard avvia una visita.</p><div class="scroll"><table><thead><tr><th>Ingresso</th><th>Ultimo riscontro</th><th>Durata rilevata con pagina visibile</th><th>Stato</th></tr></thead><tbody>${visible.map(r=>`<tr><td>${visitEsc(visitWhen(r.start))}</td><td>${r.legacy?'—':visitEsc(visitWhen(r.last))}</td><td>${r.legacy?'Non rilevata':visitDuration(r.active)}${r.approximate?'<small>Interruzioni nella misura</small>':''}</td><td>${r.legacy?'Accesso precedente alla misura della durata':r.ended?'Terminata':now-r.last<=75000?'Aperta · ultimo segnale recente':'Interrotta o senza nuovi segnali'}</td></tr>`).join('')||'<tr><td colspan="4">Nessun accesso degli altri utenti autorizzati registrato.</td></tr>'}</tbody></table></div>${count>500?'<p>Sono mostrate le ultime 500 visite.</p>':''}<p>La durata viene aggiornata da segnali della pagina ogni 30 secondi e quando cambia visibilità. Il tempo in schede nascoste non viene sommato. Chiusure improvvise, rete assente o sospensione del dispositivo rendono la misura incompleta; l’ultimo riscontro non è un orario di uscita certificato. Le schede aperte contemporaneamente restano visite distinte: le durate non sono tempo unico per persona.</p><p>Non misura attenzione, lettura o studio. I tuoi accessi non vengono più registrati né visualizzati. Per gli accessi precedenti a questa modifica la durata non è ricostruibile. Non vengono memorizzati IP, email o nominativi; solo identificativi tecnici e tempi.</p><p><a href="/visite-riservate">Aggiorna accessi</a> · <a href="/">Dashboard</a></p></main></body></html>`,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'private, no-store'}});
}
