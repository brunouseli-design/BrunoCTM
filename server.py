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
import csv, gzip, math, hashlib, io, json, logging, os, statistics, sys, threading, time, zipfile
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
# Struttura nuova pubblicata dall'AVM (dicembre 2026): stessi contenuti, codice corsa a 17 cifre
# '0007' + codice di 6 cifre + ultime 7 cifre del codice corsa dello statico (che resta a 11 cifre).
VP2 = 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-vehicle-positions_v2.pb'
TU2 = 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-trip-updates_v2.pb'
SA = 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-service-alerts.pb'
TZ = ZoneInfo('Europe/Rome')
POLL = 30
QUI = Path(__file__).resolve().parent / 'pagina'
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
LOG = logging.getLogger('live')
LOCK = threading.Lock()
STATO = {'programma': None, 'osservato': None, 'osservato2': None, 'qualita': {}, 'avvisi': [], 'errori': [], 'avvio': datetime.now(TZ).isoformat(timespec='seconds')}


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
            'tu': {'letture': 0, 'ultima_lettura_s': None, 'corse_con_previsione': 0, 'corse_nel_feed': 0}, '_tu': {},
            'serie': [], '_flotta': {}, '_pass': [], '_ultima_k': {}}


def aggiorna_programma():
    g = giornata_servizio()
    prog = costruisci_programma(g)
    with LOCK:
        STATO['programma'] = prog
        for chiave in ('osservato', 'osservato2'):
            vecchio = STATO[chiave]
            if not vecchio or vecchio['giornata'] != prog['giornata']: STATO[chiave] = nuovo_osservato(prog)
            elif STATO.get('_vecchio_trip'):   # stesso giorno, statico ricaricato: si riportano gli avvistamenti sui nuovi indici
                nuovo_k = {k_old: prog['_trip'][tid][0] for tid, (k_old, _, _) in STATO['_vecchio_trip'].items() if tid in prog['_trip']}
                vecchio['vist'] = {nuovo_k[k]: [nuovo_k[k]] + r[1:] for k, r in vecchio['vist'].items() if k in nuovo_k}
                vecchio['ric'] = {nuovo_k[k]: [nuovo_k[k]] + r[1:] for k, r in vecchio['ric'].items() if k in nuovo_k}
                vecchio['_tu'] = {}; vecchio['_ultima_k'] = {}
        STATO['_vecchio_trip'] = prog['_trip']
    fer = {**prog['fermate']}
    prog['_percorsi'] = {v[0]: percorso_variante(v, fer) for v in prog['varianti']}
    prog['_ferm'] = {v[0]: v[4] for v in prog['varianti']}
    prog['_coda7'] = {tid[-7:]: tid for tid in prog['_trip']}          # codice corsa nuovo -> statico
    prog['_dir'] = {v[0]: v[2] for v in prog['varianti']}
    per_fermata = defaultdict(list)                                     # fermata -> [(corsa, indice della fermata)]
    for i, (pid, _, _) in enumerate(prog['corse']):
        for k, f in enumerate(prog['_ferm'][pid]): per_fermata[f].append((i, k))
    prog['_per_fermata'] = per_fermata
    LOG.info('programma %s: %d corse, %d varianti, %d con percorso misurato', prog['giornata'], len(prog['corse']), len(prog['varianti']),
             sum(1 for P in prog['_percorsi'].values() if P and P['misurato']))


def leggi_previsioni(chiave='osservato', url=TU, v2=False):
    """TripUpdates dell'AVM: per ogni corsa del programma di oggi, ritardo previsto a ciascuna fermata (stop_id -> secondi)."""
    with LOCK: prog = STATO['programma']; oss = STATO[chiave]
    if not prog or '_coda7' not in prog: return
    raw = scarica(url, 20 * 1024 * 1024)
    m = pb.FeedMessage(); m.ParseFromString(raw)
    if v2: analizza_feed('trip-updates_v2', url, raw, m, prog, 'trip_update'); converti_v2(prog, m, 'trip_update')
    elif chiave == 'osservato': analizza_feed('trip-updates', url, raw, m, prog, 'trip_update')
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


