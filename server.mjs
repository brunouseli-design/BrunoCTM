// Osservatorio CTM · Release 44 con dati corretti.
// Esegue il Worker originale della Release 44 in Node, con un BUCKET su disco al posto dello storage della piattaforma.
// Dati: statico GTFS CTM corrente (orario.mjs), feed GTFS-RT _v2 pubblici, intervalli fra i passaggi dal servizio
// ctm-dashboard-diretta (metodo dei percorsi misurati). Sola lettura dei feed pubblici; non scrive su sistemi CTM.
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path'; import {scheduleCoordinator} from './schedule-supervisor.mjs';
import worker from './dist/server/index.js';
const DIR = process.env.DATI || '/tmp/osservatorio'; const PORT = +(process.env.PORT || 10000);
const DIRETTA = process.env.DIRETTA || 'https://percorsi-live-q7m3.onrender.com';
// Chiamate al servizio gemello: entrano con il token condiviso, non con la password
const FETCH = globalThis.fetch;
const daGemello = (url, opt = {}) => FETCH(url, {...opt, headers: {...(opt.headers || {}), 'x-lettore-token': process.env.LETTORE_TOKEN || ''}});
// Accesso con utente e password (ACCESSO_UTENTE, ACCESSO_PASSWORD). Senza password impostata il sito resta chiuso.
import crypto from 'node:crypto';
const uguale = (a, b) => { const x = Buffer.from(String(a)), y = Buffer.from(String(b)); return x.length === y.length && crypto.timingSafeEqual(x, y); };
function autorizzato(req) {
  const tok = process.env.LETTORE_TOKEN; if (tok && req.headers['x-lettore-token'] && uguale(req.headers['x-lettore-token'], tok)) return true;
  const u = process.env.ACCESSO_UTENTE, p = process.env.ACCESSO_PASSWORD; if (!u || !p) return false;
  const h = req.headers.authorization || ''; if (!h.startsWith('Basic ')) return false;
  const [a, ...b] = Buffer.from(h.slice(6), 'base64').toString('utf8').split(':'); return uguale(a, u) && uguale(b.join(':'), p);
}
fs.mkdirSync(DIR, {recursive: true});
const file = k => path.join(DIR, k.split('/').map(encodeURIComponent).join('/'));
const oggetto = (k, buf, meta = {}) => ({key: k, size: buf.length, uploaded: new Date(meta.uploaded || Date.now()), customMetadata: meta.customMetadata || {}, httpMetadata: meta.httpMetadata || {},
  body: new Response(buf).body, text: async () => buf.toString('utf8'), json: async () => JSON.parse(buf.toString('utf8')), arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length)});
const BUCKET = {
  async get(k) { try { const buf = fs.readFileSync(file(k)); let meta = {}; try { meta = JSON.parse(fs.readFileSync(file(k) + '.meta')); } catch {} return oggetto(k, buf, meta); } catch { return null; } },
  async head(k) { try {
    const f=file(k), st=fs.statSync(f); if(!st.isFile()) return null;
    let meta={};try{meta=JSON.parse(fs.readFileSync(f+'.meta'));}catch{}
    return {key:k,size:st.size,uploaded:new Date(meta.uploaded||Date.now()),customMetadata:meta.customMetadata||{},httpMetadata:meta.httpMetadata||{},body:null};
  } catch{return null;} },
  async put(k, v, opt = {}) { const f = file(k); fs.mkdirSync(path.dirname(f), {recursive: true});
    const buf = typeof v === 'string' ? Buffer.from(v) : v instanceof ArrayBuffer ? Buffer.from(v) : ArrayBuffer.isView(v) ? Buffer.from(v.buffer, v.byteOffset, v.byteLength) : Buffer.from(await new Response(v).arrayBuffer());
    fs.writeFileSync(f + '.tmp', buf); fs.renameSync(f + '.tmp', f);
    fs.writeFileSync(f + '.meta', JSON.stringify({uploaded: Date.now(), customMetadata: opt.customMetadata || {}, httpMetadata: opt.httpMetadata || {}})); return oggetto(k, buf); },
  async delete(k) { for (const x of [].concat(k)) { try { fs.unlinkSync(file(x)); fs.unlinkSync(file(x) + '.meta'); } catch {} } },
  async list({prefix = '', limit = 1000, cursor = null} = {}) {
    const out = []; const giro = d => { let v = []; try { v = fs.readdirSync(d, {withFileTypes: true}); } catch {} for (const e of v) { const p = path.join(d, e.name); if (e.isDirectory()) giro(p); else if (!e.name.endsWith('.meta') && !e.name.endsWith('.tmp')) out.push(path.relative(DIR, p).split(path.sep).map(decodeURIComponent).join('/')); } };
    giro(DIR); const chiavi = out.filter(k => k.startsWith(prefix)).sort(); const da = cursor ? +cursor : 0, pag = chiavi.slice(da, da + limit);
    const objects = await Promise.all(pag.map(async k => { const o = await this.head(k); return o && {key: k, size: o.size, uploaded: o.uploaded, customMetadata: o.customMetadata}; }));
    return {objects: objects.filter(Boolean), truncated: da + limit < chiavi.length, cursor: da + limit < chiavi.length ? String(da + limit) : undefined, delimitedPrefixes: []}; }
};
const env = {BUCKET}; const ctx = {waitUntil: p => Promise.resolve(p).catch(() => {}), passThroughOnException() {}};

