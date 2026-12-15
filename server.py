#!/usr/bin/env python3
"""Dashboard CTM in diretta (servizio separato, sola lettura dei feed pubblici CTM).

Non legge e non scrive l'archivio della raccolta ctm-monitor. Legge solo:
- lo statico GTFS pubblico (all'avvio, al cambio di giornata di servizio e ogni 6 ore);
- le VehiclePositions pubbliche ogni 30 secondi;
- le TripUpdates pubbliche ogni 30 secondi: per ogni mezzo abbinato a una corsa si riporta il ritardo che l'AVM
  prevede alla sua prossima fermata (ritardo_avm_s), accanto allo scarto misurato da noi sul percorso.
Serve i file della dashboard e due indirizzi:
- /api/programma : varianti e corse della giornata di servizio corrente (stesso identificativo di variante del motore);
- /api/osservato : per ogni corsa del programma, prima e ultima ora in cui il suo trip_id compare nelle posizioni,
  dentro la finestra della corsa (da 30 min prima della partenza a 90 min dopo l'arrivo). Avvistata non vuol dire effettuata.
Il servizio tiene i dati solo in memoria: se si riavvia, l'osservato riparte dall'avvio e la risposta lo dichiara."""
import csv, gzip, math, hashlib, io, json, logging, os, statistics, threading, time, zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb

STATIC = 'https://flashnetctm.miz.it/download/gtfs/estrazione_gtfs.zip'
VP = 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-vehicle-positions.pb'
TU = 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-trip-updates.pb'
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
    return {'_routes': routes, 'giornata': g.isoformat(), 'generato': datetime.now(TZ).isoformat(timespec='seconds'), 'fonte': STATIC,
            'campi_corsa': ['variante', 'partenza_s', 'arrivo_s'], 'varianti': out_v,
            'corse': [[pid, s, e] for s, e, pid, _ in elenco], 'fermate': fermate,
            '_trip': {tid: (k, s - 1800, e + 5400) for k, (s, e, pid, tid) in enumerate(elenco)},
            '_ore': [[t for _, _, t in st[tid]] for _, _, _, tid in elenco],
            '_linea': [varianti[pid]['linea'] for _, _, pid, _ in elenco]}


# ---------------- metodo dei percorsi: geometrie misurate delle varianti (mappa.json del motore)
KX, KY = 111320 * 0.7744, 111320          # metri per grado a 39,2 N
def decodifica(s):
    pts, i, la, lo = [], 0, 0, 0
    while i < len(s):
        for k in (0, 1):
            r = sh = 0
            while True:
                b = ord(s[i]) - 63; i += 1; r |= (b & 31) << sh; sh += 5
                if b < 32: break
            d = ~(r >> 1) if r & 1 else r >> 1
            if k == 0: la += d
            else: lo += d
        pts.append((la / 1e5, lo / 1e5))
    return pts

def carica_geometrie():
    try: M = json.loads((QUI / 'mappa.json').read_text())
    except Exception as e: LOG.warning('mappa.json: %s', e); return {}, {}
    geom = [decodifica(x) for x in M['geom']]
    per8, perseq = {}, {}
    gruppi = defaultdict(list)
    for t in M['tratti']: gruppi[t[1]].append(t)
    for p8, tt in gruppi.items():
        tt.sort(key=lambda t: t[2])
        per8[p8] = tt; perseq[tt[0][0] + '|' + '>'.join([tt[0][3]] + [t[4] for t in tt])] = tt
    return {'geom': geom, 'per8': per8, 'perseq': perseq}, M['fermate']
GEO, _ = carica_geometrie()

def percorso_variante(v, fermate):
    """Polilinea in metri, progressiva e km di ogni fermata. v = [pid, linea, dir, verso, fermate, min].
    Con il percorso misurato la fermata e' il confine fra due tratti; senza, rette fra le fermate."""
    tt = GEO.get('per8', {}).get(v[0][:8]) or GEO.get('perseq', {}).get(v[1] + '|' + '>'.join(v[4]))
    pts, idx_f = [], []
    if tt and len(tt) == len(v[4]) - 1:
        for t in tt:
            g = [(lo * KX, la * KY) for la, lo in GEO['geom'][t[9]]]
            if not g: continue
            if not idx_f: idx_f.append(0)
            if pts and math.hypot(g[0][0] - pts[-1][0], g[0][1] - pts[-1][1]) < 1: g = g[1:]
            pts.extend(g); idx_f.append(len(pts) - 1)
        misurato = len(idx_f) == len(v[4])
    else:
        misurato = False
    if not misurato:
        pts, idx_f = [], []
        for f in v[4]:
            c = fermate.get(f)
            if c: pts.append((c[1] * KX, c[0] * KY)); idx_f.append(len(pts) - 1)
            else: idx_f.append(None)
    if len(pts) < 2: return None
    prog = [0.0]
    for a_, b_ in zip(pts, pts[1:]): prog.append(prog[-1] + math.hypot(b_[0] - a_[0], b_[1] - a_[1]))
    return {'pts': pts, 'prog': prog, 'km_f': [prog[k] if k is not None else None for k in idx_f], 'misurato': misurato}

