#!/usr/bin/env python3
"""Dashboard CTM in diretta (servizio separato, sola lettura dei feed pubblici CTM).

Non legge e non scrive l'archivio della raccolta ctm-monitor. Legge solo:
- lo statico GTFS pubblico (all'avvio, al cambio di giornata di servizio e ogni 6 ore);
- le VehiclePositions pubbliche ogni 30 secondi.
Serve i file della dashboard e due indirizzi:
- /api/programma : varianti e corse della giornata di servizio corrente (stesso identificativo di variante del motore);
- /api/osservato : per ogni corsa del programma, prima e ultima ora in cui il suo trip_id compare nelle posizioni,
  dentro la finestra della corsa (da 30 min prima della partenza a 90 min dopo l'arrivo). Avvistata non vuol dire effettuata.
Il servizio tiene i dati solo in memoria: se si riavvia, l'osservato riparte dall'avvio e la risposta lo dichiara."""
import csv, gzip, hashlib, io, json, logging, os, statistics, threading, time, zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb

STATIC = 'https://flashnetctm.miz.it/download/gtfs/estrazione_gtfs.zip'
VP = 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-vehicle-positions.pb'
TZ = ZoneInfo('Europe/Rome')
POLL = 30
QUI = Path(__file__).resolve().parent / 'pagina'
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
LOG = logging.getLogger('live')
LOCK = threading.Lock()
STATO = {'programma': None, 'osservato': None, 'errori': [], 'avvio': datetime.now(TZ).isoformat(timespec='seconds')}


def scarica(url, limite=60 * 1024 * 1024):
    with urlopen(Request(url, headers={'User-Agent': 'CTM-dashboard-live/1.0 (sola lettura)'}), timeout=60) as r:
        dati = r.read(limite + 1)
    if len(dati) > limite: raise ValueError('risposta troppo grande')
    return dati


def secondi(hms):
    h, m, s = (int(x) for x in hms.strip().split(':')); return h * 3600 + m * 60 + s


def giornata_servizio(ora=None):
    """Prima delle 03:00 vale la giornata precedente (orari GTFS oltre le 24)."""
    ora = ora or datetime.now(TZ)
    return (ora - timedelta(days=1)).date() if ora.hour < 3 else ora.date()


def mezzanotte(g):
    return datetime(g.year, g.month, g.day, tzinfo=TZ).timestamp()


def costruisci_programma(g):
    raw = scarica(STATIC)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        nomi = set(z.namelist())
        rows = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), encoding='utf-8-sig'))
        gs = g.strftime('%Y%m%d'); wd = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'][g.weekday()]
        att = set()
        if 'calendar.txt' in nomi:
            att = {r['service_id'] for r in rows('calendar.txt') if r['start_date'] <= gs <= r['end_date'] and r.get(wd) == '1'}
        if 'calendar_dates.txt' in nomi:
            for r in rows('calendar_dates.txt'):
                if r['date'] == gs: (att.add if r['exception_type'] == '1' else att.discard)(r['service_id'])
        routes = {r['route_id']: (r.get('route_short_name') or r['route_id']).strip() for r in rows('routes.txt')}
        trips = {r['trip_id']: (routes.get(r['route_id'], r['route_id']), r.get('direction_id', ''), (r.get('trip_headsign') or '').strip())
                 for r in rows('trips.txt') if r['service_id'] in att}
        st = defaultdict(list)
        for r in rows('stop_times.txt'):
            if r['trip_id'] in trips:
                t = r.get('departure_time') or r.get('arrival_time')
                st[r['trip_id']].append((int(r['stop_sequence']), r['stop_id'], secondi(t) if t else None))
        usate = {s for v in st.values() for _, s, _ in v}
        fermate = {r['stop_id']: [round(float(r['stop_lat']), 6), round(float(r['stop_lon']), 6), (r.get('stop_name') or '').strip(), (r.get('stop_code') or '').strip()]
                   for r in rows('stops.txt') if r['stop_id'] in usate and r.get('stop_lat') and r.get('stop_lon')}
    varianti, offs, elenco = {}, defaultdict(list), []
    for tid, v in st.items():
        v.sort(); ln, d, hs = trips[tid]
        ferm = [s for _, s, _ in v]; ore = [t for _, _, t in v]
        if ore[0] is None or ore[-1] is None: continue
        pid = hashlib.sha1('|'.join([ln, d] + ferm).encode()).hexdigest()[:20]
        varianti.setdefault(pid, {'linea': ln, 'dir': d, 'verso': hs, 'fermate': ferm})
        if len(offs[pid]) < 400: offs[pid].append([t - ore[0] if t is not None else None for t in ore])
        elenco.append((ore[0], ore[-1], pid, tid))
    elenco.sort()
    out_v = []
    for pid, v in sorted(varianti.items()):
        mins = [round(statistics.median(x) / 60, 1) if (x := [o[k] for o in offs[pid] if o[k] is not None]) else None for k in range(len(v['fermate']))]
        out_v.append([pid, v['linea'], v['dir'], v['verso'], v['fermate'], mins])
    return {'giornata': g.isoformat(), 'generato': datetime.now(TZ).isoformat(timespec='seconds'), 'fonte': STATIC,
            'campi_corsa': ['variante', 'partenza_s', 'arrivo_s'], 'varianti': out_v,
            'corse': [[pid, s, e] for s, e, pid, _ in elenco], 'fermate': fermate,
            '_trip': {tid: (k, s - 1800, e + 5400) for k, (s, e, pid, tid) in enumerate(elenco)}}


