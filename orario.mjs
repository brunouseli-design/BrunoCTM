// Costruisce schedule/<giorno>.json nel formato della Release 44 dallo statico GTFS CTM corrente.
// Sola lettura del file pubblico estrazione_gtfs.zip. Nessun altro accesso.
import {unzipSync, strFromU8, Unzip, UnzipInflate} from 'fflate';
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
  const needed = new Set(['calendar.txt','calendar_dates.txt','routes.txt','stops.txt','trips.txt']);
  const f = unzipSync(statico.zip, {filter: x => needed.has(x.name)}), leggi = n => f[n] ? csv(strFromU8(f[n])) : [];
  const cal = leggi('calendar.txt'), cd = leggi('calendar_dates.txt');
  const rotte = Object.fromEntries(leggi('routes.txt').map(r => [r.route_id, (r.route_short_name || r.route_id).trim()]));
  const fermate = Object.fromEntries(leggi('stops.txt').filter(s => s.stop_lat && s.stop_lon).map(s => [s.stop_id, {name: (s.stop_name || '').trim(), lat: +s.stop_lat, lon: +s.stop_lon, code: (s.stop_code || '').trim()}]));
  const attivi = giorno => { const gs = giorno.replaceAll('-', ''), wd = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'][new Date(giorno + 'T12:00:00Z').getUTCDay()];
    const a = new Set(cal.filter(c => c.start_date <= gs && gs <= c.end_date && c[wd] === '1').map(c => c.service_id));
    for (const c of cd) if (c.date === gs) (c.exception_type === '1' ? a.add(c.service_id) : a.delete(c.service_id)); return a; };
  const perGiorno = giorni.map(g => ({g, att: attivi(g)}));
  const corse = Object.create(null); for (const t of leggi('trips.txt')) for (const {g, att} of perGiorno) if (att.has(t.service_id)) (corse[t.trip_id] ??= {t, giorni: []}).giorni.push(g);
  // Decodifica stop_times a blocchi: non conserva CSV decompresso o stringa completa.
  const st = Object.create(null); let pending = '', head, keys, found = false, complete = false;
  const consume = line => {
    line = line.replace(/\r$/, '');
    if (!head) {
      head = line.replace(/^\uFEFF/, '').trim().split(',');
      keys = ['trip_id','arrival_time','departure_time','stop_id','stop_sequence'].map(k => head.indexOf(k));
      if (keys.includes(-1)) throw new Error('stop_times CSV senza colonne richieste');
      return;
    }
    if (!line) return;
    // I campi di tempo sono semplici; preserva i campi CSV quotati quando presenti.
    const lead = line.split(',');
    const c = line.includes('"') ? csv(head.join(',') + '\n' + line)[0] : null;
    const cols = c ? keys.map(k => c[head[k]]) : keys.map(k => lead[k]);
    const [id, arr, dep, stop, seq] = cols;
    if (!Object.hasOwn(corse, id)) return;
    (st[id] ??= []).push([+seq, stop, sec(arr), sec(dep)]);
  };
  const unzip = new Unzip(entry => {
    if (entry.name !== 'stop_times.txt') return;
    if (found) throw new Error('stop_times duplicato');
    found = true; const dec = new TextDecoder('utf-8', {fatal: true});
    entry.ondata = (err, data, final) => {
      if (err) throw err;
      pending += dec.decode(data, {stream: !final});
      let start = 0, end;
      while ((end = pending.indexOf('\n', start)) !== -1) { consume(pending.slice(start, end)); start = end + 1; }
      pending = pending.slice(start);
      if (pending.length > 1024 * 1024) throw new Error('Riga stop_times troppo lunga');
      if (final) { if (pending) consume(pending); complete = true; }
    };
    entry.start();
  });
  unzip.register(UnzipInflate);
  const chunk = 16384;
  for (let i=0; i<statico.zip.length; i+=chunk) unzip.push(statico.zip.subarray(i,i+chunk),i+chunk>=statico.zip.length);
  if (!found || !complete || !head) throw new Error('stop_times mancante o incompleto');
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