def leggi_posizioni(chiave='osservato', url=VP, v2=False):
    with LOCK: prog = STATO['programma']; oss = STATO[chiave]
    if not prog or '_coda7' not in prog: return
    raw = scarica(url, 20 * 1024 * 1024)
    m = pb.FeedMessage(); m.ParseFromString(raw)
    if v2:
        analizza_feed('vehicle-positions_v2', url, raw, m, prog, 'vehicle')
        confronta_v1_v2(m)
        converti_v2(prog, m, 'vehicle')
    else:
        analizza_feed('vehicle-positions', url, raw, m, prog, 'vehicle'); STATO['_ultimo_vp1'] = m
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
        if v2:
            aggiorna_extra(prog, oss, mz, ora)
            try: aggiorna_regolarita(prog, oss)
            except Exception as e: LOG.warning('regolarita: %s', e)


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
    rec.update(scarto_s=int(sc), progressiva_m=int(mm), lunghezza_m=int(P['prog'][-1]), prossima_fermata=f, k_prossima=k,
               nome_prossima=(prog['fermate'].get(f) or [0, 0, f])[2],
               fase='in_attesa' if rec['ts'] < prog['corse'][i][1] else 'in_corsa')


TRAZIONE = lambda m: 'elettrico' if m.upper().startswith('E') else 'idrogeno' if m.startswith('9') else 'filobus' if m.startswith('7') else 'diesel'


def converti_v2(prog, m, campo):
    """Riporta il codice corsa nuovo (17 cifre) al codice dello statico tramite le ultime 7 cifre, uniche nella giornata."""
    for e in m.entity:
        if not e.HasField(campo): continue
        t = getattr(e, campo).trip
        if len(t.trip_id) == 17:
            s = prog['_coda7'].get(t.trip_id[-7:])
            if s: t.trip_id = s


def campi_presenti(msg, pre, c):
    for d, v in msg.ListFields():
        k = pre + d.name
        rip = getattr(d, 'is_repeated', None)
        rip = d.label == 3 if rip is None else rip
        for x in (v if rip else [v]):
            c[k] += 1
            if hasattr(x, 'ListFields'): campi_presenti(x, k + '.', c)


def analizza_feed(nome, url, raw, m, prog, campo):
    """Qualita' e struttura di un feed: campi presenti, codici corsa riconosciuti nello statico, direzione, freschezza."""
    from collections import Counter
    c = Counter(); campi_presenti(m, '', c)
    n = len(m.entity); abb = dirok = 0; dirs = Counter(); codici = Counter(); lun = Counter(); eta = []
    trip = prog['_trip']; ora = time.time()
    for e in m.entity:
        if not e.HasField(campo): continue
        x = getattr(e, campo); t = x.trip; tid = t.trip_id
        lun[len(tid)] += 1
        s = prog['_coda7'].get(tid[-7:]) if len(tid) == 17 else tid
        if len(tid) == 17: codici[tid[4:10]] += 1
        if s in trip:
            abb += 1
            pid = prog['corse'][trip[s][0]][0]
            if str(t.direction_id) == prog['_dir'].get(pid, ''): dirok += 1
        dirs[t.direction_id] += 1
        if campo == 'vehicle' and x.timestamp: eta.append(ora - x.timestamp)
    q = {'url': url, 'letto': datetime.now(TZ).isoformat(timespec='seconds'), 'byte': len(raw), 'versione': m.header.gtfs_realtime_version,
         'intestazione_ts': m.header.timestamp, 'ritardo_intestazione_s': int(ora - m.header.timestamp) if m.header.timestamp else None,
         'entita': n, 'corse_riconosciute': abb, 'direzione_coerente': dirok, 'direzioni': {str(k): v for k, v in dirs.items()},
         'lunghezza_codice_corsa': {str(k): v for k, v in lun.items()}, 'codici_6_cifre': dict(codici.most_common(20)),
         'campi': {k: v for k, v in sorted(c.items()) if k.startswith('entity.')},
         'eta_posizioni_mediana_s': int(statistics.median(eta)) if eta else None}
    with LOCK: STATO['qualita'][nome] = q


def confronta_v1_v2(m2):
    m1 = STATO.get('_ultimo_vp1')
    if not m1: return
    a = {e.vehicle.vehicle.id: e.vehicle for e in m1.entity if e.HasField('vehicle')}
    b = {e.vehicle.vehicle.id: e.vehicle for e in m2.entity if e.HasField('vehicle')}
    com = set(a) & set(b)
    stesse = sum(1 for k in com if (a[k].position.latitude, a[k].position.longitude, a[k].timestamp) == (b[k].position.latitude, b[k].position.longitude, b[k].timestamp))
    coda = sum(1 for k in com if a[k].trip.trip_id[-7:] == b[k].trip.trip_id[-7:])
    with LOCK: STATO['qualita']['confronto_posizioni'] = {'mezzi_vecchio': len(a), 'mezzi_nuovo': len(b), 'in_comune': len(com),
        'stessa_posizione_e_ora': stesse, 'stessa_corsa': coda, 'scarto_intestazioni_s': int(m2.header.timestamp - m1.header.timestamp)}