def proietta(a, b, x, y):
    dx, dy = b[0] - a[0], b[1] - a[1]; L2 = dx * dx + dy * dy
    u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / L2))
    return math.hypot(a[0] + u * dx - x, a[1] + u * dy - y), u

def posizioni_sul_percorso(P, x, y, corridoio=40):
    """Tutte le progressive (m) dei tratti della polilinea entro il corridoio: gli anelli ne danno piu' d'una."""
    out = []
    for k in range(len(P['pts']) - 1):
        a, b = P['pts'][k], P['pts'][k + 1]
        if min(a[0], b[0]) - corridoio > x or max(a[0], b[0]) + corridoio < x or min(a[1], b[1]) - corridoio > y or max(a[1], b[1]) + corridoio < y: continue
        d, u = proietta(a, b, x, y)
        if d <= corridoio: out.append(P['prog'][k] + u * (P['prog'][k + 1] - P['prog'][k]))
    return out

def ora_programmata_a(P, ore, m):
    """Ora programmata del passaggio alla progressiva m, interpolando fra le fermate."""
    kf = [(k, P['km_f'][k], ore[k]) for k in range(len(ore)) if P['km_f'][k] is not None and ore[k] is not None]
    for (k1, m1, t1), (k2, m2, t2) in zip(kf, kf[1:]):
        if m1 <= m <= m2 and m2 > m1: return t1 + (m - m1) / (m2 - m1) * (t2 - t1)
    return None

def stima_posizione(P, ore, x, y, ts, corridoio, limiti=None):
    """Sul percorso misurato: fra le posizioni del mezzo entro il corridoio (piu' d'una sugli anelli) sceglie quella con lo
    scarto dall'orario piu' piccolo in valore assoluto. Ritorna (scarto_s, progressiva_m) oppure None.
    Scarto = ora della posizione - ora programmata di passaggio in quel punto (interpolata fra le fermate): positivo = ritardo."""
    best = None
    for mm in posizioni_sul_percorso(P, x, y, corridoio):
        tp = ora_programmata_a(P, ore, mm)
        if tp is None: continue
        sc = ts - tp
        if limiti and not (-limiti[0] <= sc <= limiti[1]): continue
        if best is None or abs(sc) < abs(best[0]): best = (sc, mm)
    return best

def prossima_fermata(P, fermate, mm):
    for k, km in enumerate(P['km_f']):
        if km is not None and km > mm + 5: return fermate[k], k
    return fermate[-1], len(fermate) - 1


# soglie del metodo, dichiarate
RIC = {'corridoio_m': 40, 'anticipo_max_s': 300, 'ritardo_max_s': 1200, 'fresco_s': 120, 'finestra_prima_s': 600, 'finestra_dopo_s': 1200}


def nuovo_osservato(prog):
    g = date.fromisoformat(prog['giornata'])
    return {'giornata': prog['giornata'], 'avvio_s': int(time.time() - mezzanotte(g)), 'letture': 0,
            'ultima_lettura_s': None, 'prima_lettura_s': None, 'mezzi_ora': None, 'vist': {}, 'ric': {}, 'mezzi': [], 'metodo': RIC,
            'tu': {'letture': 0, 'ultima_lettura_s': None, 'corse_con_previsione': 0, 'corse_nel_feed': 0}, '_tu': {}}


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
            vecchio['ric'] = {nuovo_k[k]: [nuovo_k[k]] + r[1:] for k, r in vecchio['ric'].items() if k in nuovo_k}
        STATO['_vecchio_trip'] = prog['_trip']
    fer = {**prog['fermate']}
    prog['_percorsi'] = {v[0]: percorso_variante(v, fer) for v in prog['varianti']}
    prog['_ferm'] = {v[0]: v[4] for v in prog['varianti']}
    LOG.info('programma %s: %d corse, %d varianti, %d con percorso misurato', prog['giornata'], len(prog['corse']), len(prog['varianti']),
             sum(1 for P in prog['_percorsi'].values() if P and P['misurato']))


