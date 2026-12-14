#!/usr/bin/env python3
"""Archivio AVM su Google Drive (servizio Render separato, sola lettura dei feed pubblici CTM).

Ogni 30 secondi scarica i due feed GTFS-RT cosi' come li pubblica l'AVM e li carica, byte per byte,
nella cartella Drive "Osservazione servizio AVM" (cartella radice data da rclone, variabile
RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID), in sottocartelle AAAA-MM-GG/HH (ora di Roma):
    AAAA-MM-GG/HH/AAAAMMGGTHHMMSSZ-vehicle-positions.pb
    AAAA-MM-GG/HH/AAAAMMGGTHHMMSSZ-trip-updates.pb
Il nome porta l'ora del feed (header.timestamp, UTC). Se il feed non e' cambiato dall'ultima lettura
(stessi byte) non si ricarica: si registra solo nel registro.
Il GTFS statico si controlla all'avvio e ogni 30 minuti; si archivia solo quando il contenuto cambia:
    statico/AAAAMMGGTHHMMSSZ-estrazione_gtfs.zip
Un registro giornaliero AAAA-MM-GG/registro.csv elenca ogni lettura (ora, feed, byte, sha256, esito).
Su /health e / il servizio mostra lo stato: ultima lettura, file caricati, errori.
Nessun file viene cancellato o sovrascritto in Drive."""
import hashlib, io, json, logging, os, subprocess, threading, time, zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

FEED = {'vehicle-positions': 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-vehicle-positions.pb',
        'trip-updates': 'https://flashnetctm.miz.it/download/gtfs/gtfs-rt-trip-updates.pb'}
STATICO = 'https://flashnetctm.miz.it/download/gtfs/estrazione_gtfs.zip'
POLL, POLL_STATICO = 30, 1800
REMOTO = 'gdrive:'
TZ = ZoneInfo('Europe/Rome')
TMP = '/tmp/archivio'
os.makedirs(TMP, exist_ok=True)
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
LOG = logging.getLogger('archivio')
STATO = {'avvio': datetime.now(TZ).isoformat(timespec='seconds'), 'letture': 0, 'caricati': 0, 'invariati': 0,
         'errori': 0, 'ultimi_errori': [], 'ultima': {}, 'statico': None}
LOCK = threading.Lock()


def scarica(url, limite=80 * 1024 * 1024):
    with urlopen(Request(url, headers={'User-Agent': 'CTM-archivio-AVM/1.0 (sola lettura)'}), timeout=25) as r:
        dati = r.read(limite + 1)
    if len(dati) > limite: raise ValueError('risposta troppo grande')
    return dati


def ora_feed(dati):
    """header.timestamp del FeedMessage (campo 1 dell'header, varint), letto senza librerie."""
    try:
        from google.transit import gtfs_realtime_pb2 as pb
        m = pb.FeedMessage(); m.ParseFromString(dati)
        return int(m.header.timestamp) or None
    except Exception:
        return None


def carica(locale, remoto):
    r = subprocess.run(['rclone', 'copyto', locale, REMOTO + remoto, '--retries', '3', '--low-level-retries', '5',
                        '--drive-chunk-size', '8M', '--no-traverse'], capture_output=True, text=True, timeout=180)
    if r.returncode != 0: raise RuntimeError((r.stderr or r.stdout).strip()[-300:])


def errore(msg):
    LOG.warning(msg)
    with LOCK:
        STATO['errori'] += 1
        STATO['ultimi_errori'] = (STATO['ultimi_errori'] + [[datetime.now(TZ).isoformat(timespec='seconds'), msg[:300]]])[-10:]


REGISTRO = {'giorno': None, 'righe': []}
def registra(adesso, feed, nbyte, sha, esito, nome):
    g = adesso.strftime('%Y-%m-%d')
    if REGISTRO['giorno'] != g: REGISTRO.update(giorno=g, righe=['ora_lettura_roma,feed,byte,sha256,esito,file'])
    REGISTRO['righe'].append(f'{adesso.isoformat(timespec="seconds")},{feed},{nbyte},{sha},{esito},{nome}')


