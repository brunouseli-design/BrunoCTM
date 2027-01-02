"""Fotografia 'Mezzi CTM per linea' calcolata sul server dal feed _v2 e dallo statico del giorno.

Stessa struttura dati della pagina artefatto 'Mezzi CTM per linea' (linee → versi → mezzi),
con gli stessi criteri: anticipo oltre 1 min, ritardo oltre 5 min, posizione collocata
in proporzione al percorso tra le fermate della corsa.
"""
import csv, io, math, zipfile
from collections import defaultdict
from datetime import datetime, timedelta

from google.transit import gtfs_realtime_pb2 as pb

# Colori delle linee (dallo statico di novembre: il nuovo statico non li riporta)
COLORI = {"1": "C20E1A", "10": "7B4889", "10S": "7B4889", "13": "834C2E", "15": "A39031", "16": "293F86", "17": "C63629",
          "18": "D67C1C", "19": "A4C137", "19S": "A4C137", "1L": "C20E1A", "1N": "002649", "1Q": "969836", "20": "AB7BB0",
          "29": "009AB2", "29S": "009AB2", "2L": "969836", "3": "6C671D", "30": "772E2C", "30R": "772E2C", "30S": "772E2C",
          "31R": "BD8518", "40": "D9861C", "41": "FFED00", "5": "32663F", "511": "32663F", "5S": "32663F", "6": "4BAFE8",
          "7": "0075BB", "8": "D3711C", "8A": "D3711C", "8H": "D3711C", "9": "A89F32", "9A": "A89F32", "9N": "002649",
          "9S": "A89F32", "C": "DC911B", "ER": "DD3333", "GSS": "4570B4", "L": "C4007A", "M": "FFED00", "MS": "FFED00",
          "P": "A89F32", "PF": "C4007A", "PQ": "5B730E", "QEX": "000000", "QS": "0094D8", "QSA": "80AADC", "QSB": "0094D8",
          "U_EX": "7B4889"}
LAT0, LON0 = 39.23, 9.11
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540
from cfg import D
FUORI_M = D.get('fuori_percorso_oltre_m', 300)
RAGGIO_ABB = D.get('abbinamento_raggio_m', 500)
RAGGIO_CAP = D.get('capolinea_raggio_m', 400)


def _secs(t):
    h, m, s = map(int, t.split(':')); return h * 3600 + m * 60 + s


def _testo(hexc):
    r, g, b = (int(hexc[i:i + 2], 16) for i in (0, 2, 4))
    return '000000' if 0.299 * r + 0.587 * g + 0.114 * b > 150 else 'FFFFFF'