def aggiorna_extra(prog, oss, mz, ora):
    """Per la dashboard nuova: serie dei mezzi in linea, flotta del giorno, passaggi alle fermate."""
    t = int(ora - mz); per_tr = defaultdict(int); in_linea = 0
    fl = oss['_flotta']
    for rec in oss['mezzi']:
        mid = str(rec['id']); tr = TRAZIONE(mid); per_tr[tr] += 1
        if rec['stato'] in ('visto', 'ricostruito'): in_linea += 1
        r = fl.get(mid)
        if r is None: fl[mid] = r = {'trazione': tr, 'prima_s': rec['ts'], 'ultima_s': rec['ts'], 'letture': 0, 'linee': {}}
        r['ultima_s'] = rec['ts']; r['letture'] += 1
        if rec.get('linea'): r['linee'][rec['linea']] = r['linee'].get(rec['linea'], 0) + 1
        k = rec.get('k_prossima'); i = rec.get('corsa')
        if k is None or i is None or rec.get('fase') != 'in_corsa': continue
        pid = prog['corse'][i][0]; chiave = (mid, i); prima = oss['_ultima_k'].get(chiave)
        if prima is not None and k > prima:
            ferm = prog['_ferm'][pid]; ore = prog['_ore'][i]
            for kk in range(prima, min(k, len(ferm))):
                oss['_pass'].append([rec['ts'], ferm[kk], rec.get('linea'), prog['_dir'].get(pid, ''), mid, i, ore[kk]])
        oss['_ultima_k'][chiave] = k
    oss['serie'].append([t, len(oss['mezzi']), in_linea, per_tr.get('elettrico', 0), per_tr.get('diesel', 0), per_tr.get('filobus', 0), per_tr.get('idrogeno', 0)])
    oss['_pass'] = [p for p in oss['_pass'] if p[0] > t - 3 * 3600]


def intervalli(prog, oss, finestra=3600):
    """Per linea e senso: intervalli fra passaggi consecutivi alla stessa fermata nell'ultima ora, osservati e programmati."""
    t = oss['ultima_lettura_s'] or 0
    da = max(t - finestra, (oss['prima_lettura_s'] or t) + 120)   # confronto solo sul periodo osservato
    oss_g, prog_g = defaultdict(list), defaultdict(list)
    for ts, f, ln, d, mid, i, tp in oss['_pass']:
        if ts >= da and ln: oss_g[(ln, d, f)].append(ts)
    for (ln, d, f) in list(oss_g):
        for i, k in prog['_per_fermata'].get(f, []):
            if prog['_linea'][i] != ln or prog['_dir'].get(prog['corse'][i][0], '') != d: continue
            tp = prog['_ore'][i][k]
            if tp is not None and da <= tp <= t: prog_g[(ln, d, f)].append(tp)
    righe = defaultdict(lambda: {'oss': [], 'prog': [], 'pass_oss': 0, 'pass_prog': 0, 'fermate': 0})
    for key, v in oss_g.items():
        r = righe[(key[0], key[1])]; r['fermate'] += 1; r['pass_oss'] += len(v); r['pass_prog'] += len(prog_g.get(key, []))
        for lst, src in ((r['oss'], sorted(v)), (r['prog'], sorted(prog_g.get(key, [])))):
            lst.extend(b - a for a, b in zip(src, src[1:]) if b > a)
    out = []
    for (ln, d), r in sorted(righe.items()):
        def att(h): return round(sum(x * x for x in h) / (2 * sum(h))) if h else None
        def cv(h): return round(statistics.pstdev(h) / statistics.mean(h), 2) if len(h) > 1 else None
        out.append({'linea': ln, 'dir': d, 'fermate': r['fermate'], 'passaggi_osservati': r['pass_oss'], 'passaggi_programmati': r['pass_prog'],
                    'intervallo_mediano_oss_s': int(statistics.median(r['oss'])) if r['oss'] else None,
                    'intervallo_mediano_prog_s': int(statistics.median(r['prog'])) if r['prog'] else None,
                    'attesa_media_oss_s': att(r['oss']), 'attesa_media_prog_s': att(r['prog']), 'irregolarita_oss': cv(r['oss']), 'irregolarita_prog': cv(r['prog'])})
    return {'da_s': da, 'righe': out}