def scrivi_registro():
    if not REGISTRO['giorno']: return
    p = os.path.join(TMP, 'registro.csv')
    with open(p, 'w') as f: f.write('\n'.join(REGISTRO['righe']) + '\n')
    carica(p, f"{REGISTRO['giorno']}/registro.csv")


def ciclo_rt():
    ultimo_sha = {}
    ultimo_registro = 0
    while True:
        t0 = time.time(); adesso = datetime.now(TZ)
        for feed, url in FEED.items():
            try:
                dati = scarica(url); sha = hashlib.sha256(dati).hexdigest()
                with LOCK: STATO['letture'] += 1
                if ultimo_sha.get(feed) == sha:
                    registra(adesso, feed, len(dati), sha[:16], 'invariato', '')
                    with LOCK: STATO['invariati'] += 1
                    continue
                ts = ora_feed(dati)
                utc = datetime.fromtimestamp(ts, timezone.utc) if ts else datetime.now(timezone.utc)
                roma = utc.astimezone(TZ)
                nome = f"{roma:%Y-%m-%d}/{roma:%H}/{utc:%Y%m%dT%H%M%SZ}-{feed}.pb"
                loc = os.path.join(TMP, feed + '.pb')
                with open(loc, 'wb') as f: f.write(dati)
                carica(loc, nome)
                ultimo_sha[feed] = sha
                registra(adesso, feed, len(dati), sha[:16], 'caricato', nome)
                with LOCK:
                    STATO['caricati'] += 1
                    STATO['ultima'][feed] = {'file': nome, 'byte': len(dati), 'ora_feed_utc': utc.isoformat(), 'caricato': datetime.now(TZ).isoformat(timespec='seconds')}
            except Exception as e:
                registra(adesso, feed, 0, '', 'errore', '')
                errore(f'{feed}: {e}')
        if time.time() - ultimo_registro > 300:   # registro della giornata aggiornato ogni 5 minuti
            try: scrivi_registro(); ultimo_registro = time.time()
            except Exception as e: errore(f'registro: {e}')
        time.sleep(max(1, POLL - (time.time() - t0)))


def ciclo_statico():
    ultimo = None
    while True:
        try:
            dati = scarica(STATICO)
            with zipfile.ZipFile(io.BytesIO(dati)) as z:   # impronta del contenuto, non della data del pacchetto
                imp = hashlib.sha256(json.dumps(sorted((i.filename, i.CRC, i.file_size) for i in z.infolist())).encode()).hexdigest()[:16]
            if imp != ultimo:
                utc = datetime.now(timezone.utc)
                nome = f"statico/{utc:%Y%m%dT%H%M%SZ}-estrazione_gtfs.zip"
                loc = os.path.join(TMP, 'statico.zip')
                with open(loc, 'wb') as f: f.write(dati)
                carica(loc, nome); ultimo = imp
                with LOCK: STATO['statico'] = {'file': nome, 'byte': len(dati), 'impronta': imp, 'controllato': datetime.now(TZ).isoformat(timespec='seconds')}
                LOG.info('statico archiviato %s', nome)
            else:
                with LOCK: STATO['statico']['controllato'] = datetime.now(TZ).isoformat(timespec='seconds')
        except Exception as e:
            errore(f'statico: {e}')
        time.sleep(POLL_STATICO)


class Stato(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        with LOCK: dati = json.dumps(STATO, ensure_ascii=False, indent=1).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(dati))); self.end_headers(); self.wfile.write(dati)


if __name__ == '__main__':
    if not os.environ.get('RCLONE_CONFIG_GDRIVE_TOKEN'): LOG.warning('manca RCLONE_CONFIG_GDRIVE_TOKEN: i caricamenti falliranno')
    threading.Thread(target=ciclo_statico, daemon=True).start()
    threading.Thread(target=ciclo_rt, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', '10000'))), Stato).serve_forever()
