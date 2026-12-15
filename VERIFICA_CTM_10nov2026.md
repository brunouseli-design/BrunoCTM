# CTM · Verifica dashboard e lettori — 10 novembre 2026

## Fonti verificate

La sorgente Sites pubblicata iniziale era il commit `00b3f0dd7b58e62d43e30277b86a2cf0a9f31678`.
Su Render il processo di lettura effettivo importava `ctm_history_reconciled.py`, non `history_reader.py` della copia esportata. Hash del lettore reale precedente: `d6c452b2252ed61172523bcb663098ea9d8415e9389fb6fce2fd0defdda617ec`.
Il collector principale e l'estensione rimangono separati dal lettore della dashboard. Nessuna modifica ai Protobuf, agli statici congelati, ai report originali o alla configurazione privata.

## Modifiche

- Date ISO civili valide, senza limite al 21 novembre; controlli su mezzanotte Europe/Rome, strutture, dimensioni, coordinate, sequenze e tempi GTFS. La finestra di raccolta autorizzata non viene estesa.
- Identità corsa composta da giornata di esercizio e trip_id. Giornata selezionata e servizio precedente ancora attivo sono separati; i mezzi vengono deduplicati. In assenza di start_date l'abbinamento è accettato soltanto con un candidato temporale unico tra i programmi disponibili.
- Timestamp separati per heartbeat del lettore, header RT, richiesta valida e ultima osservazione GPS utilizzabile. Feed fresco ma vuoto non rende fresco lo storico GPS.
- Metodo v2: arrivo finale confermato dalle evidenze AVM solo con STOPPED_AT esplicito, sequenza finale esatta, stop_id coerente se esposto, GPS entro 120 m, progresso precedente sulle ultime fermate e tempo compatibile. Non equivale a certificazione aziendale.
- GPS vicino al terminale dopo allontanamento è un avvicinamento separato; rimosso il simbolo ≥ dai progressivi.
- Osservazioni, avvicinamenti, arrivi confermati e segnali espliciti CANCELED consultabili separatamente. Nessuna assenza AVM interpretata come soppressione.
- Modalità Oggi/live con cambio automatico della giornata civile e selezione storica esplicita; selettore giornata, fascia oraria GTFS (oltre 24), direzione, destinazione, ricerca fermate e CSV. I filtri di dettaglio non alterano i totali principali dell'intera giornata selezionata.
- Mappa geografica complessiva dei percorsi statici e dei GPS freschi; dettaglio del mezzo con ubicazione e prossima fermata preservato.
- Provenienza dello statico: hash, acquisizione, feed_info e verifica calendar/calendar_dates; informazioni di flotta mantenute nella sorgente privata.

## Verifiche

Test automatici sintetici in `regression.mjs` e `test_reader.py`: mezzanotte, identificativi ripetuti tra giorni, data assente univoca/ambigua, feed vuoto con lettore attivo, circuito, passaggio intermedio al terminale, sequenza fuori programma, stop_id finale incompatibile, conferma finale coerente, date dopo il 21 novembre e payload incoerenti.

Test precedenti su decodifica Protobuf, ritardi negativi, classificazione matricola, GPS obsoleto, fermate e riferimenti stradali eseguiti nel workspace con le fixture già presenti.

Browser: caricamento della versione pubblicata verificato con dati correnti; filtri e download CSV provati sulla preview con dati sintetici. Impaginazione responsive verificata in iframe di 390 px (375 px utili), senza scorrimento orizzontale del documento. Non è un test su dispositivo mobile fisico.

Replay reale dell'archivio del 10 novembre effettuato su Render: programma di 3.382 corse; payload dello statico e dello storico accettati dall'API privata. I conteggi del replay sono una fotografia durante il servizio, non il consuntivo della giornata.

Collector verificato con PID invariati 40 e 19062; hash di app.py invariato `6dafbe0b43b601d548b032a3c56187f8f965a3a101b9ae52d6c887cfbed10ce0`; nuovi campioni archiviati dopo l'aggiornamento.

## Limiti da mantenere espliciti

Nel campione reale verificato di 35 mezzi, nessuno esponeva current_stop_sequence, current_status o stop_id. L'assenza di arrivi confermati con il criterio v2 indica evidenze insufficienti, non zero corse effettuate. Gli avvicinamenti GPS rimangono consultabili.

L'abbinamento senza start_date dipende dai programmi congelati effettivamente disponibili; i casi ambigui vengono scartati e rendicontati. Le richieste riuscite con feed vuoto sono mancata copertura GPS, distinta dalle lacune di acquisizione.

Il replay iniziale dei giorni archiviati può rendere temporaneamente non recente il heartbeat; l'interfaccia lo segnala. Gli archivi/report già prodotti con il metodo precedente non vengono riscritti: i numeri non sono confrontabili senza distinguere il metodo.