def prossimi(prog, oss, fermata, dopo=3600):
    t = oss['ultima_lettura_s'] or 0
    mezzo = {m['corsa']: m for m in oss['mezzi'] if m.get('corsa') is not None}
    passati = {(p[5], p[1]): p[0] for p in oss['_pass'] if p[1] == fermata}
    out = []
    for i, k in prog['_per_fermata'].get(fermata, []):
        tp = prog['_ore'][i][k]
        if tp is None or not (t - 900 <= tp <= t + dopo): continue
        pid = prog['corse'][i][0]; ferm = prog['_ferm'][pid]
        if k == len(ferm) - 1: continue        # capolinea di arrivo
        rit = oss['_tu'].get(i, {}).get(fermata); m = mezzo.get(i)
        out.append({'corsa': i, 'linea': prog['_linea'][i], 'verso': (prog['fermate'].get(ferm[-1]) or [0, 0, ferm[-1]])[2], 'programmata_s': tp,
                    'ritardo_avm_s': rit, 'prevista_s': tp + rit if rit is not None else None, 'mezzo': m['id'] if m else None,
                    'scarto_s': m.get('scarto_s') if m else None, 'passato_s': passati.get((i, fermata))})
    return sorted(out, key=lambda r: r['prevista_s'] or r['programmata_s'])


def headways_r44(prog, oss):
    """Intervalli fra passaggi nell'ultima ora nello schema della Release 44 (headways/latest.json)."""
    mz = mezzanotte(date.fromisoformat(prog['giornata'])); ora = time.time()
    fine = mz + (oss['ultima_lettura_s'] or 0); inizio = fine - 3600; prima = mz + (oss['prima_lettura_s'] or 0)
    serie = sorted(mz + x[0] for x in oss['serie'] if mz + x[0] >= inizio - 90)
    lacune = [] if serie else [(inizio, fine)]
    if serie and serie[0] > inizio + 75: lacune.append((inizio, serie[0]))
    lacune += [(a + 30, b) for a, b in zip(serie, serie[1:]) if b - a > 75]
    cat, ev = defaultdict(dict), defaultdict(lambda: defaultdict(list))
    for v in prog['varianti']:
        for f in v[4]:
            if f in prog['fermate']: cat[v[1]][f] = {'id': f, 'name': prog['fermate'][f][2]}
    for ts, f, ln, d, mid, i, tp in oss['_pass']:
        t = mz + ts
        if not ln or not (inizio <= t <= fine): continue
        ferm = prog['_ferm'][prog['corse'][i][0]]; dest = (prog['fermate'].get(ferm[-1]) or [0, 0, ferm[-1]])[2]
        ev[ln + '|' + f][(d, dest)].append(t)
    def riassumi(tt):
        tt = sorted(set(tt)); iv = []; esc = 0
        for a, b in zip(tt, tt[1:]):
            if any(a < y and b > x for x, y in lacune): esc += 1
            else: iv.append(b - a)
        return {'passages': len(tt), 'intervals': len(iv), 'excludedIntervals': esc, 'meanSeconds': round(sum(iv) / len(iv), 1) if iv else None, 'first': tt[0], 'last': tt[-1]}
    res = {k: [dict(direction=d, destination=dest, **riassumi(tt)) for (d, dest), tt in g.items()][:40] for k, g in ev.items()}
    cop = max(0, round(3600 - sum(min(b, fine) - max(a, inizio) for a, b in lacune if b > a)))
    return {'schemaVersion': 1, 'generatedAt': ora, 'asOf': fine, 'windowStart': inizio, 'windowEnd': fine, 'lastPositionAt': fine,
            'coverageSeconds': min(3600, cop), 'coverageGaps': lacune, 'catalog': {r: sorted(v.values(), key=lambda s: (s['name'], s['id'])) for r, v in cat.items()},
            'results': res, 'quality': {}, 'method': "Passaggi ricavati dal metodo dei percorsi misurati (feed _v2): un passaggio quando la prossima fermata del mezzo, collocato sul percorso misurato della sua corsa, supera la fermata fra due letture a 30 secondi. Una osservazione per corsa e fermata; sensi e destinazioni separati; intervalli attraverso lacune di lettura esclusi. Non e' conferma di sosta o apertura porte."}


