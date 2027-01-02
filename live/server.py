"""CTM servizio live: lettura in diretta del feed pubblico CTM (solo lettura).

Servizio separato dall'archivio (ctm-monitor): non legge né scrive il suo disco.
Ogni 30 s legge vehicle-positions_v2; ogni 4 h al massimo lo statico.
Accesso: Basic auth, utente "bruno", password nella variabile LIVE_PASSWORD.
"""
import base64, csv, hmac, io, json, logging, os, threading, time, zipfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2 as pb

import mezzi
import stato as stato_mod

TZ = ZoneInfo('Europe/Rome')
BASE = 'https://flashnetctm.miz.it/download/gtfs/'
VP = BASE + 'gtfs-rt-vehicle-positions_v2.pb'
TU = BASE + 'gtfs-rt-trip-updates_v2.pb'
STATIC = BASE + 'estrazione_gtfs.zip'
from cfg import D as _D, CFG as _CFG
POLL = _D.get('lettura_s', 30)
STATIC_EVERY = ((_CFG or {}).get('raccolta', {}).get('statico_ogni_h', 4)) * 3600
LOG = logging.getLogger('ctm-live')
HERE = Path(__file__).parent
LOCK = threading.Lock()
S = {'static': None, 'static_at': 0, 'static_error': None,
     'feed': None, 'feed_at': 0, 'feed_error': None, 'mz_static': None, 'mezzi': None, 'mezzi_error': None, 'extra': None}
ST = stato_mod.Stato(TZ)


def get(url, limit):
    req = Request(url, headers={'User-Agent': 'ctm-servizio-live/1'})
    with urlopen(req, timeout=60) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError('risposta troppo grande')
    return data


def secs(t):
    h, m, s = map(int, t.split(':'))
    return h * 3600 + m * 60 + s


