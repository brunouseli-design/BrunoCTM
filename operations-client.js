let archiveSaveLast=null,archiveSaveBusy=false;
function renderArchiveSave(v,unreachable=false){
 const el=document.getElementById('archiveHealth');if(!el)return;
 const fmt=t=>new Date(t*1000).toLocaleString('it-IT',{timeZone:'Europe/Rome',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'});
 const feeds=(v?.feeds||[]).filter(f=>f.verified&&Number.isFinite(f.savedAt));
 el.replaceChildren();const title=document.createElement('strong');title.textContent=feeds.length?'Ultimo salvataggio RT verificato: '+fmt(Math.max(...feeds.map(f=>f.savedAt))):'Ultimo salvataggio RT: non ancora verificabile';el.append(title);
 for(const kind of ['vehicle-positions','trip-updates']){const f=feeds.find(x=>x.kind===kind),line=document.createElement('div');line.textContent=(kind==='vehicle-positions'?'Posizioni GPS':'Previsioni di viaggio')+': '+(f?fmt(f.savedAt):'nessun salvataggio verificato disponibile');el.append(line);}
 const note=document.createElement('div');note.textContent=(unreachable?'Controllo non raggiungibile; mantengo gli ultimi orari noti.':v?.status==='ok'?'Salvataggi recenti verificati.':v?.status==='attention'?'Attenzione: uno o entrambi i feed non hanno un salvataggio recente verificato.':'Controllo non recente o assente; gli eventuali orari indicati sono gli ultimi confermati.')+' Fonte: file RT compressi presenti su disco, leggibili e con checksum corrispondente ai metadati. Orari Europe/Rome; controllo della vista ogni 10 s.';el.append(note);
 el.style.borderColor=v?.status==='ok'&&!unreachable?'#0e7976':'#bf7e20';el.style.background=v?.status==='ok'&&!unreachable?'#edf7f5':'#fff2dd';
}
async function updateOperations(){if(archiveSaveBusy)return;archiveSaveBusy=true;try{const r=await fetch('/api/archive-save-status',{cache:'no-store',signal:AbortSignal.timeout(10000)});if(!r.ok)throw Error();archiveSaveLast=await r.json();renderArchiveSave(archiveSaveLast);}catch{renderArchiveSave(archiveSaveLast,true);}finally{archiveSaveBusy=false;}}
updateOperations();setInterval(()=>{if(!document.hidden)updateOperations();},10000);
