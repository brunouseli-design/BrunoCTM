# Archivio AVM su Google Drive (ramo separato)

Servizio indipendente da `ctm-monitor` (ramo `main`) e dalla dashboard (`dashboard-diretta`).
Ogni 30 secondi archivia in Google Drive i feed GTFS-RT pubblici di CTM cosi' come li produce l'AVM;
il GTFS statico all'avvio e quando cambia. Non legge ne' scrive l'archivio della raccolta.

Variabili d'ambiente (impostate dal titolare, mai nel codice):
- `RCLONE_CONFIG_GDRIVE_TYPE=drive`
- `RCLONE_CONFIG_GDRIVE_SCOPE=drive`
- `RCLONE_CONFIG_GDRIVE_ROOT_FOLDER_ID=<id della cartella Osservazione servizio AVM>`
- `RCLONE_CONFIG_GDRIVE_TOKEN=<token prodotto da "rclone authorize drive">`

Build: `./build.sh` · Avvio: `PATH=$PWD/bin:$PATH python archivio_avm.py`