def carica_statico(raw, giorni):
    """Indice compatto limitato alle corse dei giorni indicati (AAAAMMGG)."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    rd = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), 'utf-8-sig'))
    by_date = defaultdict(set)
    for r in rd('calendar_dates.txt'):
        if r.get('exception_type', '1') == '1':
            by_date[r['date']].add(r['service_id'])
    serv = set().union(*(by_date.get(g, set()) for g in giorni))
    routes = {r['route_id']: r.get('route_short_name') or r['route_id'] for r in rd('routes.txt')}
    stops, sidx = [], {}
    for s in rd('stops.txt'):
        sidx[s['stop_id']] = len(stops)
        stops.append(((float(s['stop_lon']) - LON0) * KX, (float(s['stop_lat']) - LAT0) * KY, s['stop_name']))
    trips = {}
    for t in rd('trips.txt'):
        if t['service_id'] in serv:
            trips[t['trip_id']] = {'route': routes.get(t['route_id'], t['route_id']), 'dir': int(t.get('direction_id') or 0),
                                   'service': t['service_id'], 'head': t.get('trip_headsign', ''), 'st': []}
    for st in rd('stop_times.txt'):
        t = trips.get(st['trip_id'])
        if t is not None:
            tm = st.get('arrival_time') or st.get('departure_time')
            t['st'].append((int(st['stop_sequence']), sidx.get(st['stop_id']), _secs(tm)))
    for t in trips.values():
        t['st'].sort(); t['stops'] = [x[1] for x in t['st']]; t['times'] = [x[2] for x in t['st']]; del t['st']
        cum = [0.0]
        for a, b in zip(t['stops'], t['stops'][1:]):
            cum.append(cum[-1] + math.hypot(stops[b][0] - stops[a][0], stops[b][1] - stops[a][1]))
        t['cum'] = cum
    trips = {k: v for k, v in trips.items() if len(v['stops']) >= 2}
    by7 = defaultdict(list)
    for k in trips:
        by7[k[-7:]].append(k)
    return {'by_date': dict(by_date), 'stops': stops, 'trips': trips, 'by7': dict(by7)}


def _colloca(t, stops, x, y, sec):
    """Segmento più vicino (a parità di distanza, il più coerente con l'orario)."""
    best = None
    for i in range(len(t['stops']) - 1):
        ax, ay, _ = stops[t['stops'][i]]; bx, by, _ = stops[t['stops'][i + 1]]
        dx, dy = bx - ax, by - ay; L2 = dx * dx + dy * dy
        u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
        d = math.hypot(ax + u * dx - x, ay + u * dy - y)
        sched = t['times'][i] + u * (t['times'][i + 1] - t['times'][i])
        cost = d + abs(sec - sched) / 10
        if best is None or cost < best[0]:
            best = (cost, i, u, d, sched)
    _, i, u, d, sched = best
    if d > FUORI_M:
        return {'prog': None, 'stato': 'fuori percorso'}
    tot = t['cum'][-1] or 1
    prog = (t['cum'][i] + u * (t['cum'][i + 1] - t['cum'][i])) / tot
    out = {'prog': round(prog, 3), 'da': stops[t['stops'][i]][2], 'a': stops[t['stops'][i + 1]][2]}
    if prog < 0.02 and sec <= t['times'][0] + 60:
        out['stato'] = 'capolinea'
    elif prog > 0.98:
        out['stato'] = 'arrivato'
    else:
        out['dev'] = int(sec - sched)
    return out


def _attesa(t, stops, s):
    """Punto in cui l'orario colloca la corsa all'istante s."""
    ts = t['times']
    for i in range(len(ts) - 1):
        if ts[i] <= s <= ts[i + 1]:
            u = 0 if ts[i + 1] == ts[i] else (s - ts[i]) / (ts[i + 1] - ts[i])
            a, b = stops[t['stops'][i]], stops[t['stops'][i + 1]]
            return a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1])
    a = stops[t['stops'][-1]]; return a[0], a[1]


def _hm(s):
    s = int(s) % 86400; return f'{s // 3600:02d}:{s // 60 % 60:02d}'


