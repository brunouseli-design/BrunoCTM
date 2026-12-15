# Robustezza CTM — verifica 17 novembre 2026

Codice Site verificato iniziale: versione47, e81dd78. Hash reali Render identici per daily_reader, history_reader, headway_reader e fleet_daily_runner. Supervisor reale equivalente, ma usa interprete assoluto venv: non sostituirlo senza verificare l'interprete.

## Interventi attivi
- Guardian separato `/var/data/ctm_operations_guardian.py`, lock `/var/data/ctm-operations/guardian.lock`, log guardian.log e stato state.json nella stessa directory. Ciclo15s, pubblicazione heartbeat60s, scadenza22nov07UTC (08Roma). Nessuna estensione della raccolta8–21 o del server6dic.
- Recupero collector SOLO con lock runner libero, hash frozen atteso e400MB disco residuo; backoff120s. Nessun segnale a collector vivo. Un collector vivo ma bloccato viene segnalato dopo150s, non terminato automaticamente.
- Recupero lettori solo se assenti e lock libero; headways128MiB virtuali, fleet parent128MiB; daily supervisor esistente220MiB. Gli errori vengono ritentati senza stampare configurazioni o credenziali.
- Storico: i giorni adiacenti conservano solo limiti temporali, non fermate duplicate. Lettura archivio limitata a5s per passata; categorie e copertura restano progressive. Lacune iniziali/finali rendicontate separatamente; riconciliazione incompleta dichiarata.
- Frequenze: conserva solo le corse compatibili con la finestra osservabile, ricarica il catalogo temporale ogni15min. Eventi GPS, finestre e lacune restano indipendenti dalle previsioni.
- Flotta: prima dell'analisi facoltativa controlla RAM anonima+kernel e riserva140MiB; figlio96MiB già esistente. Se manca spazio rinvia, non arresta la raccolta.
- Dashboard: timeout20s snapshot,15s frequenze,10s controllo archivio. Il flag busy torna libero dopo timeout. Errore statico mancante esplicito503 con retry30, non programma errato di ieri. `/api/operations` separa salute archivio dai feed live, segnala heartbeat oltre90s e cicli oltre150s.

## Test
Sintetici locali: protobuf/date/calendario/eccezioni/mezzanotte/identificativi ripetuti/start_date assente/circolari/arrivi confermati e GPS separati, storico stantio, headways/fleet/visite/guida/prospetto, validazione heartbeat e protezione campi, lock posseduto/rilasciato, deadline/capacità/hash. Test recupero non arresta collector: sul reale sono stati ricaricati solo processi ausiliari e verificato recupero con PID collector invariato264185.

Prima delle correzioni: lettore storico157.7MB RSS, headways86.6MB RSS. Primo riscontro ottimizzato: storico67.9MB RSS, headways34.4MB RSS. La misura a regime successiva va registrata separatamente; la RAM cgroup include cache file e kernel.

## Limiti essenziali
- Un riavvio completo dell'istanza Render termina tutti i processi aggiuntivi, incluso guardian. Non è stato provocato: causerebbe un'interruzione della raccolta. Il comando di avvio Render non è stato modificato e non è stato fatto deploy Render.
- Una sorveglianza esterna oraria fino22nov08Roma verifica heartbeat; il ripristino da riavvio completo dipende dall'accesso effettivo alla Shell. Non equivale a failover automatico garantito.
- Il collector originale attende lo statico prima del primo RT giornaliero; un download statico fallito può rinviare4h il nuovo tentativo. Non modificato a caldo. Il guardian rende visibile lo stallo; non inventa statici e non duplica i file.
- Processi Shell ereditano oom_score_adj999; il server non consente ridurlo. La prevenzione si basa sulla riduzione RAM e sul recupero, non su una protezione kernel che non è disponibile.
- `/health` Render misura il server HTTP, non l'archiviazione. Usare sempre heartbeat e timestamp dei file realmente salvati.
- Nessuna analisi massiva aggiuntiva sul server di raccolta. Non eliminare archivi o cambiare risorse senza autorizzazione.

## Passaggi storici per fermata — 20 novembre
- Endpoint `/api/stop-history` con catalogo dallo statico congelato della data, default oggi Europe/Rome, limite inferiore 7 novembre e superiore 6 dicembre. Oggi programma fino a ora; passato include notturne della stessa giornata.
- Richieste in coda R2 separate `stop-history/jobs`, risultati `stop-history/results`. Massimo20 richieste in coda, una lettura per volta. Lettore indipendente `stop_history_reader.py`, archivio SQLite e Protobuf esclusivamente in lettura, priorità niceness10, memoria virtuale128MiB e pausa20ms per file. Configurazione di servizio già esistente, nessun segreto nella pagina.
- Script operativo `/var/data/ctm_stop_history_reader.py`, lock dedicato e log dedicato. Nessun riavvio o modifica al collector, ai lettori esistenti o al comando di avvio. Il lettore aggiunto non è ancora gestito dal bootstrap Render: dopo un riavvio completo va riavviato; heartbeat assente viene indicato nella finestra. Nessuna falsa conferma di ricerca conclusa se il lettore manca. Scadenza processo 7 dicembre ore12 Roma coerente con disponibilità corrente; nessuna estensione risorse.
- Prima prova reale: Alghero/Dante AL0185, linea10, 20 novembre,10 visite programmate confrontabili e9 riscontri nella lettura fino08:42:10 Roma. Riscontri da campioni o segmenti GPS, non aperture porte o sosta certificata. Cache riletta con richiesta esplicita; analisi corrente oltre120s richiede rinnovo.

