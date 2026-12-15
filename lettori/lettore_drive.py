"""Lettore dello storico dall'archivio su Google Drive («Osservazione servizio AVM»).

Sola lettura di Drive con l'account di servizio (/etc/secrets/drive.json, condiviso dall'utente come Visualizzatore).
Ricostruisce per ogni giornata la struttura che si aspetta il lettore della Release 44 (plan.json, schedule.sqlite,
static.zip, snapshots/*.json + .pb.gz), esegue il lettore originale history_reader.Reader e invia lo storico
della giornata all'osservatorio (POST /api/history e /api/schedule) con il token condiviso.
Non scrive mai su Drive e non tocca i feed: legge soltanto.
"""
import csv, gzip, io, json, logging, os, re, sqlite3, sys, threading, time, zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import history_reader                                    # noqa: E402  lettore originale R44, invariato
sys.modules['ctm_history_reader_v2'] = history_reader
import daily_reader                                      # noqa: E402  per schedule(base), invariato

TZ = ZoneInfo('Europe/Rome')
LOG = logging.getLogger('lettore_drive')
CHIAVE = os.environ.get('DRIVE_CHIAVE', '/etc/secrets/drive.json')
RADICE_ID = os.environ.get('DRIVE_CARTELLA', '1M9my-GTUEhhGiLiTjM79_0tkyvcilfGA')
DR_ID = os.environ.get('DRIVE_DR', '1AVsRYHDOsRqBx6wG-9oxoljexGHcFLe6')            # BRUNO — DISASTER RECOVERY / 01 – Archivi GTFS originali
RISULTATI_ID = os.environ.get('DRIVE_RISULTATI', '1GeYwAO5lhp0Ii1jW7Wf6mn1mvKVHfoyv')  # Osservatorio R44 – risultati calcolati (Editor)
LAVORO = Path(os.environ.get('ARCHIVIO_LOCALE', '/tmp/archivio-drive'))
OSSERVATORIO = os.environ.get('OSSERVATORIO', 'https://osservatorio-r44-q7m3.onrender.com')
TOKEN = os.environ.get('LETTORE_TOKEN', '')
STATO = {'attivo': False, 'ultimo_giro': None, 'giornate': {}, 'errore': None, 'chiave_presente': False}
NOME = re.compile(r'^(\d{8}T\d{6})Z-(vehicle-positions|trip-updates)\.pb$')
API = 'https://www.googleapis.com/drive/v3'


class Drive:
    def __init__(self):
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        cred = service_account.Credentials.from_service_account_file(CHIAVE, scopes=['https://www.googleapis.com/auth/drive.readonly'])
        self.s = AuthorizedSession(cred)

    def figli(self, padre, solo_cartelle=False, nome=None):
        q = f"'{padre}' in parents and trashed = false"
        if solo_cartelle: q += " and mimeType = 'application/vnd.google-apps.folder'"
        if nome: q += f" and name = '{nome}'"
        out, tok = [], None
        while True:
            r = self.s.get(API + '/files', params={'q': q, 'pageSize': 1000, 'pageToken': tok or '', 'fields': 'nextPageToken,files(id,name,size,mimeType,modifiedTime)',
                                                  'supportsAllDrives': 'true', 'includeItemsFromAllDrives': 'true'}, timeout=60)
            r.raise_for_status(); d = r.json(); out += d.get('files', []); tok = d.get('nextPageToken')
            if not tok: return out

    def scarica_su_file(self, fid, dest):
        with self.s.get(f'{API}/files/{fid}', params={'alt': 'media', 'supportsAllDrives': 'true'}, timeout=600, stream=True) as r:
            r.raise_for_status()
            with open(dest, 'wb') as f:
                for blocco in r.iter_content(1 << 20): f.write(blocco)

    def carica(self, padre, nome, dati, tipo='application/gzip'):
        meta = json.dumps({'name': nome, 'parents': [padre]})
        corpo = (b'--confine\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n' + meta.encode() + b'\r\n--confine\r\nContent-Type: ' + tipo.encode() + b'\r\n\r\n' + dati + b'\r\n--confine--')
        r = self.s.post('https://www.googleapis.com/upload/drive/v3/files', params={'uploadType': 'multipart', 'supportsAllDrives': 'true'}, data=corpo,
                        headers={'Content-Type': 'multipart/related; boundary=confine'}, timeout=120)
        r.raise_for_status(); return r.json()

    def scarica(self, fid):
        r = self.s.get(f'{API}/files/{fid}', params={'alt': 'media', 'supportsAllDrives': 'true'}, timeout=120)
        r.raise_for_status(); return r.content


