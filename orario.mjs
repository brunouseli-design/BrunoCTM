// Costruisce schedule/<giorno>.json nel formato della Release 44 dallo statico GTFS CTM corrente.
// Sola lettura del file pubblico estrazione_gtfs.zip. Nessun altro accesso.
import {unzipSync, strFromU8} from 'fflate';
import crypto from 'node:crypto';
export const STATICO = 'https://flashnetctm.miz.it/download/gtfs/estrazione_gtfs.zip';

function csv(testo) {
  const righe = []; let campo = '', riga = [], q = false;
  for (let i = 0; i < testo.length; i++) {
    const c = testo[i];
    if (q) { if (c === '"') { if (testo[i + 1] === '"') { campo += '"'; i++; } else q = false; } else campo += c; }
    else if (c === '"') q = true;
    else if (c === ',') { riga.push(campo); campo = ''; }
    else if (c === '\n') { riga.push(campo.replace(/\r$/, '')); righe.push(riga); riga = []; campo = ''; }
    else campo += c;
  }
  if (campo || riga.length) { riga.push(campo.replace(/\r$/, '')); righe.push(riga); }
  const testa = righe.shift().map(h => h.replace(/^﻿/, '').trim());
  return righe.filter(r => r.length > 1).map(r => Object.fromEntries(testa.map((h, k) => [h, r[k] ?? ''])));
}
const sec = h => { const m = /^(\d+):(\d\d):(\d\d)$/.exec((h || '').trim()); return m ? +m[1] * 3600 + +m[2] * 60 + +m[3] : null; };
export function baseForDay(day) { const zero = Date.parse(day + 'T00:00:00Z'); const hour = Number(new Intl.DateTimeFormat('en-GB', {timeZone: 'Europe/Rome', hour: '2-digit', hourCycle: 'h23'}).format(zero)); return zero / 1000 - hour * 3600; }

export async function scaricaStatico() {
  const r = await fetch(STATICO, {headers: {'User-Agent': 'CTM-osservatorio/1.0 (sola lettura)'}, signal: AbortSignal.timeout(120000)});
  if (!r.ok) throw Error('statico HTTP ' + r.status);
  const zip = new Uint8Array(await r.arrayBuffer());
  return {zip, sha256: crypto.createHash('sha256').update(zip).digest('hex'), modificato: r.headers.get('last-modified')};
}

export function costruisciGiorni(statico, giorni) {
  const f = unzipSync(statico.zip, {filter: x => x.name !== 'shapes.txt'}), leggi = n => f[n] ? csv(strFromU8(f[n])) : [];
  const cal = leggi('calendar.txt'), cd = leggi('calendar_dates.txt');
  const rotte = Object.fromEntries(leggi('routes.txt').map(r => [r.route_id, (r.route_short_name || r.route_id).trim()]));
  const fermate = Object.fromEntries(leggi('stops.txt').filter(s => s.stop_lat && s.stop_lon).map(s => [s.stop_id, {name: (s.stop_name || '').trim(), lat: +s.stop_lat, lon: +s.stop_lon, code: (s.stop_code || '').trim()}]));
  const attivi = giorno => { const gs = giorno.replaceAll('-', ''), wd = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'][new Date(giorno + 'T12:00:00Z').getUTCDay()];
    const a = new Set(cal.filter(c => c.start_date <= gs && gs <= c.end_date && c[wd] === '1').map(c => c.service_id));
    for (const c of cd) if (c.date === gs) (c.exception_type === '1' ? a.add(c.service_id) : a.delete(c.service_id)); return a; };
  const perGiorno = giorni.map(g => ({g, att: attivi(g)}));
  const corse = {}; for (const t of leggi('trips.txt')) for (const {g, att} of perGiorno) if (att.has(t.service_id)) (corse[t.trip_id] ??= {t, giorni: []}).giorni.push(g);
  // stop_times e' grande (oltre 40 MB): si legge riga per riga, senza oggetti intermedi
  const st = {}; {
    const testo = strFromU8(f['stop_times.txt']); delete f['stop_times.txt'];
    let i = testo.indexOf('\n'); const testa = testo.slice(0, i).replace(/^\uFEFF/, '').trim().split(',');
    const K = n => testa.indexOf(n), kt = K('trip_id'), ka = K('arrival_time'), kd = K('departure_time'), ks = K('stop_id'), kq = K('stop_sequence');
    while (i < testo.length) { const j = testo.indexOf('\n', i + 1), riga = testo.slice(i + 1, j < 0 ? testo.length : j).replace(/\r$/, ''); i = j < 0 ? testo.length : j;
      if (!riga) continue; const c = riga.split(','); if (!corse[c[kt]]) continue;
      (st[c[kt]] ??= []).push([+c[kq], c[ks], sec(c[ka]), sec(c[kd])]); }
  }
  const out = {};
  const validita = {start: cal.reduce((m, c) => !m || c.start_date < m ? c.start_date : m, ''), end: cal.reduce((m, c) => c.end_date > m ? c.end_date : m, '')};
  const mtime = statico.modificato ? Math.round(Date.parse(statico.modificato) / 1000) : Math.round(Date.now() / 1000);
  for (const {g, att} of perGiorno) out[g] = {date: g, baseEpoch: baseForDay(g), sourceLabel: `GTFS CTM corrente (estrazione ${statico.modificato || ''}), calendario del ${g.split('-').reverse().join('/')}`,
    provenance: {sha256: statico.sha256, source: STATICO, acquiredAt: new Date().toISOString(), frozenFileMtime: mtime, calendarChecked: true, exceptionsApplied: cd.filter(c => c.date === g.replaceAll('-', '')).length, inconsistentTrips: [], feedInfo: [], calendarValidity: validita, activeServiceIds: [...att], builtAt: Math.round(Date.now() / 1000), builder: 'orario.mjs · osservatorio CTM dati corretti'}, trips: {}, stops: {}};
  for (const [id, {t, giorni}] of Object.entries(corse)) {
    const s = (st[id] || []).sort((a, b) => a[0] - b[0]); if (!s.length) continue;
    const ore = s.flatMap(x => [x[2], x[3]]).filter(x => x != null); if (!ore.length) continue;
    const a = Math.min(...ore), b = Math.max(...ore);
    const dest = fermate[s.at(-1)[1]]?.name || '';
    for (const g of giorni) { const o = out[g]; o.trips[id] = {r: rotte[t.route_id] || t.route_id, s, a, b, direction: t.direction_id || '0', destination: dest, shapeId: t.shape_id || undefined};
      for (const x of s) if (fermate[x[1]]) o.stops[x[1]] = fermate[x[1]]; }
  }
  return out;
}
