(()=>{
const el=id=>document.getElementById(id),form=el('vehicleUsageForm');if(!form)return;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dayNow=()=>new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const maxDay=()=>dayNow()<'2026-12-31'?dayNow():'2026-12-31',date=el('vehicleUsageDay');date.max=maxDay();date.value=date.max;
const time=t=>Number.isFinite(t)?new Date(t*1000).toLocaleTimeString('it-IT',{timeZone:'Europe/Rome',hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—';
const duration=n=>Number.isFinite(n)?Math.floor(n/3600)+' h '+String(Math.floor(n%3600/60)).padStart(2,'0')+' min':'—';const km=n=>Number.isFinite(n)?n.toLocaleString('it-IT',{minimumFractionDigits:2,maximumFractionDigits:2}):'—';
let controller=null,ticket=0,active=null,followToday=true,busy=false,polling=true;
const fullTime=t=>Number.isFinite(t)?new Date(t*1000).toLocaleString('it-IT',{timeZone:'Europe/Rome',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}):'—';
function display(d){
 el('vehicleUsagePeriod').textContent='';
 polling=d.today||!d.complete||d.status==='error';
 const observed=t=>{if(!Number.isFinite(t))return '—';const civil=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(t*1000));return time(t)+(civil!==d.day?' ('+civil.slice(8,10)+'/'+civil.slice(5,7)+')':'');};
 const v=d.vehicle,stays=d.stays||[],label=v?.label||d.label,dayLabel=new Date(d.day+'T12:00:00Z').toLocaleDateString('it-IT',{day:'numeric',month:'long',year:'numeric',timeZone:'Europe/Rome'});
 el('vehicleUsageTitle').textContent='Matricola '+label+' · '+dayLabel+(d.today?' · giornata in corso':'');
 let status=d.status==='processing'?'Analisi in corso':d.status==='queued'?'Giornata in attesa di analisi':d.status==='error'?'Analisi sospesa: '+(d.error||'lettura non riuscita'):'Ultima elaborazione: '+fullTime(d.generatedAt);
 if(d.progress)status+=' · '+d.progress.done+'/'+d.progress.total+' acquisizioni';if(d.refreshing)status+=' · aggiornamento richiesto';if(!d.readerAvailable)status+=' · lettore archivio non collegato';el('vehicleUsageStatus').textContent=status;
 el('vehicleUsageSummary').innerHTML=v?'<div class="vu-stats"><div><small>Tempo osservabile GPS</small><strong>'+duration(v.seconds)+'</strong></div><div><small>Km osservabili stimati</small><strong>'+km(v.km)+'</strong></div><div><small>Linee osservate</small><strong>'+esc(v.lines.join(', '))+'</strong></div><div><small>Primo / ultimo GPS del mezzo</small><strong>'+observed(v.first)+' / '+observed(v.last)+'</strong></div></div>':'<p class="vu-empty">'+(['queued','processing'].includes(d.status)?'Attendi l’analisi prima di valutare l’assenza della matricola.':'Nessun GPS utilizzabile per questa matricola nei dati analizzati. Verifica il numero esatto, compresa la E se prevista.')+' Questo non prova che il mezzo non abbia svolto servizio.</p>';
 const groups=new Map();for(const s of stays){const row=groups.get(s.line)||{seconds:0,km:0,count:0};row.seconds+=s.seconds;row.km+=s.km;row.count++;groups.set(s.line,row);}
 el('vehicleUsageLines').innerHTML=groups.size?'<h3>Utilizzo per linea</h3><div class="tablewrap"><table><thead><tr><th>Linea</th><th>Tempo osservabile</th><th>Km stimati</th><th>Permanenze osservate</th></tr></thead><tbody>'+[...groups].map(([line,g])=>'<tr><td><b>'+esc(line)+'</b></td><td>'+duration(g.seconds)+'</td><td>'+km(g.km)+'</td><td>'+g.count+'</td></tr>').join('')+'</tbody></table></div>':'';
 el('vehicleUsageTimeline').innerHTML=stays.length?'<h3>Sequenza della giornata</h3><p class="sub">Da primo a ultimo riscontro di ciascuna permanenza. Le finestre possono comprendere lacune: il tempo osservabile viene calcolato separatamente.</p>'+stays.map((s,i)=>'<article class="vu-stay"><h4>Linea '+esc(s.line)+' · '+observed(s.first)+'–'+observed(s.last)+'</h4><p>'+duration(s.seconds)+' osservabili · '+km(s.km)+' km stimati · '+(s.samples??'—')+' campioni GPS · '+(s.gaps??0)+' lacune oltre 90 s'+(s.gapSeconds?' ('+duration(s.gapSeconds)+' complessivi)':'')+'</p>'+(Array.isArray(s.trips)&&s.trips.length?'<details><summary>Corse osservate in questa permanenza ('+s.trips.length+')</summary><div class="tablewrap"><table><thead><tr><th>Corsa</th><th>Destinazione</th><th>Finestra GPS</th><th>Tempo / km osservabili</th></tr></thead><tbody>'+s.trips.map(t=>'<tr><td>'+esc(t.trip)+'</td><td>'+esc(t.destination||'Non disponibile')+'</td><td>'+observed(t.first)+'–'+observed(t.last)+'</td><td>'+duration(t.seconds)+' / '+km(t.km)+'</td></tr>').join('')+'</tbody></table></div><p class="sub">Sono corse osservate nei campioni, non corse di cui sia confermata la conclusione.</p></details>':'<p class="sub">Il consuntivo disponibile riporta le permanenze; il dettaglio delle corse si consulta nella vista per linea e mezzo.</p>')+'</article>').join(''):'';
 const q=d.quality;el('vehicleUsageCoverage').textContent=d.source+'. '+(q?'Archivio consultato: '+fullTime(q.firstRequest)+'–'+fullTime(q.lastRequest)+' · '+(q.archivedFiles??'—')+' acquisizioni · '+(q.validSnapshots??'—')+' valide. ':'')+(d.complete?'Lettura della giornata conclusa, con eventuali lacune conservate.':'Risultato parziale fino all’ultima acquisizione elaborata; può richiedere alcuni minuti per raggiungere la lettura corrente.');
 el('vehicleUsageMethod').textContent=d.method||'';
 el('vehicleUsageQuality').textContent=v?'Qualità del mezzo: '+(v.samples??'—')+' campioni, '+(v.longGaps??'—')+' lacune oltre 90 s'+(v.unrealisticSegments!=null?', '+v.unrealisticSegments+' segmenti esclusi per velocità anomala':'')+'. '+(q?'File non validi o illeggibili: '+(q.invalidFiles??q.unreadableFiles??0)+'; intestazioni obsolete: '+(q.staleHeaders??0)+'.':''):'';
}
async function query(){
 if(el('vehicleUsageMode').value==='period')return queryPeriod();
 if(!form.reportValidity())return;const label=el('vehicleUsageLabel').value.trim().toUpperCase(),day=date.value,key=label+'|'+day,n=++ticket;
 if(controller)controller.abort();controller=new AbortController();const own=controller;busy=true;el('vehicleUsageSubmit').disabled=true;el('vehicleUsageStatus').textContent='Consultazione dell’utilizzo osservato…';
 if(active?.key!==key){for(const id of ['vehicleUsageTitle','vehicleUsageSummary','vehicleUsageLines','vehicleUsageTimeline','vehicleUsageCoverage','vehicleUsageQuality','vehicleUsageMethod'])el(id).textContent='';}
 active={key,label,day};window.dispatchEvent(new CustomEvent('vehicle-usage-selection',{detail:{label,day}}));el('vehicleUsageRefresh').disabled=false;const timer=setTimeout(()=>own.abort(),30000);
 try{const r=await fetch('/api/vehicle-usage?label='+encodeURIComponent(label)+'&day='+encodeURIComponent(day),{cache:'no-store',signal:own.signal}),d=await r.json();if(n!==ticket)return;if(!r.ok)throw Error(d.error||'Dati non disponibili');display(d);}
 catch(e){if(n===ticket)el('vehicleUsageStatus').textContent=e.name==='AbortError'?'Lettura scaduta: premi Cerca utilizzo per riprovare.':e.message;}
 finally{clearTimeout(timer);if(n===ticket){busy=false;el('vehicleUsageSubmit').disabled=false;}}
}

const end=el('vehicleUsageEnd'),mode=el('vehicleUsageMode');end.max=maxDay();end.value=date.value;
let periodRows=new Map();
function periodDisplay(days,label,working){
 const rows=days.map(day=>({day,...periodRows.get(day)})),known=rows.filter(r=>r.data),seconds=known.reduce((n,r)=>n+(r.data.vehicle?.seconds||0),0),distance=known.reduce((n,r)=>n+(r.data.vehicle?.km||0),0),complete=known.filter(r=>r.data.complete).length;
 el('vehicleUsageTitle').textContent='Matricola '+label+' · '+days[0]+' – '+days.at(-1);
 el('vehicleUsageSummary').innerHTML='<div class="vu-stats"><div><small>Tempo GPS osservabile nel periodo</small><strong>'+duration(seconds)+'</strong></div><div><small>Km osservabili stimati</small><strong>'+km(distance)+'</strong></div><div><small>Giornate concluse / richieste</small><strong>'+complete+' / '+days.length+'</strong></div></div>';
 el('vehicleUsageCoverage').textContent='Totali dei dati disponibili: '+known.length+' giornate con risposta, '+complete+' complete. Giorni non disponibili o ancora in analisi non valgono zero. Incluse le notturne della rispettiva giornata di servizio.';
 el('vehicleUsagePeriod').innerHTML='<h3>Dettaglio giorno per giorno</h3><div class="tablewrap"><table><thead><tr><th>Giornata</th><th>Stato</th><th>Tempo GPS</th><th>Km stimati</th><th>Linee</th><th>Dettaglio e mappa</th></tr></thead><tbody>'+rows.map(r=>{const d=r.data,v=d?.vehicle;return '<tr><td>'+esc(r.day)+'</td><td>'+esc(r.error||(d?(d.complete?'Lettura conclusa':d.today&&d.status==='ready'?'Giornata in corso · parziale':d.status==='error'?'Analisi sospesa': 'Analisi in corso · parziale'):'Da consultare'))+(d&&!v?' · nessun GPS del mezzo disponibile':'')+'</td><td>'+(v?duration(v.seconds):'—')+'</td><td>'+(v?km(v.km):'—')+'</td><td>'+esc(v?.lines?.join(', ')||'—')+'</td><td><button type="button" data-usage-day="'+r.day+'">Apri giornata e mappa</button></td></tr>';}).join('')+'</tbody></table></div>';
 el('vehicleUsageStatus').textContent=working|| (complete===days.length?'Consultazione del periodo terminata.':'Consultazione terminata con dati parziali o non disponibili. Premi Aggiorna utilizzo per proseguire.');
 el('vehicleUsageMethod').textContent='Somma dei risultati giornalieri, senza collegare GPS di giornate diverse. Stesso metodo e stesse esclusioni della ricerca puntuale. Fonte: consuntivo flotta pubblicato o lettura GPS archiviati, indicata nel dettaglio di ogni giornata.';
 el('vehicleUsageQuality').textContent='Il tempo GPS osservabile non equivale a ore di guida; i chilometri sono stimati. Nessun GPS non dimostra mancato utilizzo.';
}
async function queryPeriod(){
 if(!form.reportValidity())return;const label=el('vehicleUsageLabel').value.trim().toUpperCase(),from=date.value,to=end.value;
 if(!to||from>to||from<'2026-11-07'||to>maxDay()){el('vehicleUsageStatus').textContent='Scegli un periodo valido dal 7 novembre a oggi, con data finale non precedente alla iniziale.';return;}
 const days=[];for(let t=Date.parse(from+'T12:00:00Z');t<=Date.parse(to+'T12:00:00Z');t+=86400000)days.push(new Date(t).toISOString().slice(0,10));
 const key=label+'|'+from+'|'+to,n=++ticket;if(controller)controller.abort();controller=new AbortController();const own=controller;if(active?.key!==key)periodRows=new Map();active={key,label,day:from};busy=true;polling=false;
 el('vehicleUsageSubmit').disabled=true;el('vehicleUsageRefresh').disabled=true;el('vehicleUsageMap').disabled=true;
 el('vehicleUsageLines').textContent='';el('vehicleUsageTimeline').textContent='';
 try{for(let i=0;i<days.length;i++){
  const day=days[i];if(periodRows.get(day)?.data?.complete)continue;
  periodDisplay(days,label,'Consultazione '+(i+1)+' / '+days.length+' · '+day+'…');
  const timer=setTimeout(()=>own.abort(),30000);let d;
  try{const r=await fetch('/api/vehicle-usage?'+new URLSearchParams({label,day}),{cache:'no-store',signal:own.signal});d=await r.json();if(!r.ok)throw Error(d.error||'Dati non disponibili');if(d.day!==day||d.label!==label)throw Error('Risposta non corrispondente alla selezione');}
  catch(e){if(n!==ticket)return;periodRows.set(day,{error:e.name==='AbortError'?'Lettura scaduta':e.message});break;}
  finally{clearTimeout(timer);}
  if(n!==ticket)return;periodRows.set(day,{data:d});
  // Una sola giornata di archivio alla volta: non accodare tutte le date mancanti.
  if(!d.complete&&!d.today){polling=true;periodDisplay(days,label,'Elaborazione in corso: attendo la giornata '+day+'. Ripresa automatica ogni 30 secondi; risultati già disponibili conservati.');return;}
 }
 if(n===ticket)periodDisplay(days,label);
 }finally{if(n===ticket){busy=false;el('vehicleUsageSubmit').disabled=false;el('vehicleUsageRefresh').disabled=false;}}
}
mode.addEventListener('change',()=>{++ticket;if(controller)controller.abort();busy=false;polling=false;el('vehicleUsageSubmit').disabled=false;el('vehicleUsageEndLabel').hidden=mode.value!=='period';end.required=mode.value==='period';el('vehicleUsageMap').disabled=mode.value==='period';el('vehicleUsageStatus').textContent='Scegli le date e premi Cerca utilizzo.';});
end.addEventListener('change',()=>{followToday=false;});
el('vehicleUsagePeriod').addEventListener('click',e=>{const b=e.target.closest('[data-usage-day]');if(!b)return;mode.value='day';el('vehicleUsageEndLabel').hidden=true;end.required=false;date.value=b.dataset.usageDay;followToday=false;query();});

el('vehicleUsageRefresh').addEventListener('click',query);
form.addEventListener('submit',e=>{e.preventDefault();query();});date.addEventListener('change',()=>{followToday=false;if(mode.value==='day'&&active&&el('vehicleUsageLabel').checkValidity())query();});
setInterval(()=>{date.max=maxDay();end.max=maxDay();if(mode.value==='period'){if(active&&!document.hidden&&!busy&&polling)query();return;}if(!active||document.hidden||busy||!polling)return;if(el('vehicleUsageLabel').value.trim().toUpperCase()!==active.label)return;if(followToday)date.value=maxDay();query();},30000);
})();
