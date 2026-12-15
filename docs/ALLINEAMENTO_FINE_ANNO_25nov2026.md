# Allineamento al servizio del 31 dicembre 2026 — release 25

Decisione già autorizzata; completata il 25 novembre. BARMOZ congelata e non modificata.

## Verificato sul server
- Runtime live ac66d2a14598524c577298ce825623eb79a02e3f già allineato: LAST=2026-12-31, raccolta fino al 1 gennaio 08:00 Roma e supervisione fino alle 12:00. Le finestre reali seguono statico e buffer.
- Flotta, supervisore quotidiano, lettori fermate e indirizzi già estesi; non sostituiti con copie precedenti.
- Lettori utilizzo/tracce e deviazioni già fino al 1 gennaio alle 12:00 Roma.
- Raccoglitore PID 69 preservato. last_cycle 25 novembre 12:01:50 e 12:03:18 Roma: avanzamento osservato, entrambi i timestamp feed presenti.
- Nessun restart/redeploy Render, nessuna scrittura nelle fonti originali.

## Correzioni pubblicate
- UI/API fermate, indirizzi, linea, incroci, flotta e monitor: massimo servizio 2026-12-31; monitor ammette 54 giornate dall’8 novembre, oltre al percorso originario del 7.
- Copie distribuite dei lettori e supervisori allineate. Guardian precedente ritirato, esecuzione disabilitata.
- Incroci: installati ctm_line_crossings.py, ctm_line_crossings_daily.py; un giorno concluso per ciclo di cinque minuti, salta i completati; lock pesante condiviso, 128 MiB di spazio virtuale, nice 15, riserva 450 MiB e 1 GiB disco libero.
- Nuovo ctm_auxiliary_supervisor.py: rilancia solo gli ausiliari assenti, processi e lock evitano duplicati. Hook persistente nel supervisore quotidiano; backup della copia precedente. Nessuna gestione del raccoglitore da questo supervisore.
- Recupero 22 novembre completato 12:02:11 Roma: 1.626 coppie mezzo/corsa, 60.651 righe incluse quelle senza riscontro; giorni completati 15→16. Seguono i giorni mancanti.

## Prove
- test-extension-period.mjs: 54 giorni, transizione d’anno, chiusura ultima giornata.
- test-year-end.mjs: consultazione/scrittura 31 dicembre, GTFS oltre mezzanotte nel 1 gennaio, date invalide/esterne respinte, limiti UI/API.
- test_fleet_daily.py e test_year_end.py: 12 casi superati, ieri/buffer/fine periodo.
- Superati stop-history, address-history, fleet-daily, fleet-mission, operations e line-crossings; compilazione e artefatto ESM validi.
- La suite generale dipendente da istantanee esterne non è dichiarata eseguita.

## Limiti e presidio residuo
- Allineamento temporale completato; non equivale a copertura totale o dati futuri disponibili.
- Riavvio reale non provocato: hook installato e processi correnti verificati, prova di restart resta da pianificare.
- Disco effettivamente applicato e completezza storica non certificati da questo intervento.
- Nessuna cancellazione automatica alla scadenza, né cessazione dei costi Render.

## Capacità della pubblicazione cumulativa
Misurati 2.723.009 byte sul risultato reale; limite POST flotta elevato da 6 a 12 MB per sostenere fine dicembre. Test-fleet-capacity.mjs superato: 450 mezzi × 55 giorni × 3 permanenze/giorno, 6.998.689 byte accettati; oltre 12 MB respinti.