def fotografia(vp_raw, tu_raw, st, now):
    """now: datetime con fuso Europa/Roma."""
    f = pb.FeedMessage.FromString(vp_raw)
    head = f.header.timestamp or int(now.timestamp())
    oggi = now.date(); ieri = oggi - timedelta(days=1)
    mezzanotte = datetime.combine(oggi, datetime.min.time(), now.tzinfo).timestamp()
    serv_oggi = st['by_date'].get(oggi.strftime('%Y%m%d'), set())
    serv_ieri = st['by_date'].get(ieri.strftime('%Y%m%d'), set())
    off = lambda t: 0 if t['service'] in serv_oggi else 86400 if t['service'] in serv_ieri else None
    ctm = {}
    if tu_raw:
        for e in pb.FeedMessage.FromString(tu_raw).entity:
            if e.HasField('trip_update') and e.trip_update.stop_time_update:
                u = e.trip_update.stop_time_update[0]
                d = u.arrival.delay if u.HasField('arrival') and u.arrival.HasField('delay') else (
                    u.departure.delay if u.HasField('departure') and u.departure.HasField('delay') else None)
                if d is not None:
                    ctm[e.trip_update.trip.trip_id] = int(d)
    trips, stops = st['trips'], st['stops']
    rows, visti, liberi = [], set(), []
    for e in f.entity:
        if not e.HasField('vehicle'):
            continue
        v = e.vehicle; tid = v.trip.trip_id
        cands = [k for k in st['by7'].get(tid[-7:], []) if off(trips[k]) is not None] if tid else []
        if len(cands) != 1:
            lab = v.vehicle.label or v.vehicle.id
            if lab:
                liberi.append({'matr': lab, 'x': (v.position.longitude - LON0) * KX, 'y': (v.position.latitude - LAT0) * KY,
                               'motivo': 'senza corsa nel feed' if not tid else 'corsa non presente nello statico'})
            continue
        k = cands[0]; t = trips[k]; visti.add(k)
        ts = v.timestamp or head
        sec = ts - mezzanotte + off(t)
        x, y = (v.position.longitude - LON0) * KX, (v.position.latitude - LAT0) * KY
        lab = v.vehicle.label or v.vehicle.id
        rows.append({'matr': lab or _hm(t['times'][0]), 'noid': not lab, 'id': v.vehicle.id, 'trip': k, 'linea': t['route'],
                     'dir': t['dir'], 'dest': t['head'] or stops[t['stops'][-1]][2], 'orig': stops[t['stops'][0]][2],
                     'part': _hm(t['times'][0]), 'age': int(head - ts), 'ctm': ctm.get(tid), 'x': round(x), 'y': round(y),
                     'lung': int(t['cum'][-1]), 'fine_min': int((sec - t['times'][-1]) // 60), **_colloca(t, stops, x, y, sec)})
    sec_oggi = now.timestamp() - mezzanotte
    ora_h = now.hour
    run, miss, prev = defaultdict(int), defaultdict(list), defaultdict(int)
    for k, t in trips.items():
        o = off(t)
        if o is None:
            continue
        s = sec_oggi + o
        if o == 0 and ora_h * 3600 <= t['times'][0] < (ora_h + 1) * 3600:
            prev[t['route']] += 1
        if t['times'][0] <= s <= t['times'][-1]:
            run[t['route']] += 1
            if k not in visti and s - t['times'][0] >= 60:
                a0 = stops[t['stops'][0]]
                miss[t['route']].append({'part': _hm(t['times'][0]), 'dest': t['head'] or stops[t['stops'][-1]][2],
                                         'min': int((s - t['times'][0]) // 60), 'xy': _attesa(t, stops, s),
                                         'cap': (a0[0], a0[1]), 'orig': a0[2]})
    # mezzo probabilmente abbinato male: non abbinato, oppure su una corsa finita da oltre 5 minuti,
    # entro 500 m dal punto in cui l'orario colloca la corsa senza mezzo
    pool = liberi + [{'matr': m['matr'], 'x': m['x'], 'y': m['y'],
                      'motivo': f"abbinato a una corsa della linea {m['linea']} finita da {m['fine_min']} min"}
                     for m in rows if m['fine_min'] >= 5 and not m['noid']]
    usati = set()
    for r, lst in miss.items():
        for x in sorted(lst, key=lambda x: -x['min']):
            ex, ey = x.pop('xy'); cx, cy = x.pop('cap')
            # partenza in ritardo: un mezzo della stessa linea è ancora vicino al capolinea di partenza
            vic = min(((math.hypot(m['x'] - cx, m['y'] - cy), m) for m in rows
                       if m['linea'] == r and m['matr'] not in usati and not m['noid']), key=lambda z: z[0], default=None)
            if vic and vic[0] <= RAGGIO_CAP:
                usati.add(vic[1]['matr'])
                x['ritardo_partenza'] = {'matr': vic[1]['matr'], 'dist': int(vic[0]), 'sua_part': vic[1]['part'],
                                         'successiva': vic[1]['part'] > x['part'] and vic[1].get('stato') != 'arrivato'}
                continue
            best = min(((math.hypot(c['x'] - ex, c['y'] - ey), c) for c in pool if c['matr'] not in usati),
                       key=lambda z: z[0], default=None)
            if best and best[0] <= RAGGIO_ABB:
                usati.add(best[1]['matr'])
                x['candidato'] = {'matr': best[1]['matr'], 'dist': int(best[0]), 'motivo': best[1]['motivo']}
    per = defaultdict(lambda: defaultdict(list))
    for m in rows:
        per[m['linea']][m['dir']].append(m)
    tutte = sorted(set(per) | set(run), key=lambda r: (len(r), r))
    linee = []
    for r in tutte:
        dirs = []
        for dk, ms in sorted(per[r].items()):
            c = defaultdict(int)
            for m in ms:
                c[(m['orig'], m['dest'])] += 1
            da, a = max(c.items(), key=lambda kv: kv[1])[0]
            ms.sort(key=lambda m: m['prog'] if m['prog'] is not None else (1 if m.get('stato') == 'arrivato' else 0))
            dirs.append({'dir': dk, 'da': da, 'a': a, 'mezzi': ms})
        col = COLORI.get(r, '5D6963')
        linee.append({'linea': r, 'colore': col, 'testo': _testo(col), 'dirs': dirs, 'prev': prev[r], 'run': run[r],
                      'misti': [], 'miss': sorted(miss[r], key=lambda x: -x['min'])})
    ora = datetime.fromtimestamp(head, now.tzinfo)
    return {'ts': head, 'ora': ora.strftime('%d/%m/%Y %H:%M'), 'mezzi': len(rows), 'linee': linee, 'source': 'ctm',
            'non_abbinati': [{'matr': c['matr'], 'motivo': c['motivo']} for c in liberi],
            'fascia': f'{ora_h:02d}:00–{ora_h:02d}:59', 'prev_tot': sum(prev.values()), 'run_tot': sum(run.values())}
