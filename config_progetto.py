"""Lettore della matrice unica config/progetto.json (usato da raccolta e diretta)."""
import json
from datetime import date, datetime
from pathlib import Path

PERCORSI = [Path(__file__).resolve().parent / 'config' / 'progetto.json']


def carica(percorsi=None):
    for p in percorsi or PERCORSI:
        if p.is_file():
            return json.loads(p.read_text(encoding='utf-8'))
    raise FileNotFoundError('config/progetto.json non trovato')


C = carica()
P = C['periodo']
FIRST = date.fromisoformat(P['primo_giorno_servizio'])
LAST = date.fromisoformat(P['ultimo_giorno_servizio'])
STOP_UTC = datetime.fromisoformat(P['stop_sicurezza_utc']).timestamp()
EXPIRY = datetime.fromisoformat(P['scadenza_supervisore_roma']).timestamp()
