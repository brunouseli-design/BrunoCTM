function missionUsageStatus(v,d){
 const stamp=s=>typeof s==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(s)?Date.parse(s+'T12:00:00Z'):NaN;
 const end=stamp(d.periodEnd),start=stamp(d.periodStart);
 const dates=Object.entries(v.staysByDay||{}).filter(([day,stays])=>Array.isArray(stays)&&stays.length>0&&Number.isFinite(stamp(day))&&stamp(day)>=start&&stamp(day)<=end).map(([day])=>day).sort();
 const last=dates.at(-1)||null, elapsed=last?Math.round((end-stamp(last))/86400000):null;
 const q=new Map((d.qualityByDay||[]).map(row=>[row.serviceDate,row]));
 const windowAvailable=Number.isFinite(end)&&Number.isFinite(start)&&end-start>=6*86400000&&Array.from({length:7},(_,i)=>q.get(new Date(end-i*86400000).toISOString().slice(0,10))).every(row=>row&&Number.isFinite(row.validSnapshots)&&Number.isFinite(row.emptySnapshots)&&row.validSnapshots>row.emptySnapshots&&(row.matchedTargetEntities==null||row.matchedTargetEntities>0));
 return {days:dates.length,last,elapsed,inactive:elapsed!==null&&elapsed>=7&&windowAvailable,unknown:elapsed!==null&&elapsed>=7&&!windowAvailable};
}
const missionInactiveTractions=[['FILOBUS','FILOBUS'],['BEV','BEV'],['HYDROGEN','IDROGENO'],['DIESEL','DIESEL']];
function missionFleetCounts(d){
 const byType=Object.fromEntries(missionInactiveTractions.map(([code])=>[code,{total:0,inactive:0,effective:0}]));
 for(const v of d.vehicles){
  const c=byType[v.type];if(!c)continue;
  c.total++;if(missionUsageStatus(v,d).inactive)c.inactive++;
 }
 const result={total:0,inactive:0,effective:0,byType};
 for(const c of Object.values(byType)){
  c.effective=c.total-c.inactive;result.total+=c.total;result.inactive+=c.inactive;result.effective+=c.effective;
 }
 return result;
}
function missionInactiveSheets(d){
 const date=s=>s?s.split('-').reverse().join('/'):'';
 const clock=t=>Number.isFinite(t)?new Date(t*1000).toLocaleString('it-IT',{timeZone:'Europe/Rome'}):'';
 const header=['Matricola','Giorni senza riscontro GPS','Ultimo utilizzo (giornata di servizio)','Ultimo GPS osservato (ora italiana)','Giorni di utilizzo osservato','Data di riferimento'];
 const sheets=missionInactiveTractions.map(([code,label])=>{
  const list=d.vehicles.filter(v=>v.type===code).map(v=>({v,a:missionUsageStatus(v,d)})).filter(({a})=>a.inactive).sort((x,y)=>y.a.elapsed-x.a.elapsed||String(x.v.label).localeCompare(String(y.v.label),'it',{numeric:true}));
  return {name:label,rows:[header,...list.map(({v,a})=>{const ts=(v.staysByDay[a.last]||[]).map(t=>t.last).filter(Number.isFinite);return [String(v.label),a.elapsed,date(a.last),ts.length?clock(Math.max(...ts)):'',a.days,date(d.periodEnd)];})],filter:true};
 });
 const count=sheets.reduce((n,s)=>n+s.rows.length-1,0);
 return {count,sheets:[{name:'Riepilogo',rows:[['CTM – Matricole rosse','Valore'],['Data di riferimento (ultima giornata conclusa)',date(d.periodEnd)],['Inizio archivio',date(d.periodStart)],['Elaborazione dati',d.generatedAt?new Date(d.generatedAt).toLocaleString('it-IT',{timeZone:'Europe/Rome'}):'Non disponibile'],['Totale matricole rosse',count],...sheets.map(s=>[s.name,s.rows.length-1]),['Criterio','Almeno 7 giorni dalla data dell’ultimo riscontro alla data di riferimento, con copertura disponibile negli ultimi 7 giorni. Identico alla vista.'],['Limite','Assenza di riscontro GPS associato: non certifica un fermo del mezzo.']],filter:false},...sheets]};
}
function missionInactiveWorkbook(sheets){
 const xml=x=>String(x??'').replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g,'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&apos;'}[c]));
 const ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main',rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships',pkg='http://schemas.openxmlformats.org/package/2006/relationships';
 const sheet=s=>'<worksheet xmlns="'+ns+'"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>'+s.rows[0].map((_,i)=>'<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+(s.filter?[16,26,38,36,30,23][i]:[50,100][i])+'" customWidth="1"/>').join('')+'</cols><sheetData>'+s.rows.map((r,i)=>'<row r="'+(i+1)+'">'+r.map((c,j)=>{const ref=String.fromCharCode(65+j)+(i+1),style=i===0?1:0;return typeof c==='number'&&Number.isFinite(c)?'<c r="'+ref+'" s="'+style+'"><v>'+c+'</v></c>':'<c r="'+ref+'" t="inlineStr" s="'+style+'"><is><t xml:space="preserve">'+xml(c)+'</t></is></c>';}).join('')+'</row>').join('')+'</sheetData>'+(s.filter?'<autoFilter ref="A1:'+String.fromCharCode(64+s.rows[0].length)+s.rows.length+'"/>':'')+'</worksheet>';
 const files={
 '[Content_Types].xml':'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'+sheets.map((_,i)=>'<Override PartName="/xl/worksheets/sheet'+(i+1)+'.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>').join('')+'</Types>',
 '_rels/.rels':'<Relationships xmlns="'+pkg+'"><Relationship Id="rId1" Type="'+rel+'/officeDocument" Target="xl/workbook.xml"/></Relationships>',
 'xl/workbook.xml':'<workbook xmlns="'+ns+'" xmlns:r="'+rel+'"><sheets>'+sheets.map((s,i)=>'<sheet name="'+xml(s.name)+'" sheetId="'+(i+1)+'" r:id="rId'+(i+1)+'"/>').join('')+'</sheets></workbook>',
 'xl/_rels/workbook.xml.rels':'<Relationships xmlns="'+pkg+'">'+sheets.map((_,i)=>'<Relationship Id="rId'+(i+1)+'" Type="'+rel+'/worksheet" Target="worksheets/sheet'+(i+1)+'.xml"/>').join('')+'<Relationship Id="rId'+(sheets.length+1)+'" Type="'+rel+'/styles" Target="styles.xml"/></Relationships>',
 'xl/styles.xml':'<styleSheet xmlns="'+ns+'"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF102E42"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" xfId="0"/><xf fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'};
 sheets.forEach((s,i)=>{files['xl/worksheets/sheet'+(i+1)+'.xml']=sheet(s);});
 const enc=new TextEncoder(),chunks=[],central=[];let offset=0;
 const crc=b=>{let c=0xffffffff;for(const x of b){c^=x;for(let k=0;k<8;k++)c=(c>>>1)^((c&1)?0xedb88320:0);}return (c^0xffffffff)>>>0;};
 const header=(n)=>{const a=new Uint8Array(n);return {a,d:new DataView(a.buffer)};};
 for(const [name,value]of Object.entries(files)){const n=enc.encode(name),b=enc.encode(value),c=crc(b),h=header(30);h.d.setUint32(0,0x04034b50,true);h.d.setUint16(4,20,true);h.d.setUint16(12,33,true);h.d.setUint32(14,c,true);h.d.setUint32(18,b.length,true);h.d.setUint32(22,b.length,true);h.d.setUint16(26,n.length,true);chunks.push(h.a,n,b);const z=header(46);z.d.setUint32(0,0x02014b50,true);z.d.setUint16(4,20,true);z.d.setUint16(6,20,true);z.d.setUint16(14,33,true);z.d.setUint32(16,c,true);z.d.setUint32(20,b.length,true);z.d.setUint32(24,b.length,true);z.d.setUint16(28,n.length,true);z.d.setUint32(42,offset,true);central.push(z.a,n);offset+=30+n.length+b.length;}
 const size=central.reduce((n,b)=>n+b.length,0),end=header(22);end.d.setUint32(0,0x06054b50,true);end.d.setUint16(8,Object.keys(files).length,true);end.d.setUint16(10,Object.keys(files).length,true);end.d.setUint32(12,size,true);end.d.setUint32(16,offset,true);const all=[...chunks,...central,end.a],out=new Uint8Array(offset+size+22);let pos=0;for(const b of all){out.set(b,pos);pos+=b.length;}return out;
}
function downloadMissionInactive(d){
 const report=missionInactiveSheets(d),bytes=missionInactiveWorkbook(report.sheets),a=document.createElement('a');
 const url=URL.createObjectURL(new Blob([bytes],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
 a.href=url;a.download='CTM_mezzi_rossi_'+d.periodEnd+'.xlsx';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 return report.count;
}
