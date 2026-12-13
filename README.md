# Dashboard CTM in diretta (ramo separato)

Servizio indipendente dalla raccolta `ctm-monitor` (ramo `main`, che questo ramo non tocca).
Legge solo i feed pubblici CTM: statico GTFS e VehiclePositions ogni 30 secondi. Non accede all'archivio della raccolta.

- `server.py`: legge i feed e serve la pagina e `/api/programma`, `/api/osservato`, `/health`.
- `pagina/`: dashboard e storico copiato dall'archivio (sola lettura) fino al 13 dicembre 2026.

Avvio: `pip install -r requirements.txt` e `python server.py`.