# ---------------- regolarita' in diretta: distanza in minuti fra i mezzi della stessa linea e senso, a ogni lettura
REG = {'gruppo_min_s': 120, 'gruppo_quota': 0.35, 'buco_quota': 1.6, 'storia_s': 4 * 3600}

def _media(v): return sum(v) / len(v) if v else None

def regolarita(prog, oss, linea=None):
    """Intervallo istantaneo. Ogni mezzo abbinato a una corsa (visto o ricostruito) e' collocato sul percorso misurato; la sua
    progressiva diventa 'tempo programmato trascorso dalla partenza' (tau). In ogni linea e senso i mezzi si ordinano per tau:
    la differenza di tau fra un mezzo e quello davanti e' la distanza in minuti fra i due. Stima, non passaggio misurato."""
    t = oss['ultima_lettura_s'] or 0
    gruppi = defaultdict(list)
    for rec in oss['mezzi']:
        i = rec.get('corsa')
        if i is None or rec.get('progressiva_m') is None or not rec.get('linea'): continue
        pid = prog['corse'][i][0]; P = prog['_percorsi'].get(pid); ore = prog['_ore'][i]
        if not P or ore[0] is None or ore[-1] is None: continue
        dur = ore[-1] - ore[0]
        if rec.get('fase') == 'in_attesa': tau = 0
        else:
            tp = ora_programmata_a(P, ore, rec['progressiva_m'])
            if tp is None: continue
            tau = max(0, min(dur, tp - ore[0]))
        ferm = prog['_ferm'][pid]
        gruppi[(rec['linea'], prog['_dir'].get(pid, ''))].append({
            'mezzo': str(rec['id']), 'corsa': i, 'tau_s': int(tau), 'durata_s': int(dur), 'quota': round(tau / dur, 3) if dur else 0,
            'fase': rec.get('fase'), 'stato': rec.get('stato'), 'scarto_s': rec.get('scarto_s'), 'prossima': rec.get('nome_prossima'),
            'partenza_s': ore[0], 'verso': (prog['fermate'].get(ferm[-1]) or [0, 0, ferm[-1]])[2], 'origine': (prog['fermate'].get(ferm[0]) or [0, 0, ferm[0]])[2]})
    # programma: partenze per linea e senso, corse in corsa adesso
    part, in_corsa_p, dur_p = defaultdict(list), defaultdict(int), defaultdict(list)
    for i, (pid, s_, e_) in enumerate(prog['corse']):
        k = (prog['_linea'][i], prog['_dir'].get(pid, ''))
        if t - 2700 <= s_ <= t + 2700: part[k].append(s_); dur_p[k].append(e_ - s_)
        if s_ <= t <= e_: in_corsa_p[k] += 1
    out = []
    for k in sorted(set(gruppi) | {k for k, n in in_corsa_p.items() if n}):
        ln, d = k
        if linea and ln != linea: continue
        mm = sorted(gruppi.get(k, []), key=lambda r: -r['tau_s'])
        pp = sorted(part.get(k, []))
        hp = _media([b - a for a, b in zip(pp, pp[1:]) if b > a])
        for r in mm:
            if r['fase'] == 'in_attesa': r['posizione'] = 'al capolinea di partenza'
            elif r['quota'] >= 0.97: r['posizione'] = 'in arrivo al capolinea'
            else: r['posizione'] = 'in linea'
        corsa = [r for r in mm if r['posizione'] == 'in linea']
        gap = [a['tau_s'] - b['tau_s'] for a, b in zip(corsa, corsa[1:])]
        soglia_g = max(REG['gruppo_min_s'], REG['gruppo_quota'] * hp) if hp else REG['gruppo_min_s']
        soglia_b = REG['buco_quota'] * hp if hp else None
        tratti = []
        for j, r in enumerate(corsa):
            r['davanti_s'] = gap[j - 1] if j > 0 else None
            r['dietro_s'] = gap[j] if j < len(gap) else None
            r['in_gruppo'] = any(x is not None and x < soglia_g for x in (r['davanti_s'], r['dietro_s']))
            r['buco_davanti'] = bool(soglia_b and r['davanti_s'] is not None and r['davanti_s'] > soglia_b)
            if j < len(gap):
                tratti.append({'davanti': r['mezzo'], 'dietro': corsa[j + 1]['mezzo'], 'distanza_s': gap[j],
                               'tipo': 'gruppo' if gap[j] < soglia_g else 'buco' if soglia_b and gap[j] > soglia_b else ''})
        h = _media(gap); cv = (statistics.pstdev(gap) / h) if h and len(gap) > 1 else None
        dmed = statistics.median(dur_p[k]) if dur_p.get(k) else None
        out.append({'linea': ln, 'dir': d, 'verso': mm[0]['verso'] if mm else None, 'origine': mm[0]['origine'] if mm else None,
                    'mezzi_in_corsa': len(corsa), 'mezzi_al_capolinea': len(mm) - len(corsa), 'corse_programmate_in_corsa': in_corsa_p.get(k, 0),
                    'intervallo_programmato_s': round(hp) if hp else None, 'intervallo_stimato_s': round(h) if h else None,
                    'intervallo_da_flotta_s': round(dmed / len(corsa)) if dmed and corsa else None, 'cv': round(cv, 2) if cv is not None else None,
                    'attesa_media_s': round(h / 2 * (1 + cv * cv)) if h and cv is not None else None,
                    'attesa_se_regolare_s': round(hp / 2) if hp else None,
                    'gruppi': sum(1 for x in tratti if x['tipo'] == 'gruppo'), 'buchi': sum(1 for x in tratti if x['tipo'] == 'buco'),
                    'soglia_gruppo_s': round(soglia_g), 'soglia_buco_s': round(soglia_b) if soglia_b else None, 'tratti': tratti if linea else None,
                    'durata_corsa_s': round(dmed) if dmed else None, 'mezzi': mm if linea else None})
    return {'ora_s': t, 'metodo': REG, 'righe': out}


