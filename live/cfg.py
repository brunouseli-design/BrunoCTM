"""Matrice unica del progetto (config/progetto.json), vista dalla diretta."""
import json as _json
from pathlib import Path as _Path
def _carica_cfg():
    for p in (_Path(__file__).resolve().parent.parent / 'config' / 'progetto.json', _Path(__file__).resolve().parent / 'progetto.json'):
        if p.is_file():
            return _json.loads(p.read_text(encoding='utf-8')), str(p)
    return None, None
CFG, CFG_FONTE = _carica_cfg()
D = (CFG or {}).get('diretta', {})
