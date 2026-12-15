export function gpsLineLengthRows(line,catalog){
 const entry=catalog?.lines?.find(x=>x.line===line&&x.complete&&x.audit?.passed&&x.audit.stateSha256===x.audit.checkedStateSha256);
 if(!entry||!entry.variants?.length||entry.variants.some(v=>!v.complete||v.verifiedLegs!==v.requiredLegs||v.noncoincidentJoins!==0))return '';
 const safe=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 return entry.variants.map(v=>'<tr class="gps-length-row"><td colspan="13"><a href="'+safe(v.mapPath)+'" target="_blank" rel="noopener" style="display:block;padding:9px 6px;font-size:15px;color:#08765d;font-weight:650">Lunghezza GPS verificata · '+safe(line)+' · '+safe(v.label)+' · '+v.gpsKm.toLocaleString('it-IT',{minimumFractionDigits:3,maximumFractionDigits:3})+' km · Apri mappa</a></td></tr>').join('');
}

export function gpsVehicleReferences(line,catalog){
 const entry=catalog?.lines?.find(x=>x.line===line&&x.complete&&x.audit?.passed&&x.audit.stateSha256===x.audit.checkedStateSha256);
 if(!entry?.variants?.length||entry.variants.some(v=>!v.complete||v.verifiedLegs!==v.requiredLegs||v.noncoincidentJoins!==0))return [];
 return entry.variants.filter(v=>v.projection&&v.mapPath).map(v=>({label:v.label,mapPath:v.mapPath,gpsKm:v.gpsKm}));
}