// ---- orari del giorno, di ieri e di domani dallo statico corrente (processo separato: lo statico e' grande)
const romeDay = (t = Date.now()) => new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Rome', year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date(t));
const giornoServizio = () => romeDay(Date.now() - 3 * 3600 * 1000);
const orari = scheduleCoordinator({dir:DIR,serviceDay:giornoServizio,file});

// ---- intervalli fra i passaggi (vista «Quanto passa tra un bus e l'altro») dal servizio in diretta, nello schema della Release 44
async function aggiornaIntervalli() {
  try { const r = await daGemello(DIRETTA + '/api/v2/headways-r44', {signal: AbortSignal.timeout(60000)}); if (!r.ok) throw Error('HTTP ' + r.status);
    const v = await r.text(); await BUCKET.put('headways/latest.json', v, {httpMetadata: {contentType: 'application/json'}}); }
  catch (e) { console.log('intervalli:', e.message); } }

// ---- metodo CTM per la vista Linea per linea: percorsi misurati col GPS e scarto sul percorso (servizio ctm-dashboard-diretta)
const CACHE = {};
async function prendi(percorso, durata) { const c = CACHE[percorso]; if (c && Date.now() - c.t < durata) return c.v;
  const r = await daGemello(DIRETTA + percorso, {signal: AbortSignal.timeout(60000)}); if (!r.ok) throw Error(percorso + ' HTTP ' + r.status); const v = await r.json(); CACHE[percorso] = {t: Date.now(), v}; return v; }
const ESCLUSE = new Set(['NN', '1L']); const SOGLIA = 0.8;
async function metodoCtm() {
  try {
    const [P, G] = await Promise.all([prendi('/percorsi.json', 3600e3), prendi('/api/programma', 600e3)]);
    let O = null; try { O = await prendi('/api/v2/osservato', 30e3); } catch {}
    const perc = new Map(P.map(p => [p.percorso, p])), corsePerVar = {};
    for (const c of G.corse) corsePerVar[c[0]] = (corsePerVar[c[0]] || 0) + 1;
    const linee = {};
    for (const v of G.varianti) { const L = linee[v[1]] ??= {var: [], corse: 0, coperte: 0}; const n = corsePerVar[v[0]] || 0; L.corse += n; if (perc.has(v[0])) L.coperte += n; L.var.push({id: v[0], dir: v[2], n, p: perc.get(v[0])}); }
    const sc = {}; if (O) for (const m of O.mezzi) if (m.linea && m.scarto_s != null && m.fase === 'in_corsa' && ((m.stato === 'visto' && m.sul_percorso) || m.stato === 'ricostruito')) (sc[m.linea] ??= []).push(m.scarto_s);
    const med = a => { if (!a?.length) return null; const b = [...a].sort((x, y) => x - y), k = b.length >> 1; return b.length % 2 ? b[k] : (b[k - 1] + b[k]) / 2; };
    const out = {};
    for (const [l, L] of Object.entries(linee)) {
      const mis = P.filter(p => p.linea === l), tot = mis.reduce((s, p) => s + p.lunghezza_ricostruita_m, 0), vc = mis.reduce((s, p) => s + p.m_verificati_corroborati, 0);
      const quota = tot ? vc / tot : 0, sensi = {};
      for (const d of ['0', '1']) { const v = L.var.filter(x => x.dir === d && x.p).sort((a, b) => b.n - a.n)[0]; if (v) sensi[d] = {km: v.p.lunghezza_ricostruita_m / 1000, incertezza_m: v.p.incertezza_m, corse: v.n}; }
      const fonte = ESCLUSE.has(l) ? 'r44' : (quota >= SOGLIA && L.coperte > 0 ? 'ctm' : 'in_misura');
      out[l] = {fonte, quota_misurata: +quota.toFixed(3), corse_oggi: L.corse, corse_con_percorso: L.coperte, sensi, scarto_mediano_s: med(sc[l]), mezzi_misurati: sc[l]?.length || 0};
    }
    return {soglia: SOGLIA, escluse: [...ESCLUSE], generato: new Date().toISOString(), linee: out, nota: 'Percorsi misurati col GPS (35 giornate al 11/12/2026), regola «strada comune» non applicata in attesa del revisore. Scarto misurato sul percorso dal feed _v2.'};
  } catch (e) { return {errore: e.message, linee: {}}; }
}