def leggi_previsioni():
    """TripUpdates dell'AVM: per ogni corsa del programma di oggi, ritardo previsto a ciascuna fermata (stop_id -> secondi)."""
    with LOCK: prog = STATO['programma']; oss = STATO['osservato']
    if not prog: return
    m = pb.FeedMessage(); m.ParseFromString(scarica(TU, 20 * 1024 * 1024))
    mz = mezzanotte(date.fromisoformat(prog['giornata']))
    ritardi, nel_feed = {}, 0
    for e in m.entity:
        if not e.HasField('trip_update'): continue
        tu = e.trip_update; nel_feed += 1
        x = prog['_trip'].get(tu.trip.trip_id) if tu.trip.trip_id else None
        if not x: continue
        d = {}
        for u in tu.stop_time_update:
            if u.HasField('arrival') and u.arrival.HasField('delay'): d[u.stop_id] = u.arrival.delay
            elif u.HasField('departure') and u.departure.HasField('delay'): d[u.stop_id] = u.departure.delay
        if d: ritardi[x[0]] = d
    with LOCK:
        oss['_tu'] = ritardi
        t = oss['tu']; t['letture'] += 1; t['corse_con_previsione'] = len(ritardi); t['corse_nel_feed'] = nel_feed
        t['ultima_lettura_s'] = int(m.header.timestamp - mz) if m.header.timestamp else int(time.time() - mz)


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
        ricostruisci(prog, oss, m, mz, ora)
        for rec in oss['mezzi']:   # previsione AVM alla prossima fermata del mezzo, sulla stessa corsa
            d = oss['_tu'].get(rec['corsa']) if rec.get('corsa') is not None else None
            if d and rec.get('prossima_fermata') in d: rec['ritardo_avm_s'] = int(d[rec['prossima_fermata']])


def ricostruisci(prog, oss, m, mz, ora):
    """Metodo dei percorsi. Per ogni mezzo con posizione fresca:
    1. linea del mezzo: dalla corsa che dichiara (se e' del programma di oggi) o dalla route_id;
    2. se la corsa dichiarata e' in esercizio, il mezzo e' 'visto' su quella corsa;
    3. gli altri mezzi della linea si confrontano con le corse in esercizio della linea non viste: il mezzo deve stare
       entro il corridoio dal percorso misurato della variante, in un punto dove l'orario programmato dista da adesso
       fra -anticipo_max e +ritardo_max; si abbina la coppia con lo scarto minore, un mezzo per corsa e una corsa per mezzo.
    Le corse cosi' abbinate sono 'ricostruite': stima nostra, non dichiarata dal feed."""
    t = int(ora - mz); routes = prog['_routes']; corse = prog['corse']
    in_eserc = defaultdict(list)
    for i, (pid, s_, e_) in enumerate(corse):
        if s_ - RIC['finestra_prima_s'] <= t <= e_ + RIC['finestra_dopo_s']: in_eserc[prog['_linea'][i]].append(i)
    mezzi, viste_ora = [], set()
    for e in m.entity:
        if not e.HasField('vehicle'): continue
        v = e.vehicle; ts = v.timestamp or m.header.timestamp
        if not ts or ora - ts > RIC['fresco_s'] or not v.HasField('position'): continue
        mid = v.vehicle.label or v.vehicle.id
        x = prog['_trip'].get(v.trip.trip_id) if v.trip.trip_id else None
        linea = prog['_linea'][x[0]] if x else routes.get(v.trip.route_id) if v.trip.route_id else None
        rec = {'id': mid, 'lat': round(v.position.latitude, 6), 'lon': round(v.position.longitude, 6), 'ts': int(ts - mz), 'linea': linea,
               'corsa': None, 'stato': 'senza_linea' if not linea else 'non_abbinato', 'scarto_s': None}
        if x and corse[x[0]][1] - RIC['finestra_prima_s'] <= t <= corse[x[0]][2] + RIC['finestra_dopo_s']:
            rec.update(corsa=x[0], stato='visto'); viste_ora.add(x[0])
            P = prog['_percorsi'].get(corse[x[0]][0])   # conferma: il mezzo sta sul percorso misurato della corsa dichiarata
            pos = stima_posizione(P, prog['_ore'][x[0]], rec['lon'] * KX, rec['lat'] * KY, rec['ts'], RIC['corridoio_m']) if P else None
            rec['sul_percorso'] = bool(P and (pos or posizioni_sul_percorso(P, rec['lon'] * KX, rec['lat'] * KY, RIC['corridoio_m'])))
            if pos: completa(rec, P, prog, x[0], pos)
        mezzi.append(rec)
    candidati = []
    for k, rec in enumerate(mezzi):
        if rec['stato'] != 'non_abbinato': continue
        xx, yy = rec['lon'] * KX, rec['lat'] * KY
        for i in in_eserc.get(rec['linea'], []):
            if i in viste_ora: continue
            P = prog['_percorsi'].get(corse[i][0])
            if not P: continue
            best = None
            for mm in posizioni_sul_percorso(P, xx, yy, RIC['corridoio_m']):
                tp = ora_programmata_a(P, prog['_ore'][i], mm)
                if tp is None: continue
                sc = rec['ts'] - tp
                if -RIC['anticipo_max_s'] <= sc <= RIC['ritardo_max_s'] and (best is None or abs(sc) < abs(best)): best = sc
            if best is not None: candidati.append((abs(best), k, i, best))
    usati_m, usate_c = set(), set()
    for _, k, i, sc in sorted(candidati):
        if k in usati_m or i in usate_c: continue
        usati_m.add(k); usate_c.add(i); mezzi[k].update(corsa=i, stato='ricostruito', scarto_s=int(sc))
        P = prog['_percorsi'].get(corse[i][0])
        pos = stima_posizione(P, prog['_ore'][i], mezzi[k]['lon'] * KX, mezzi[k]['lat'] * KY, mezzi[k]['ts'], RIC['corridoio_m'], (RIC['anticipo_max_s'], RIC['ritardo_max_s']))
        if pos: completa(mezzi[k], P, prog, i, pos)
        r = oss['ric'].get(i); tt = mezzi[k]['ts']
        if r is None: oss['ric'][i] = [i, tt, tt, 1]
        else: r[1] = min(r[1], tt); r[2] = max(r[2], tt); r[3] += 1
    oss['mezzi'] = mezzi


