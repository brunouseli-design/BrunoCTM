# Risposta ai rilievi release 32

27 novembre 2026. Modifiche autorizzate dalla Direzione dopo spiegazione dei punti 1–4. Backup preventivo: sorgente commit c18fbe3810ef10b339c7fe944fcb527788ee453f, guida versione 28; copia del lettore installato reader.before-release33.py verificata identica prima della sostituzione.

| Rilievo | Intervento | Verifica | Limite |
|---|---|---|---|
| R32 01 / H42 | analyze: lacune >90s attribuite a tutte le fasce intersecate; parzialità giornaliera coerente | test_boundary_gap_marks_both_hours; base continua; lacuna interna | Storico esistente non ricalcolato |
| R32 02 / H43 | Contesto z azzerato per file, errori non attribuibili separati | test_unreadable_metadata_is_not_assigned_to_previous_hour | Nessun orario inventato dal metadato illeggibile |
| R32 04 / H44–46 | Validazione picchi/uniche, massimo orario/giornaliero, fasce uniche e partizione | 11 scenari test-fleet-peaks-invariants.mjs; test API precedente | Non certifica il dato fisico né rilegge i Protobuf |
| R32 03 | Rettifica frase corrente sezione 10 della guida | Controllo testo e render | Pareri storici conservati integralmente |
| H47 | Visibilità ultima lettura riuscita, elaborazione e ultima giornata | test-fleet-peaks-status.mjs; processo nuovo osservato attivo | Rilancio automatico non introdotto né provato |
| H48 | Limite esplicitato in guida | Revisione documentale | Timestamp diversi ammessi nella fotografia |

Sei casi Python passati (due precedenti, quattro nuovi). Le prove usano archivi sintetici temporanei, senza main(), rete o archivi reali; le impronte dei file di prova restano identiche. Prove JavaScript con bucket simulato e client con DOM/fetch simulati. Dipendenze: Python 3.12, gtfs-realtime-bindings e protobuf; Node con moduli standard. Eseguire `python -m unittest test_fleet_peaks test_fleet_peaks_diagnostics -v`, `node test-fleet-peaks.mjs`, `node test-fleet-peaks-invariants.mjs`, `node test-fleet-peaks-status.mjs`. Non avviare main() del lettore nell'ambiente di prova.

Installazione circoscritta al lettore: processo 105078 sostituito con 106428, SHA256 f3e37cf133a92d49b284f2c5e0aee773581736e5a0272fd487213136dc350f24. Esattamente 20 JSON derivati preesistenti confrontati e invariati. Nessun ricalcolo né riscrittura dei derivati, nessuna modifica del collector o di BARMOZ. Collector PID 69 e avvio conservati; lettura puntuale del 27 novembre alle 18:40:39 Europe/Rome: last_cycle 18:40:36. Non certifica ogni acquisizione dell'intero periodo.

Rollback: ripubblicare il sorgente precedente per API/client e guida; sul server ripristinare solo reader.before-release33.py al posto del lettore picchi, verificare l'impronta precedente e sostituire esclusivamente il processo ausiliario. La procedura su produzione non è stata provocata; il backup è stato letto e confrontato prima della modifica. Nessun intervento su schedule.sqlite, snapshot, lock del collector o configurazioni dei processi preesistenti. Non creare due istanze del lettore (lock dedicato).

I due nuovi pareri sono allegati integralmente come capitoli 14 e 15 della guida, nell'ordine indipendente e HAZOP; riguardano la release 32. I capitoli 12 e 13 rimangono storici. Queste verifiche dello sviluppatore non sono una chiusura indipendente dei rilievi della release 33.