def nuovo_osservato(prog):
    g = date.fromisoformat(prog['giornata'])
    return {'giornata': prog['giornata'], 'avvio_s': int(time.time() - mezzanotte(g)), 'letture': 0,
            'ultima_lettura_s': None, 'prima_lettura_s': None, 'mezzi_ora': None, 'vist': {}}


def aggiorna_programma():
    g = giornata_servizio()
    prog = costruisci_programma(g)
    with LOCK:
        vecchio = STATO['osservato']
        STATO['programma'] = prog
        if not vecchio or vecchio['giornata'] != prog['giornata']: STATO['osservato'] = nuovo_osservato(prog)
        elif STATO.get('_vecchio_trip'):   # stesso giorno, statico ricaricato: si riportano gli avvistamenti sui nuovi indici
            nuovo_k = {k_old: prog['_trip'][tid][0] for tid, (k_old, _, _) in STATO['_vecchio_trip'].items() if tid in prog['_trip']}
            vecchio['vist'] = {nuovo_k[k]: [nuovo_k[k]] + r[1:] for k, r in vecchio['vist'].items() if k in nuovo_k}
        STATO['_vecchio_trip'] = prog['_trip']
    LOG.info('programma %s: %d corse, %d varianti', prog['giornata'], len(prog['corse']), len(prog['varianti']))


def leggi_posizioni():
    with LOCK: prog = STATO['programma']; oss = STATO['osservato']
    if not prog: return
    m = pb.FeedMessage(); m.ParseFromString(scarica(VP, 20 * 1024 * 1024))
    g = date.fromisoformat(prog['giornata']); mz = mezzanotte(g); ora = time.time()
    mezzi = set()
    with LOCK:
        th = int(m.header.timestamp - mz) if m.header.timestamp else int(ora - mz)
        oss['letture'] += 1; oss['ultima_lettura_s'] = th
        if oss['prima_lettura_s'] is None: oss['prima_lettura_s'] = th
        for e in m.entity:
            if not e.HasField('vehicle'): continue
            v = e.vehicle
            ts = v.timestamp or m.header.timestamp
            if ts and ora - ts < 120 and (v.vehicle.id or v.vehicle.label): mezzi.add(v.vehicle.id or v.vehicle.label)
            x = prog['_trip'].get(v.trip.trip_id) if v.trip.trip_id else None
            if not x: continue
            t = int(ts - mz)
            if not (x[1] <= t <= x[2]): continue
            r = oss['vist'].get(x[0])
            if r is None: oss['vist'][x[0]] = [x[0], t, t, 1]
            else: r[1] = min(r[1], t); r[2] = max(r[2], t); r[3] += 1
        oss['mezzi_ora'] = len(mezzi)


def ciclo():
    ultimo_statico = 0
    while True:
        try:
            p = STATO['programma']
            if not p or p['giornata'] != giornata_servizio().isoformat() or time.time() - ultimo_statico > 6 * 3600:
                aggiorna_programma(); ultimo_statico = time.time()
            leggi_posizioni()
        except Exception as e:
            LOG.warning('errore: %s', e)
            with LOCK: STATO['errori'] = (STATO['errori'] + [[datetime.now(TZ).isoformat(timespec='seconds'), str(e)[:200]]])[-20:]
        time.sleep(POLL)


class Gestore(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(QUI), **k)

    def log_message(self, *a): pass

    def json(self, obj, codice=200):
        dati = json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode()
        self.send_response(codice)
        self.send_header('Content-Type', 'application/json; charset=utf-8'); self.send_header('Cache-Control', 'no-store')
        if 'gzip' in (self.headers.get('Accept-Encoding') or ''):
            dati = gzip.compress(dati, 5); self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(dati))); self.end_headers(); self.wfile.write(dati)

    def do_GET(self):
        p = self.path.split('?')[0]
        if p == '/health': return self.json({'ok': True})
        if p == '/api/programma':
            with LOCK: prog = STATO['programma']
            if not prog: return self.json({'errore': 'programma in preparazione'}, 503)
            return self.json({k: v for k, v in prog.items() if not k.startswith('_')})
        if p == '/api/osservato':
            with LOCK:
                o = STATO['osservato']
                if not o: return self.json({'errore': 'in preparazione'}, 503)
                doc = {k: v for k, v in o.items() if k != 'vist'}
                doc.update(corse=sorted(o['vist'].values()), campi=['indice_corsa_nel_programma', 'primo_avvistamento_s', 'ultimo_avvistamento_s', 'posizioni'],
                           generato=datetime.now(TZ).isoformat(timespec='seconds'), servizio_avviato=STATO['avvio'], errori=STATO['errori'][-3:])
            return self.json(doc)
        return super().do_GET()


if __name__ == '__main__':
    threading.Thread(target=ciclo, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '10000'))), Gestore).serve_forever()