def invia(percorso, valore):
    corpo = json.dumps(valore, separators=(',', ':')).encode()
    req = Request(OSSERVATORIO + percorso, data=corpo, method='POST', headers={'Content-Type': 'application/json', 'x-lettore-token': TOKEN})
    with urlopen(req, timeout=90) as r: return r.status


def prepara_statico(drive, base, giorno, cartelle_radice):
    """static.zip, schedule.sqlite e plan.json della giornata: lo statico piu' recente salvato prima della fine della giornata."""
    if (base / 'schedule.sqlite').exists(): return True
    stat = cartelle_radice.get('statico')
    if not stat: return False
    fine = (datetime.fromisoformat(giorno).replace(tzinfo=TZ) + timedelta(days=1, hours=3)).astimezone(timezone.utc).strftime('%Y%m%dT%H%M%S')
    zips = sorted((f for f in drive.figli(stat['id']) if f['name'].endswith('-estrazione_gtfs.zip') and f['name'][:15] <= fine), key=lambda f: f['name'])
    if not zips: return False
    base.mkdir(parents=True, exist_ok=True)
    dati = drive.scarica(zips[-1]['id']); (base / 'static.zip').write_bytes(dati)
    (base / 'static-metadata.json').write_text(json.dumps({'retrieved_at': datetime.strptime(zips[-1]['name'][:15], '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc).isoformat(), 'drive_file': zips[-1]['name']}))
    return costruisci_orario(base, giorno, dati)


def costruisci_orario(base, giorno, dati):
    """schedule.sqlite e plan.json dallo statico (byte dello zip GTFS), come li produce il collettore."""
    gs = giorno.replace('-', ''); wd = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')[datetime.fromisoformat(giorno).weekday()]
    with zipfile.ZipFile(io.BytesIO(dati)) as z:
        righe = lambda n: list(csv.DictReader(io.TextIOWrapper(z.open(n), encoding='utf-8-sig'))) if n in z.namelist() else []
        att = {c['service_id'] for c in righe('calendar.txt') if c['start_date'] <= gs <= c['end_date'] and c.get(wd) == '1'}
        for c in righe('calendar_dates.txt'):
            if c['date'] == gs: (att.add if c['exception_type'] == '1' else att.discard)(c['service_id'])
        corse = {t['trip_id']: t['route_id'] for t in righe('trips.txt') if t['service_id'] in att}
        if not corse: return False
        sec = lambda h: (lambda p: int(p[0]) * 3600 + int(p[1]) * 60 + int(p[2]))(h.strip().split(':')) if h and h.strip() else None
        tmp = base / 'schedule.sqlite.tmp'
        if tmp.exists(): tmp.unlink()
        with sqlite3.connect(tmp) as db:
            db.execute('CREATE TABLE trips(trip TEXT PRIMARY KEY, route TEXT)'); db.execute('CREATE TABLE stops(trip TEXT, seq INTEGER, stop TEXT, arrival INTEGER, departure INTEGER)')
            db.executemany('INSERT INTO trips VALUES (?,?)', corse.items())
            with z.open('stop_times.txt') as f:
                lettore = csv.DictReader(io.TextIOWrapper(f, encoding='utf-8-sig'))
                db.executemany('INSERT INTO stops VALUES (?,?,?,?,?)', ((r['trip_id'], int(r['stop_sequence']), r['stop_id'], sec(r['arrival_time']), sec(r['departure_time'])) for r in lettore if r['trip_id'] in corse))
            db.execute('CREATE INDEX i ON stops(trip, seq)')
        tmp.rename(base / 'schedule.sqlite')
    inizio = datetime.fromisoformat(giorno).replace(tzinfo=TZ) + timedelta(hours=3)
    (base / 'plan.json').write_text(json.dumps({'service_date': giorno, 'collection_start': inizio.isoformat(), 'collection_end': (inizio + timedelta(days=1)).isoformat(), 'origine': 'archivio Google Drive'}))
    return True


def sincronizza(drive, base, giorno, cartelle_radice, con_previsioni=False):
    """Scarica i file del giorno non ancora presenti in locale e li scrive nel formato snapshot del collettore."""
    cart = cartelle_radice.get(giorno)
    if not cart: return 0
    snap = base / 'snapshots'; snap.mkdir(parents=True, exist_ok=True)
    nuovi = 0
    for ora in sorted(drive.figli(cart['id'], solo_cartelle=True), key=lambda f: f['name']):
        dest = snap / ora['name']; dest.mkdir(exist_ok=True)
        for f in drive.figli(ora['id']):
            m = NOME.match(f['name'])
            if not m or (m.group(2) == 'trip-updates' and not con_previsioni): continue
            stem = f"{m.group(1)}Z-{m.group(2)}"
            if (dest / (stem + '.json')).exists(): continue
            dati = drive.scarica(f['id'])
            ts = datetime.strptime(m.group(1), '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc)
            (dest / (stem + '.pb.gz')).write_bytes(gzip.compress(dati, 6))
            # requested_at: ora del feed (il file su Drive porta nel nome l'intestazione del feed); intervallo atteso 30 s
            (dest / (stem + '.json')).write_text(json.dumps({'requested_at': ts.isoformat(), 'valid_gtfs_rt': True, 'target_interval_seconds': 30, 'bytes': len(dati), 'fonte': 'drive:' + f['name']}))
            nuovi += 1
    return nuovi


LETTORI, STORICO = {}, {}   # lettori delle giornate in corso; storico gia' calcolato delle giornate concluse


def presenti():
    try:
        with urlopen(Request(OSSERVATORIO + '/api/presenti', headers={'x-lettore-token': TOKEN}), timeout=90) as r: d = json.load(r)
        return set(d.get('history', [])), set(d.get('schedule', []))
    except Exception: return set(), set()


def giro(drive):
    radice = {f['name']: f for f in drive.figli(RADICE_ID, solo_cartelle=True)}
    oggi = (datetime.now(TZ) - timedelta(hours=3)).date()
    giorni = sorted(n for n in radice if re.fullmatch(r'\d{4}-\d{2}-\d{2}', n) and n <= oggi.isoformat())
    ha_storico, ha_orario = presenti()          # l'osservatorio perde il disco a ogni riavvio: si reinvia cio' che manca
    for g in giorni:
        st = STATO['giornate'].setdefault(g, {})
        if st.get('finito') and g in ha_storico and g in ha_orario: continue
        base = LAVORO / g
        if not prepara_statico(drive, base, g, radice): st['nota'] = 'statico non disponibile'; continue
        if g not in ha_orario:
            sch = daily_reader.schedule(base); sch['sourceLabel'] = 'GTFS CTM salvato nell\'archivio Drive per la giornata ' + g
            invia('/api/schedule', sch); st['orario_inviato'] = datetime.now(TZ).isoformat(timespec='seconds'); sch = None
        if st.get('finito') and g in STORICO:
            invia('/api/history', STORICO[g]); continue
        st['nuovi_file'] = sincronizza(drive, base, g, radice)
        r = LETTORI.get(g) or LETTORI.setdefault(g, history_reader.Reader(base))
        while True:
            r.scan(max_seconds=20)
            if r.replay_complete: break
        p = r.payload(); invia('/api/history', p)
        st.update(inviato=datetime.now(TZ).isoformat(timespec='seconds'), corse_osservate=len(p['trips']), arrivi_confermati=p['actualCompleted'],
                  avvicinamenti=len(p['approaches']), istantanee=p['processedVehicleSnapshots'], finito=p['finished'])
        if p['finished']:
            STORICO[g] = p; LETTORI.pop(g, None)


DR_NOME = re.compile(r'^ctm-(\d{4}-\d{2}-\d{2})(-originali)?\.zip$')


def apri_giornata_dr(drive, f, giorno):
    """Estrae da un archivio giornaliero del disaster recovery la struttura del collettore (solo posizioni e orario)."""
    base = LAVORO / ('dr-' + giorno); base.mkdir(parents=True, exist_ok=True)
    zf = LAVORO / f'dr-{giorno}.zip'
    drive.scarica_su_file(f['id'], zf)
    nota = {}
    with zipfile.ZipFile(zf) as z:
        nomi = z.namelist()
        def estrai(m, dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(m) as a, open(dest, 'wb') as b: b.write(a.read())
        for chiave in ('plan.json', 'schedule.sqlite', 'static.zip', 'static-metadata.json'):
            c = sorted((m for m in nomi if m.rsplit('/', 1)[-1] == chiave), key=len)
            if c: estrai(c[0], base / chiave); nota[chiave] = c[0]
        vp = [m for m in nomi if 'vehicle-positions' in m.rsplit('/', 1)[-1]]
        nota['membri_posizioni'] = len(vp); nota['esempio'] = vp[:3]
        for m in vp:
            nome = m.rsplit('/', 1)[-1]
            if nome.endswith('.json') or nome.endswith('.pb.gz'):
                estrai(m, base / 'snapshots' / nome)
            elif nome.endswith('.pb'):
                mm = re.search(r'(\d{8}T\d{6})', nome)
                if not mm: continue
                ts = datetime.strptime(mm.group(1), '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc); stem = nome[:-3]
                with z.open(m) as a: dati = a.read()
                (base / 'snapshots').mkdir(parents=True, exist_ok=True)
                (base / 'snapshots' / (stem + '.pb.gz')).write_bytes(gzip.compress(dati, 6))
                (base / 'snapshots' / (stem + '.json')).write_text(json.dumps({'requested_at': ts.isoformat(), 'valid_gtfs_rt': True, 'target_interval_seconds': 30}))
    zf.unlink()
    if not (base / 'schedule.sqlite').exists() and (base / 'static.zip').exists():
        costruisci_orario(base, giorno, (base / 'static.zip').read_bytes())
    if not (base / 'plan.json').exists():
        inizio = datetime.fromisoformat(giorno).replace(tzinfo=TZ) + timedelta(hours=3)
        (base / 'plan.json').write_text(json.dumps({'service_date': giorno, 'collection_start': inizio.isoformat(), 'collection_end': (inizio + timedelta(days=1)).isoformat()}))
    return base, nota


def giro_passato(drive, massimo=1):
    """Giornate dal 7 novembre: calcolate una volta dall'archivio del disaster recovery e conservate in «risultati calcolati»."""
    import shutil
    risultati = {f['name']: f for f in drive.figli(RISULTATI_ID)}
    ha_storico, ha_orario = presenti()
    calcolate = 0
    for f in sorted(drive.figli(DR_ID), key=lambda f: f['name']):
        m = DR_NOME.match(f['name'])
        if not m: continue
        g = m.group(1); st = STATO['giornate'].setdefault(g, {}); st['fonte'] = 'disaster recovery'
        ns, no = f'storico-{g}.json.gz', f'orario-{g}.json.gz'
        if ns in risultati and no in risultati:
            if g not in ha_orario: invia('/api/schedule', json.loads(gzip.decompress(drive.scarica(risultati[no]['id']))))
            if g not in ha_storico: invia('/api/history', json.loads(gzip.decompress(drive.scarica(risultati[ns]['id']))))
            st.update(finito=True, da_risultati=True); continue
        if calcolate >= massimo: continue
        base, nota = apri_giornata_dr(drive, f, g); st['archivio'] = nota
        try:
            sch = daily_reader.schedule(base); sch['sourceLabel'] = 'GTFS congelato per la giornata di servizio ' + g + ' (archivio disaster recovery)'
            r = history_reader.Reader(base)
            while True:
                r.scan(max_seconds=60)
                if r.replay_complete: break
            p = r.payload()
            invia('/api/schedule', sch); invia('/api/history', p)
            for nome, val in ((no, sch), (ns, p)):
                if nome not in risultati: drive.carica(RISULTATI_ID, nome, gzip.compress(json.dumps(val, separators=(',', ':')).encode(), 6))
            st.update(finito=True, corse_osservate=len(p['trips']), arrivi_confermati=p['actualCompleted'], avvicinamenti=len(p['approaches']),
                      istantanee=p['processedVehicleSnapshots'], inviato=datetime.now(TZ).isoformat(timespec='seconds'))
        finally:
            shutil.rmtree(base, ignore_errors=True)
        calcolate += 1
    return calcolate


def avvia():
    STATO['chiave_presente'] = os.path.exists(CHIAVE)
    if not TOKEN: STATO['errore'] = 'LETTORE_TOKEN mancante'; return

    def ciclo():
        drive = None; arretrato = 0
        while True:
            STATO['chiave_presente'] = os.path.exists(CHIAVE)
            if STATO['chiave_presente']:
                try:
                    drive = drive or Drive(); STATO['attivo'] = True
                    giro(drive); STATO['errore'] = None
                    arretrato = giro_passato(drive, massimo=2)
                except Exception as e:
                    STATO['errore'] = f'{type(e).__name__}: {str(e)[:200]}'; LOG.warning('lettore drive: %s', STATO['errore'])
                STATO['ultimo_giro'] = datetime.now(TZ).isoformat(timespec='seconds')
            time.sleep(30 if arretrato else 300); arretrato = 0
    threading.Thread(target=ciclo, daemon=True, name='lettore-drive').start()