## Linee in deviazione — 20 novembre
- View e sommario dedicati; API GET /api/deviations, senza nuove scritture o processi sul collector. Avviso CTM della Direzione, dieci linee con chiusure progressive dalle09.
- Confronto con schedule/2026-11-20.json e geometrie GTFS congelate; esclusione di tutti gli stop_id ordinari della linea, incluse altre direzioni, e fermate entro80m da qualunque geometria ordinaria. Mancanza geometrie sospende il riconoscimento. Corridoi dell’avviso nel centro, prossimità al segmento GPS entro20m, orientamento compatibile con una visita GTFS, intervallo<=90s, velocità<=100km/h, coppie vicine ambigue escluse.
- Dati iniziali reali1/M09:00–11:31:39, archivio estratto in lettura e deduplicato, fonte congelata verificata con SHA256. Il payload non comprende credenziali. Le altre linee usano i campioni esistenti delle letture dashboard nelle ultime2h e le posizioni fresche; nessun recupero completo dell’archivio mattutino o raccolta persistente aggiunta. I periodi e le lacune sono esposti.
- Ora interpolata tra GPS, non sosta/apertura porte o fermata autorizzata. Caso ambiguo o assente non prova assenza di deviazione. Mappe GTFS e segmenti GPS conservano separazione corsa/matricola/giornata.
- QA: test dedicati per stop ordinari/altro verso, geometrie ordinarie, mancanza geometrie, gap, direzione, matricole e corse diverse, date, coppie ambigue, corridoi e tracce archiviate; regressioni passaggi/storico/backend; browser con fixture esplicitamente QA (mai risposta di produzione). Guida voce64,41pagine.

## Impaginazione smartphone — 20 novembre, versione61
- Regole mobile isolate in mobile.css: verifiche browser a320,360,390,430px; nessuna larghezza di pagina eccedente il viewport. Corpo16px, campi16px, pulsanti almeno44px, testi secondari principali14px, griglie riducibili e intestazione orologio/data/aggiornamento senza sovrapposizioni.
- Tabelle integre, scorrimento orizzontale nel proprio contenitore, avviso visibile quando la tabella eccede la larghezza e accesso tastiera. Non si nascondono colonne o dati. Indicatori della mappa deviazioni ingranditi sul telefono.
- Dialoghi con margini interni e altezza dinamica, comandi di chiusura visibili, controlli in colonna quando necessario. Analisi flotta con intestazione indipendente dal contenuto scorrevole e grafica interna adattata.
- QA browser: catalogo linea, dettaglio linea, finestra passaggi, analisi BEV, mappa e tabella deviazioni, assenza sbordamenti. Dati locali di prova distinti dai dati di produzione. Nessuna variazione alle metriche o alla raccolta.

## Ricerca per indirizzo — 20 novembre, versione64
- Pulsante sotto Cerca passaggi per fermata: giorno civile Europe/Rome, ora, indirizzo, Cerca. Finestra ±15min, oggi fino alla richiesta; input non futuro,7nov–6dic. Scelta esplicita del punto geocodificato su civici/incroci OSM già in R2; nessun civico inventato, omonimi non collassati, riferimenti vicini e coordinate sempre mostrati. Via senza civico: riferimenti di fermate lungo la via, dichiarati come tali. Non è una nuova acquisizione cartografica online.
- GET /api/address-history risolve l’indirizzo e accoda una lettura bounded; /api/address-work scambia richieste e risultati con il lettore separato. Coda massima10, cache per punto/giorno/ora, timestamp e qualità espliciti, nessun risultato spacciato per concluso quando il lettore manca.
- Lettore address_history_reader.py separato, niceness10, limite64MiB virtuali, pausa20ms/file, massimo400 file selezionati già per nome UTC nella finestra; nessun replay dell’intera giornata. SQLite e ZIP/Protobuf aperti in lettura, corse abbinate allo statico e data esplicita o non ambigua, label originale; separazione matricola/corsa/giornata, deduplicazione, segmenti<=75s e<=100km/h. Prossimità entro40m, campioni e interpolazioni distinti, nessuna sosta o porta attestata. Nessuna variazione ai contatori di corse concluse.
- Processo indipendente con lock e log dedicati; nessuna modifica ai collector o ai lettori esistenti. Stessa scadenza risorse7dic12Roma; prima di una query il lettore rinvia se la riserva di memoria è insufficiente. Il nuovo processo non è aggiunto al bootstrap: dopo un riavvio completo assenza segnalata nell’interfaccia.
- Test API: civici, incroci, omonimi, date/ora, rifiuto futuro, coda, lettore assente, cache e risultati invalidi. Test lettore: date ambigue, conservazione label, campioni, lettura nella sola finestra, archivio assente. Verifica reale completata:19nov08:30, incrocio Dante–Alghero20 riscontri; Dante24:19 riscontri su72 acquisizioni tutte fresche, senza lacune oltre90s. Lettore PID20348, RSS46MiB e VmSize54MiB dopo la query, log privo di errori.

## Correzione riconoscimento incroci — versione65
- Riprodotto il caso della schermata: Via Sonnino incrocio via Lanusei Cagliari non aveva una voce condivisa nel catalogo incroci, benché le geometrie delle due strade arrivassero entro8m.
- La risoluzione considera anche gli estremi di una strada entro15m dall’altra, come riferimento di imbocco con posizione approssimata dichiarata. Nessun incrocio inventato dall’intersezione di segmenti in mezzo alle strade (possibili sovrappassi); alternative entro30m deduplicate, vicoli esclusi quando si chiede esplicitamente via.
- Test dedicati: frase originale, imbocco non connesso, strade lontane, incrocio geometrico senza estremi vicini, regressione incroci condivisi e civici. Nessuna modifica al lettore o ai dati GPS.