def load_static(raw):
    """Indici leggeri: linee, corse del giorno con orari di inizio e fine."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    rd = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), 'utf-8-sig'))
    routes = {r['route_id']: r.get('route_short_name') or r['route_id'] for r in rd('routes.txt')}
    by_date = defaultdict(set)
    if 'calendar_dates.txt' in z.namelist():
        for r in rd('calendar_dates.txt'):
            if r.get('exception_type', '1') == '1':
                by_date[r['date']].add(r['service_id'])
    trips = {}
    for t in rd('trips.txt'):
        trips[t['trip_id']] = {'route': routes.get(t['route_id'], t['route_id']),
                               'dir': t.get('direction_id', ''), 'service': t['service_id']}
    span = {}
    for st in rd('stop_times.txt'):
        a = st.get('arrival_time') or st.get('departure_time')
        if not a:
            continue
        x = secs(a); k = st['trip_id']; lo, hi = span.get(k, (x, x))
        span[k] = (min(lo, x), max(hi, x))
    for k, (lo, hi) in span.items():
        if k in trips:
            trips[k]['start'], trips[k]['end'] = lo, hi
    by7 = {}
    for k in trips:
        by7.setdefault(k[-7:], []).append(k)
    return {'routes': routes, 'by_date': dict(by_date), 'trips': trips, 'by7': by7}


def refresh_static():
    try:
        raw = get(STATIC, 80 * 1024 * 1024)
        st = load_static(raw)
        oggi = datetime.now(TZ).date()
        mz = mezzi.carica_statico(raw, [(oggi + timedelta(days=d)).strftime('%Y%m%d') for d in (-1, 0, 1)])
        del raw
        with LOCK:
            S['static'], S['static_at'], S['static_error'], S['mz_static'] = st, time.time(), None, mz
        LOG.info('LIVE_STATIC_READY trips=%s', len(st['trips']))
    except Exception as e:
        with LOCK:
            S['static_error'] = type(e).__name__
        LOG.warning('LIVE_STATIC_ERROR %s', type(e).__name__)


def service_day(now):
    """Giorno di servizio e secondi dalla sua mezzanotte (notturne fino alle 04)."""
    d = now.date() if now.hour >= 4 else now.date() - timedelta(days=1)
    midnight = datetime.combine(d, datetime.min.time(), TZ)
    return d, (now - midnight).total_seconds()


def build(feed_raw, st, now):
    f = pb.FeedMessage.FromString(feed_raw)
    day, sec = service_day(now)
    services = st['by_date'].get(day.strftime('%Y%m%d'), set()) if st else set()
    vehicles, seen, unmatched = [], set(), 0
    for e in f.entity:
        if not e.HasField('vehicle'):
            continue
        v = e.vehicle; tid = v.trip.trip_id if v.HasField('trip') else ''
        trip = None
        if st and tid:
            cands = [k for k in st['by7'].get(tid[-7:], []) if st['trips'][k]['service'] in services]
            if len(cands) == 1:
                trip = cands[0]
        if tid and not trip:
            unmatched += 1
        info = st['trips'][trip] if trip else {}
        if trip:
            seen.add(trip)
        ts = v.timestamp or f.header.timestamp
        vehicles.append({'matricola': v.vehicle.label or v.vehicle.id, 'linea': info.get('route'),
                         'verso': info.get('dir'), 'corsa': trip,
                         'lat': round(v.position.latitude, 6), 'lon': round(v.position.longitude, 6),
                         'eta_s': int(now.timestamp() - ts) if ts else None})
    scheduled = defaultdict(set)
    if st:
        for k, t in st['trips'].items():
            if t['service'] in services and t.get('start', 1e9) <= sec <= t.get('end', -1):
                scheduled[(t['route'], t['dir'])].add(k)
    lines = {}
    for v in vehicles:
        if v['linea']:
            lines.setdefault((v['linea'], v['verso']), {'visti': 0})['visti'] += 1
    for key, ks in scheduled.items():
        row = lines.setdefault(key, {'visti': 0})
        row['programmati_ora'] = len(ks); row['programmati_visti'] = len(ks & seen)
    tot = sum(len(k) for k in scheduled.values())
    return {'generato': now.isoformat(timespec='seconds'), 'giorno_servizio': day.isoformat(),
            'feed_header': datetime.fromtimestamp(f.header.timestamp, TZ).isoformat(timespec='seconds') if f.header.timestamp else None,
            'eta_feed_s': int(now.timestamp() - f.header.timestamp) if f.header.timestamp else None,
            'mezzi': len(vehicles), 'corse_non_abbinate': unmatched,
            'corse_programmate_ora': tot, 'corse_programmate_viste': len(seen & set().union(*scheduled.values())) if scheduled else 0,
            'completezza': round(len(seen & set().union(*scheduled.values())) / tot, 3) if tot else None,
            'linee': [{'linea': k[0], 'verso': k[1], **v} for k, v in sorted(lines.items(), key=lambda x: (str(x[0][0]).zfill(4), x[0][1]))],
            'veicoli': vehicles,
            'nota': 'Dati stimati dal feed GTFS-RT pubblico CTM (vehicle-positions_v2). Corsa abbinata allo statico con le ultime 7 cifre.'}


def loop():
    while True:
        if time.time() - S['static_at'] >= STATIC_EVERY or (S['static'] is None and time.time() - S['static_at'] >= 600):
            S['static_at'] = time.time(); refresh_static()
        try:
            raw = get(VP, 20 * 1024 * 1024)
            out = build(raw, S['static'], datetime.now(TZ))
            with LOCK:
                S['feed'], S['feed_at'], S['feed_error'] = out, time.time(), None
            if S['mz_static']:
                try:
                    tu = get(TU, 20 * 1024 * 1024)
                except Exception:
                    tu = None
                now = datetime.now(TZ)
                snap = mezzi.fotografia(raw, tu, S['mz_static'], now)
                extra = ST.aggiorna(snap, out.get('eta_feed_s'), now)
                with LOCK:
                    S['mezzi'], S['mezzi_error'], S['extra'] = snap, (None if tu else 'ritardi CTM non disponibili'), extra
        except Exception as e:
            with LOCK:
                S['feed_error'] = type(e).__name__
            ST.errore_lettura(datetime.now(TZ), 'lettura non riuscita')
            LOG.warning('LIVE_FEED_ERROR %s', type(e).__name__)
        time.sleep(POLL)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        self.send_response(code); self.send_header('Content-Type', ctype)
        self.send_header('Cache-Control', 'no-store'); self.send_header('X-Robots-Tag', 'noindex, nofollow')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path == '/robots.txt':
            return self.send(200, b'User-agent: *\nDisallow: /\n', 'text/plain')
        if self.path == '/health':
            return self.send(200, b'ok', 'text/plain')
        # Percorso segreto (variabile LIVE_PATH, mai nel codice): fuori da lì il sito non esiste (404, nessuna richiesta di password)
        pre = '/' + os.environ.get('LIVE_PATH', '').strip('/')
        if pre == '/' or not (self.path == pre or self.path.startswith(pre + '/')):
            return self.send(404, b'', 'text/plain')
        if self.path == pre:
            self.send_response(301); self.send_header('Location', pre + '/'); self.end_headers(); return
        self.path = self.path[len(pre):] or '/'
        pw = os.environ.get('LIVE_PASSWORD', '')
        want = 'Basic ' + base64.b64encode(('bruno:' + pw).encode()).decode()
        if not pw or not hmac.compare_digest(self.headers.get('Authorization', ''), want):
            self.send_response(401); self.send_header('WWW-Authenticate', 'Basic realm="CTM live"'); self.end_headers(); return
        if self.path.startswith('/api/live.json'):
            with LOCK:
                out = dict(S['feed'] or {}); out['errore_feed'] = S['feed_error']; out['errore_statico'] = S['static_error']
            return self.send(200, json.dumps(out, ensure_ascii=False).encode(), 'application/json; charset=utf-8')
        if self.path.startswith('/api/mezzi.json'):
            with LOCK:
                out = dict(S['mezzi'] or {'errore': S['feed_error'] or S['static_error'] or 'in preparazione'})
                if S['mezzi_error']:
                    out['errore'] = S['mezzi_error']
            return self.send(200, json.dumps(out, ensure_ascii=False).encode(), 'application/json; charset=utf-8')
        if self.path.startswith('/api/stato.json'):
            with LOCK:
                out = dict(S['extra'] or {'errore': 'in preparazione'})
            return self.send(200, json.dumps(out, ensure_ascii=False).encode(), 'application/json; charset=utf-8')
        if self.path in ('/', '/index.html', '/mezzi', '/mezzi.html'):
            return self.send(200, (HERE / 'app.html').read_bytes(), 'text/html; charset=utf-8')
        if self.path == '/tecnico':
            return self.send(200, (HERE / 'index.html').read_bytes(), 'text/html; charset=utf-8')
        self.send(404, b'', 'text/plain')


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    LOG.info('matrice di progetto: %s', 'trovata, versione ' + str((_CFG or {}).get('versione')) if _CFG else 'NON trovata, soglie predefinite')
    threading.Thread(target=loop, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '10000'))), H).serve_forever()
