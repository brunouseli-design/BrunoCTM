# Revisione guida del 25 novembre 2026

Documento corrente: CTM_Guida_indicatori_e_flussi.docx. Base: versione 21 del 22 novembre, identica alla copia pubblicata (SHA256 2be9aa2771945c62416d50344b9c711a5a16a6059b1a7c2db9d1c5e9973cb544). Aggiornamento coerente con release funzionale 24. Conservati quattro diagrammi (aggiornato il cumulativo), sette tabelle e struttura editoriale; 82 voci e sezioni tecniche fino a 11.29.

Riviste tutte le sezioni: sostituita descrizione deviazioni del solo 20 novembre, aggiunte sette voci per matricola, periodo, cartografia, percorrenze, permanenze, salvataggi e release. Corrette intestazioni, aritmetica dell’esempio sull’età del feed, frequenze e vecchi riferimenti alle risorse. Distinti dati storici, fatti verificati, autorizzazioni e punti aperti.

17 gruppi di test Node superati: test-vehicle-plan, test-route-window, test-trip-day, test-trip-disclosures, test-headways-api, test-passages, test-stop-history, test-address-history, test-deviations, test-deviation-dates, test-vehicle-usage, test-vehicle-usage-period, test-vehicle-track, test-vehicle-travel-times, test-vehicle-dwell, test-archive-save, test-fleet-mission (tutti .mjs). La suite generale test.mjs con fixture esterne non è stata eseguita. Build, validazione ESM e verifica byte per byte della guida scaricata eseguite separatamente. Rendering e controllo delle 55 pagine prima della consegna.

Limiti aperti documentati: validazioni flotta e linea ancora al 6 dicembre benché raccolta e obiettivo estesi al 31 dicembre; disco da 11 GB autorizzato ma taglio non riletto nel controllo odierno; nuovi lettori e monitor da verificare dopo restart; dettaglio fermate distinto da copertura cumulativa. Nessuna rilettura completa dell’archivio o certificazione della produzione. Nessuna modifica alla raccolta Render o a BARMOZ per questa revisione.

## Integrazione release 25
Superato il punto aperto sul 6 dicembre: allineamento pubblicato al 31 dicembre per tutti i rami attivi e copie distribuite. Verifica diretta: runtime e lettori principali erano già estesi. Installata supervisione ausiliaria persistente, recupero incroci 22 novembre completato. Guida 55 pagine, 82 voci, quattro diagrammi; capitolo 11.30 con metodo e limiti. Dettaglio in ALLINEAMENTO_FINE_ANNO_25nov2026.md.