def completa(rec, P, prog, i, pos):
    """Scarto dall'orario, avanzamento e prossima fermata del mezzo sulla sua corsa."""
    sc, mm = pos
    pid = prog['corse'][i][0]
    ferm = next(v[4] for v in prog['varianti'] if v[0] == pid) if '_ferm' not in prog else prog['_ferm'][pid]
    f, k = prossima_fermata(P, ferm, mm)
    rec.update(scarto_s=int(sc), progressiva_m=int(mm), lunghezza_m=int(P['prog'][-1]), prossima_fermata=f,
               nome_prossima=(prog['fermate'].get(f) or [0, 0, f])[2],
               fase='in_attesa' if rec['ts'] < prog['corse'][i][1] else 'in_corsa')


def ciclo():
    ultimo_statico = 0
    while True:
        try:
            p = STATO['programma']
            if not p or p['giornata'] != giornata_servizio().isoformat() or time.time() - ultimo_statico > 6 * 3600:
                aggiorna_programma(); ultimo_statico = time.time()
            try: leggi_previsioni()
            except Exception as e:
                LOG.warning('errore trip-updates: %s', e)
                with LOCK: STATO['errori'] = (STATO['errori'] + [[datetime.now(TZ).isoformat(timespec='seconds'), 'trip-updates: ' + str(e)[:180]]])[-20:]
            leggi_posizioni()
        except Exception as e:
            LOG.warning('errore: %s', e)
            with LOCK: STATO['errori'] = (STATO['errori'] + [[datetime.now(TZ).isoformat(timespec='seconds'), str(e)[:200]]])[-20:]
        time.sleep(POLL)


class Gestore(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(QUI), **k)

    def log_message(self, *a): pass

    def end_headers(self):
        if not self.path.startswith('/api/'): self.send_header('Cache-Control', 'no-cache')   # pagina sempre aggiornata dopo un rilascio
        super().end_headers()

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
                doc = {k: v for k, v in o.items() if k not in ('vist', 'ric', '_tu')}
                doc.update(corse=sorted(o['vist'].values()), ricostruite=sorted(o['ric'].values()), campi=['indice_corsa_nel_programma', 'primo_avvistamento_s', 'ultimo_avvistamento_s', 'posizioni'],
                           generato=datetime.now(TZ).isoformat(timespec='seconds'), servizio_avviato=STATO['avvio'], errori=STATO['errori'][-3:])
            return self.json(doc)
        return super().do_GET()


if __name__ == '__main__':
    threading.Thread(target=ciclo, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '10000'))), Gestore).serve_forever()
