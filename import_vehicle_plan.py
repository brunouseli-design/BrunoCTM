"""Extract supplied workbook values; original XLSX is never modified."""
import openpyxl,json,hashlib,datetime
from pathlib import Path
source=Path('../upload/NOV2026-agg.xlsx');workbook=openpyxl.load_workbook(source,data_only=True)
profiles={};sheets={'weekday':'TMxEL_FerInvscol_nov2026','saturday':'TMxEL_TMSabScol_nov2026','holiday':'TMxEL_FEST-Nov2026'}
def seconds(v):
 if isinstance(v,datetime.timedelta):return round(v.total_seconds())
 if isinstance(v,datetime.time):return v.hour*3600+v.minute*60+v.second
 raise ValueError(type(v).__name__)
for profile,name in sheets.items():
 shifts=[];seen=set()
 for row_number,row in enumerate(workbook[name].values,1):
  if not(isinstance(row[2],str) and isinstance(row[4],(datetime.timedelta,datetime.time)) and isinstance(row[5],(datetime.timedelta,datetime.time))):continue
  label=str(row[1]).strip();tm=row[2].strip();start=seconds(row[4]);end=seconds(row[5]);assert tm not in seen,(name,tm);seen.add(tm)
  if end<start:end+=86400
  assert 0<=start<end<=172800,(name,row_number,start,end)
  shifts.append({'sourceLine':label,'tm':tm,'start':start,'end':end,'sourceRow':row_number})
 profiles[profile]={'sheet':name,'shifts':shifts}
plan={'sourceFile':source.name,'sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'validFrom':'2026-11-01','validTo':'2026-11-30','profiles':profiles,'routeAliases':{'50':'QS','50A':'QSA','50B':'QSB','60F':'PF','60Q':'PQ'},'aliasesConfirmedByUser':'2026-11-11','definition':'Un turno macchina attivo nel suo intervallo inizio–fine equivale a una unità di impiego prevista. Non è un conteggio di matricole uniche della giornata. Turni condivisi contati una volta nel totale e non assegnati arbitrariamente alle singole linee. Il nastro può includere soste o trasferimenti.','profileRule':'Lunedì–venerdì feriale scolastico; sabato scolastico; domenica festivo. Eventuali eccezioni locali richiedono selezione manuale dello schema.'}
Path('vehicle-plan.json').write_text(json.dumps(plan,ensure_ascii=False,separators=(',',':')))
print({k:len(v['shifts']) for k,v in profiles.items()})
