# Osservatorio CTM · Release 44 con dati corretti

Interfaccia originale della Release 44 (commit c229e6cb), eseguita in Node con `server.mjs` al posto della piattaforma Sites.

Cosa cambia rispetto all'originale:
- **Statico**: lo statico GTFS CTM corrente, letto ogni giorno da `estrazione_gtfs.zip` e trasformato da `orario.mjs` (ieri, oggi, domani). Prima: statico del 6 novembre proiettato sulle giornate successive.
- **Feed in tempo reale**: i feed nuovi `_v2` (codice corsa a 17 cifre). `resolveTrip` riconduce il codice nuovo allo statico con le ultime 7 cifre, uniche nella giornata. Con `FEED_VECCHI=1` si torna ai feed di prima.
- **Intervalli fra i passaggi**: dal servizio ctm-dashboard-diretta (`/api/v2/headways-r44`), passaggi ricavati con il metodo dei percorsi misurati.
- **Nuova vista «Percorsi misurati e servizio ora · metodo CTM»**: la dashboard dei percorsi ricostruiti con il GPS, con il pulsante Servizio ora; da Linea per linea un pulsante apre il percorso misurato della linea.
- **Storage**: un BUCKET su disco al posto di quello della piattaforma. Sul piano gratuito di Render il disco si azzera a ogni riavvio.

Non collegati (servono gli archivi storici): progressivi osservati e arrivi confermati, attesa e regolarità alla fermata, passaggi storici, utilizzo per matricola e per linea, picchi storici, deviazioni.

Avvio: `npm install && node scripts/compile.mjs && bash scripts/build.sh && node server.mjs`