setInterval(() => void orari.refresh(), 120000);
setInterval(aggiornaIntervalli, 60 * 1000);

http.createServer(async (req, res) => {
  let release=null;
  try {
    const u = new URL(req.url, 'http://' + (req.headers.host || 'localhost'));
    if (u.pathname !== '/health' && !autorizzato(req)) { res.writeHead(401, {'WWW-Authenticate': 'Basic realm="Osservatorio", charset="UTF-8"', 'Content-Type': 'text/plain; charset=utf-8'}); return res.end('Accesso riservato'); }
    if (u.pathname === '/api/orario-stato' && (req.method==='GET'||req.method==='HEAD')) {
      const state=orari.status();res.writeHead(state.ready?200:503,{'Content-Type':'application/json','Cache-Control':'no-store'});return res.end(req.method==='HEAD'?undefined:JSON.stringify(state));
    }
    const heavy = u.pathname.startsWith('/api/') && !['/api/presenti','/api/orario-stato'].includes(u.pathname)
      || u.pathname.startsWith('/percorsi-misurati/');
    if(heavy){
      release=await orari.foreground();
      if(!release){const s=orari.status(), boot=!s.ready&&s.phase==='refreshing';res.writeHead(503,{'Content-Type':'application/json','Cache-Control':'no-store','Retry-After':boot?'15':'2'});return res.end(JSON.stringify({code:boot?'SCHEDULE_WARMING':'MIRROR_BUSY',error:boot?'Orario di oggi in preparazione':'Elaborazione in corso, riprova fra pochi secondi'}));}
    }
    // Dashboard dei percorsi misurati servita dallo stesso indirizzo (stessa password, niente secondo accesso nel riquadro)
    if (u.pathname === '/percorsi-misurati') { res.writeHead(301, {Location: '/percorsi-misurati/' + u.search}); return res.end(); }
    if (u.pathname.startsWith('/percorsi-misurati/')) {
      const r = await daGemello(DIRETTA + u.pathname.slice('/percorsi-misurati'.length) + u.search, {signal: AbortSignal.timeout(90000)});
      const h = {'Content-Type': r.headers.get('content-type') || 'application/octet-stream', 'Cache-Control': r.headers.get('cache-control') || 'no-cache'};
      res.writeHead(r.status, h); return res.end(Buffer.from(await r.arrayBuffer())); }
    if (u.pathname === '/api/presenti') { const l = async p => (await BUCKET.list({prefix: p, limit: 5000})).objects.map(o => o.key.slice(p.length).replace(/\.json$/, ''));
      res.writeHead(200, {'Content-Type': 'application/json', 'Cache-Control': 'no-store'}); return res.end(JSON.stringify({history: await l('history/'), schedule: await l('schedule/')})); }
    if (u.pathname === '/api/metodo-ctm') { const v = await metodoCtm(); res.writeHead(200, {'Content-Type': 'application/json', 'Cache-Control': 'no-store'}); return res.end(JSON.stringify(v)); }
    if (u.pathname === '/api/percorsi-linee') { const r = await daGemello(DIRETTA + '/percorsi.json'); res.writeHead(r.status, {'Content-Type': 'application/json', 'Cache-Control': 'max-age=3600'}); return res.end(Buffer.from(await r.arrayBuffer())); }
    if (req.method !== 'GET' && req.method !== 'HEAD' && (/^\/api\/(history|schedule|headways|fleet-peaks-reader|archive-save-status|operations|reader-source)$/.test(u.pathname) || /-work$/.test(u.pathname))
        && (!process.env.LETTORE_TOKEN || req.headers['x-lettore-token'] !== process.env.LETTORE_TOKEN)) { res.writeHead(401, {'Content-Type': 'text/plain'}); return res.end('Non autorizzato'); }
    const chunks = []; for await (const c of req) chunks.push(c);
    const request = new Request(u, {method: req.method, headers: Object.entries(req.headers).filter(([k]) => !['host', 'connection'].includes(k)).map(([k, v]) => [k, String(v)]), body: ['GET', 'HEAD'].includes(req.method) ? undefined : Buffer.concat(chunks)});
    const r = await worker.fetch(request, env, ctx);
    const h = {}; r.headers.forEach((v, k) => { h[k] = v; });
    res.writeHead(r.status, h); res.end(Buffer.from(await r.arrayBuffer()));
  } catch (e) { console.error(e); if (!res.headersSent) res.writeHead(500, {'Content-Type': 'text/plain'}); res.end('Errore: ' + e.message); } finally {release?.();}
}).listen(PORT, () => console.log('Osservatorio in ascolto su', PORT));
setTimeout(() => void orari.refresh(), orari.startupDelay);
setTimeout(aggiornaIntervalli, 45000);
