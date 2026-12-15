# Deviazioni GPS · versione 1 · 24 novembre 2026

La sezione non dipende più dall’avviso del 20 novembre. Propone oggi (Europe/Rome); se l’utente sceglie una data, la conserva. La vista si aggiorna ogni 30 secondi. Le analisi sono richieste per la giornata intera di servizio, comprese le notturne conservate nella sua cartella.

## Metodo attuale

`deviation_reader.py` legge static.zip e schedule.sqlite (SQLite mode=ro) del giorno e le sole VehiclePositions archiviate con metadati validi. Richiede start_date esplicita, trip_id presente nel calendario attivo, posizione e timestamp validi/freschi. Considera la finestra programmata della corsa, con margine finale 300 s. Non usa previsioni per inventare traiettorie.

Confronto spaziale con TUTTE le geometrie delle varianti attive della stessa linea/direzione, non solo con la shape della corsa. Se manca una di queste geometrie, o contiene segmenti oltre 2 km, sospende il riconoscimento per quel gruppo. Segnala almeno 3 campioni oltre 120 m dal corridoio, per almeno 60 s e spostamento di almeno 100 m. Interrompe sequenze con lacune oltre 90 s o velocità oltre 100 km/h. Deduplica per corsa/matricola/timestamp.

`observed_departure_return`: campione sul percorso (entro 60 m), sequenza fuori percorso, successivo campione sul percorso, senza lacune incompatibili. `persistent_offroute`: manca almeno uno dei due estremi, quindi indizio da verificare. Il titolo della sezione non equivale alla certificazione aziendale di una deviazione autorizzata. Associazioni corsa–mezzo errate e statici inesatti possono generare falsi positivi. Le soglie sono prudenziali sperimentali, non calibrate statisticamente. La posizione di fermate vicine descrive soltanto l’area, non prova la strada percorsa né fermate aggiuntive.

## Accesso, separazione e conservazione

API di consultazione `/api/deviations?day=YYYY-MM-DD`. Coda e risultati nel bucket Sites sotto `deviations/v1/`; endpoint del lettore `/api/deviation-work`, stessa protezione del sito originale, nessuna nuova credenziale. Lo statico del risultato è confrontato con l’impronta dello statico congelato quando disponibile.

Lettore indipendente, lock proprio e stato riprendibile in `/var/data/ctm-deviations-v1`. Archivi, collector, lettori preesistenti e BARMOZ non vengono modificati né segnalati. Il lettore elabora al massimo 250 acquisizioni per blocco, pausa almeno 40 ms tra file, nice 15, limite memoria virtuale 192 MiB; si sospende con margine RAM sotto 400 MiB o spazio libero sotto 1 GiB. Massimo 500 episodi per giornata, con indicazione esplicita dell’eventuale troncamento. Tracce di visualizzazione ridotte a un massimo di 122 punti, senza collegare campioni distanti oltre 90 s.

Il lettore termina il 1 gennaio 2027 alle 12:00 Europe/Rome, senza estendere il servizio. È un processo separato avviato nell’istanza corrente: un riavvio/deploy Render può interromperlo; la dashboard segnala heartbeat mancante dopo 150 s. I cursori rimangono sul disco persistente e permettono il riavvio del solo lettore.

Le giornate precedenti sono analizzate su richiesta e conservate. “Completa” significa lettura arrivata al termine della finestra prevista della raccolta, non copertura GPS perfetta. Vuoti, feed obsoleti, data assente, geometrie mancanti e troncamenti sono esposti. Nessun risultato non equivale a nessuna deviazione.

## Verifiche

`PYTHONPATH=<dipendenze GTFS> python -m unittest test_deviation_reader.py`; `node test-deviation-dates.mjs`; `npm run build`; `npm run validate`. Prove interfaccia locali con fixture esplicitamente sintetica, escluse dalla pubblicazione; verifiche operative sull’archivio dopo attivazione.
