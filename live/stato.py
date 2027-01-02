"""Eccezioni, utilizzo della flotta per trazione e qualità del feed, calcolati a ogni lettura.

Gli accumuli della giornata stanno in memoria: ripartono da zero a ogni riavvio del
servizio e a ogni nuovo giorno di servizio (ore 04). La pagina lo dichiara.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta

from cfg import D, CFG_FONTE, CFG
TRAZIONI = ('elettrico', 'filobus', 'idrogeno', 'diesel')


def trazione(matr):
    """Convenzione CTM: prefisso E elettrico, 7xx filobus, 9xx idrogeno, il resto diesel."""
    m = str(matr or '').strip().upper()
    if not m or not any(c.isdigit() for c in m):
        return None
    if m.startswith('E'):
        return 'elettrico'
    n = ''.join(c for c in m if c.isdigit())
    if len(n) == 3 and n[0] == '7':
        return 'filobus'
    if len(n) == 3 and n[0] == '9':
        return 'idrogeno'
    return 'diesel'


def giorno_servizio(now):
    return (now.date() if now.hour >= 4 else now.date() - timedelta(days=1)).isoformat()


class Stato:
    def __init__(self, tz):
        self.tz = tz
        self.avvio = datetime.now(tz)
        self._nuovo_giorno(giorno_servizio(self.avvio))
        self.ultima_pos = {}          # matricola -> (x, y, da_quando_ts)
        self.interruzioni = []        # {inizio, fine, motivo}
        self._aperta = None
        self.letture = 0
        self.letture_vuote = 0

    def _nuovo_giorno(self, g):
        self.giorno = g
        self.matr_viste = defaultdict(set)      # trazione -> matricole
        self.corse_viste = defaultdict(set)     # trazione -> corse
        self.picco = {t: 0 for t in TRAZIONI}
        self.picco_ora = {t: None for t in TRAZIONI}

    # ---------- interruzioni del feed ----------
    def _evento(self, vuoto, motivo, now):
        if vuoto and not self._aperta:
            self._aperta = {'inizio': now.strftime('%d/%m %H:%M'), 'fine': None, 'motivo': motivo}
            self.interruzioni.append(self._aperta)
            self.interruzioni[:] = self.interruzioni[-30:]
        elif not vuoto and self._aperta:
            self._aperta['fine'] = now.strftime('%d/%m %H:%M'); self._aperta = None

    def errore_lettura(self, now, motivo):
        self.letture += 1; self.letture_vuote += 1
        self._evento(True, motivo, now)

    # ---------- aggiornamento a ogni lettura ----------
    def aggiorna(self, snap, eta_feed, now):
        g = giorno_servizio(now)
        if g != self.giorno:
            self._nuovo_giorno(g)
        self.letture += 1
        vuoto = snap['mezzi'] == 0 and snap['run_tot'] > 0
        if vuoto:
            self.letture_vuote += 1
        self._evento(vuoto or (eta_feed or 0) > D.get('feed_vecchio_oltre_s', 180), 'feed senza posizioni' if vuoto else 'feed non aggiornato', now)
        ora = defaultdict(int)
        ts_now = now.timestamp()
        vivi = set()
        for l in snap['linee']:
            for d in l['dirs']:
                for m in d['mezzi']:
                    t = trazione(m['matr']) if not m.get('noid') else None
                    m['trazione'] = t
                    if t:
                        ora[t] += 1; self.matr_viste[t].add(m['matr']); self.corse_viste[t].add(m['trip'])
                    # mezzo fermo: stessa posizione (entro 30 m) da oltre 5 minuti durante la corsa
                    key = m['matr']; vivi.add(key)
                    p = (m.get('x'), m.get('y'))
                    old = self.ultima_pos.get(key)
                    if old and p[0] is not None and math.hypot(p[0] - old[0], p[1] - old[1]) < 30:
                        m['fermo_s'] = int(ts_now - old[2])
                    else:
                        self.ultima_pos[key] = (p[0], p[1], ts_now) if p[0] is not None else (0, 0, ts_now)
                        m['fermo_s'] = 0
        for k in list(self.ultima_pos):
            if k not in vivi:
                del self.ultima_pos[k]
        for t in TRAZIONI:
            if ora[t] > self.picco[t]:
                self.picco[t], self.picco_ora[t] = ora[t], now.strftime('%H:%M')
        return {
            'flotta': {'ora': {t: ora[t] for t in TRAZIONI},
                       'matricole_oggi': {t: len(self.matr_viste[t]) for t in TRAZIONI},
                       'corse_oggi': {t: len(self.corse_viste[t]) for t in TRAZIONI},
                       'picco': self.picco, 'picco_ora': self.picco_ora,
                       'dal': max(self.avvio, datetime.fromisoformat(self.giorno).replace(hour=4, tzinfo=self.tz)).strftime('%d/%m %H:%M')},
            'eccezioni': eccezioni(snap),
            'qualita': qualita(snap, eta_feed, self),
        }


def eccezioni(snap):
    out = []
    for l in snap['linee']:
        for x in l.get('miss', []):
            if x['min'] >= D.get('senza_mezzo_dopo_min', 10):
                c = x.get('candidato'); rp = x.get('ritardo_partenza')
                if rp and rp['successiva']:
                    out.append({'tipo': 'non_effettuata', 'grav': 2, 'linea': l['linea'],
                                'testo': f"Corsa delle {x['part']} → {x['dest']} senza mezzo da {x['min']} min · al capolinea {x['orig']} c'è {rp['matr']}, già sulla corsa successiva delle {rp['sua_part']}: probabile corsa non effettuata o fatta senza AVM"})
                elif rp:
                    out.append({'tipo': 'partenza', 'grav': 1, 'linea': l['linea'],
                                'testo': f"Corsa delle {x['part']} → {x['dest']} non ancora partita da {x['min']} min · probabile partenza in ritardo: {rp['matr']} è al capolinea {x['orig']} ({rp['dist']} m), arrivato con la corsa delle {rp['sua_part']}"})
                elif c:
                    out.append({'tipo': 'abbinamento', 'grav': 1, 'linea': l['linea'],
                                'testo': f"Corsa delle {x['part']} → {x['dest']} senza mezzo da {x['min']} min · probabile abbinamento errato: {c['matr']} è a {c['dist']} m dal punto previsto, {c['motivo']}"})
                else:
                    out.append({'tipo': 'senza_mezzo', 'grav': 2, 'linea': l['linea'],
                                'testo': f"Corsa delle {x['part']} → {x['dest']} senza mezzo nel feed da {x['min']} min, nessun mezzo vicino al punto previsto"})
        for d in l['dirs']:
            ms = [m for m in d['mezzi'] if m.get('prog') is not None and not m.get('stato')]
            for a, b in zip(ms, ms[1:]):
                dist = abs(b['prog'] - a['prog']) * (a.get('lung') or 0)
                if a.get('lung') and dist < D.get('accoppiati_sotto_m', 300):
                    out.append({'tipo': 'accoppiati', 'grav': 2, 'linea': l['linea'],
                                'testo': f"{a['matr']} e {b['matr']} a circa {int(dist)} m l'uno dall'altro verso {d['a']}"})
            for m in d['mezzi']:
                if m.get('stato') == 'fuori percorso':
                    out.append({'tipo': 'fuori', 'grav': 1, 'linea': l['linea'], 'testo': f"{m['matr']} fuori percorso (corsa delle {m['part']})"})
                elif m.get('dev') is not None and m['dev'] > D.get('ritardo_eccezione_s', 600):
                    out.append({'tipo': 'ritardo', 'grav': 1, 'linea': l['linea'], 'testo': f"{m['matr']} in ritardo di {m['dev'] // 60} min verso {m['dest']}"})
                if (m.get('fermo_s') or 0) >= D.get('fermo_dopo_s', 300) and not m.get('stato'):
                    out.append({'tipo': 'fermo', 'grav': 1, 'linea': l['linea'],
                                'testo': f"{m['matr']} fermo da {m['fermo_s'] // 60} min tra {m.get('da', '?')} e {m.get('a', '?')}"})
                if (m.get('age') or 0) > D.get('posizione_vecchia_oltre_s', 180):
                    out.append({'tipo': 'vecchia', 'grav': 0, 'linea': l['linea'], 'testo': f"{m['matr']}: ultima posizione di {m['age'] // 60} min fa"})
    out.sort(key=lambda e: (-e['grav'], e['linea']))
    return out


def qualita(snap, eta_feed, st):
    viste = sum(l['run'] - len([x for x in l.get('miss', [])]) for l in snap['linee'])
    tot = snap['run_tot']
    scarti = [abs(m['dev'] - m['ctm']) for l in snap['linee'] for d in l['dirs'] for m in d['mezzi']
              if m.get('dev') is not None and m.get('ctm') is not None]
    scarti.sort()
    return {'eta_feed_s': eta_feed, 'mezzi': snap['mezzi'], 'corse_in_viaggio': tot,
            'corse_con_mezzo': max(0, viste), 'completezza': round(viste / tot, 3) if tot else None,
            'scarto_gps_ctm_mediano_s': scarti[len(scarti) // 2] if scarti else None, 'n_confronti': len(scarti),
            'letture': st.letture, 'letture_vuote': st.letture_vuote,
            'interruzioni': list(reversed(st.interruzioni)), 'dal': st.avvio.strftime('%d/%m %H:%M'),
            'matrice': {'trovata': CFG_FONTE is not None, 'versione': (CFG or {}).get('versione'), 'periodo': (CFG or {}).get('periodo'), 'soglie': D, 'qualita': (CFG or {}).get('qualita')}}