def aggiorna_regolarita(prog, oss):
    """Storia breve per linea e senso (ultime 4 ore): ora, mezzi in corsa, intervallo stimato, cv, attesa, intervallo programmato."""
    t = oss['ultima_lettura_s'] or 0; st = oss.setdefault('_reg', {})
    for r in regolarita(prog, oss)['righe']:
        k = r['linea'] + '|' + r['dir']
        st.setdefault(k, []).append([t, r['mezzi_in_corsa'], r['intervallo_stimato_s'], r['cv'], r['attesa_media_s'], r['intervallo_programmato_s'], r['corse_programmate_in_corsa']])
    for k in st: st[k] = [x for x in st[k] if x[0] > t - REG['storia_s']]


def leggi_avvisi():
    raw = scarica(SA, 5 * 1024 * 1024); m = pb.FeedMessage(); m.ParseFromString(raw)
    testo = lambda ts: next((x.text for x in ts.translation), '') if ts else ''
    av = []
    for e in m.entity:
        if not e.HasField('alert'): continue
        a = e.alert
        av.append({'id': e.id, 'titolo': testo(a.header_text), 'descrizione': testo(a.description_text), 'causa': a.cause, 'effetto': a.effect,
                   'periodi': [[p.start, p.end] for p in a.active_period],
                   'riguarda': [{'linea': x.route_id, 'fermata': x.stop_id, 'corsa': x.trip.trip_id} for x in a.informed_entity]})
    with LOCK:
        STATO['avvisi'] = av
        STATO['qualita']['service-alerts'] = {'url': SA, 'letto': datetime.now(TZ).isoformat(timespec='seconds'), 'byte': len(raw),
                                               'intestazione_ts': m.header.timestamp, 'entita': len(m.entity)}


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
            for f, nome in ((lambda: leggi_previsioni('osservato2', TU2, True), 'trip-updates_v2'),
                            (lambda: leggi_posizioni('osservato2', VP2, True), 'vehicle-positions_v2'), (leggi_avvisi, 'service-alerts')):
                try: f()
                except Exception as e:
                    LOG.warning('errore %s: %s', nome, e)
                    with LOCK: STATO['errori'] = (STATO['errori'] + [[datetime.now(TZ).isoformat(timespec='seconds'), nome + ': ' + str(e)[:180]]])[-20:]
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

    def autorizzato(self):
        """Accesso con utente e password (variabili ACCESSO_UTENTE e ACCESSO_PASSWORD); il servizio gemello entra con il token condiviso."""
        import base64, hmac
        tok = os.environ.get('LETTORE_TOKEN', '')
        if tok and hmac.compare_digest(self.headers.get('x-lettore-token', ''), tok): return True
        u, pw = os.environ.get('ACCESSO_UTENTE', ''), os.environ.get('ACCESSO_PASSWORD', '')
        if not u or not pw: return False               # senza password impostata il sito resta chiuso
        h = self.headers.get('Authorization', '')
        if h.startswith('Basic '):
            try:
                a, _, b = base64.b64decode(h[6:]).decode('utf-8').partition(':')
                if hmac.compare_digest(a, u) and hmac.compare_digest(b, pw): return True
            except Exception: pass
        return False

    def nega(self):
        corpo = 'Accesso riservato'.encode()
        self.send_response(401); self.send_header('WWW-Authenticate', 'Basic realm="Osservatorio", charset="UTF-8"')
        self.send_header('Content-Type', 'text/plain; charset=utf-8'); self.send_header('Content-Length', str(len(corpo))); super().end_headers(); self.wfile.write(corpo)

    def do_HEAD(self):
        if not self.autorizzato(): return self.nega()
        return super().do_HEAD()

    def do_GET(self):
        if self.path != '/health' and not self.autorizzato(): return self.nega()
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
        if p == '/api/lettore-drive':
            try:
                import lettore_drive
                return self.json({k: v for k, v in lettore_drive.STATO.items()})
            except Exception as e: return self.json({'errore': str(e)}, 503)
        if p.startswith('/api/v2/'):
            from urllib.parse import parse_qs
            q = parse_qs(self.path.split('?', 1)[1]) if '?' in self.path else {}
            with LOCK:
                prog = STATO['programma']; o = STATO['osservato2']
                if not prog or not o or not o['letture']: return self.json({'errore': 'in preparazione'}, 503)
                if p == '/api/v2/osservato':
                    doc = {k: v for k, v in o.items() if not k.startswith('_') and k not in ('vist', 'ric')}
                    doc.update(corse=sorted(o['vist'].values()), ricostruite=sorted(o['ric'].values()), generato=datetime.now(TZ).isoformat(timespec='seconds'),
                               servizio_avviato=STATO['avvio'], errori=STATO['errori'][-5:],
                               flotta=[[k, r['trazione'], r['prima_s'], r['ultima_s'], r['letture'], max(r['linee'], key=r['linee'].get) if r['linee'] else None] for k, r in sorted(o['_flotta'].items())])
                    return self.json(doc)
                if p == '/api/v2/qualita': return self.json({'feed': STATO['qualita'], 'errori': STATO['errori'][-10:], 'generato': datetime.now(TZ).isoformat(timespec='seconds')})
                if p == '/api/v2/intervalli': return self.json({'ora_s': o['ultima_lettura_s'], **intervalli(prog, o)})
                if p == '/api/v2/fermata':
                    f = (q.get('id') or [''])[0]
                    return self.json({'fermata': f, 'nome': (prog['fermate'].get(f) or [0, 0, f])[2], 'ora_s': o['ultima_lettura_s'], 'corse': prossimi(prog, o, f)})
                if p == '/api/v2/headways-r44': return self.json(headways_r44(prog, o))
                if p == '/api/v2/regolarita':
                    ln = (q.get('linea') or [None])[0]
                    doc = regolarita(prog, o, ln)
                    if ln: doc['storia'] = {k: v for k, v in o.get('_reg', {}).items() if k.split('|')[0] == ln}
                    doc['linee'] = sorted({x for x in prog['_linea']}, key=lambda x: (len(x), x))
                    return self.json(doc)
                if p == '/api/v2/avvisi': return self.json({'avvisi': STATO['avvisi']})
                if p == '/api/v2/passaggi': return self.json({'campi': ['ora_s', 'fermata', 'linea', 'dir', 'mezzo', 'corsa', 'programmata_s'], 'passaggi': o['_pass'][-6000:]})
            return self.json({'errore': 'indirizzo sconosciuto'}, 404)
        if p in ('/nuova', '/nuova/'): self.path = '/nuova.html'
        if p in ('/regolarita', '/regolarita/'): self.path = '/regolarita.html'
        return super().do_GET()


if __name__ == '__main__':
    threading.Thread(target=ciclo, daemon=True).start()
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lettori'))
        import lettore_drive; lettore_drive.avvia()
    except Exception as e:
        LOG.warning('lettore Drive non avviato: %s', e)
    ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '10000'))), Gestore).serve_forever()
