// Osservatorio CTM · Release 44 con dati corretti.
// Esegue il Worker originale della Release 44 in Node, con un BUCKET su disco al posto dello storage della piattaforma.
// Dati: statico GTFS CTM corrente (orario.mjs), feed GTFS-RT _v2 pubblici, intervalli fra i passaggi dal servizio
// ctm-dashboard-diretta (metodo dei percorsi misurati). Sola lettura dei feed pubblici; non scrive su sistemi CTM.
import http from 'node:http'; import fs from 'node:fs'; import path from 'node:path'; import {spawn} from 'node:child_process';
import worker from './dist/server/index.js';
const DIR = process.env.DATI || '/tmp/osservatorio'; const PORT = +(process.env.PORT || 10000);
const DIRETTA = process.env.DIRETTA || 'https://ctm-dashboard-diretta.onrender.com';
fs.mkdirSync(DIR, {recursive: true});
const file = k => path.join(DIR, k.split('/').map(encodeURIComponent).join('/'));
const oggetto = (k, buf, meta = {}) => ({key: k, size: buf.length, uploaded: new Date(meta.uploaded || Date.now()), customMetadata: meta.customMetadata || {}, httpMetadata: meta.httpMetadata || {},
  body: new Response(buf).body, text: async () => buf.toString('utf8'), json: async () => JSON.parse(buf.toString('utf8')), arrayBuffer: async () => buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length)});
const BUCKET = {
  async get(k) { try { const buf = fs.readFileSync(file(k)); let meta = {}; try { meta = JSON.parse(fs.readFileSync(file(k) + '.meta')); } catch {} return oggetto(k, buf, meta); } catch { return null; } },
  async head(k) { const o = await this.get(k); return o && {...o, body: null}; },
  async put(k, v, opt = {}) { const f = file(k); fs.mkdirSync(path.dirname(f), {recursive: true});
    const buf = typeof v === 'string' ? Buffer.from(v) : v instanceof ArrayBuffer ? Buffer.from(v) : ArrayBuffer.isView(v) ? Buffer.from(v.buffer, v.byteOffset, v.byteLength) : Buffer.from(await new Response(v).arrayBuffer());
    fs.writeFileSync(f + '.tmp', buf); fs.renameSync(f + '.tmp', f);
    fs.writeFileSync(f + '.meta', JSON.stringify({uploaded: Date.now(), customMetadata: opt.customMetadata || {}, httpMetadata: opt.httpMetadata || {}})); return oggetto(k, buf); },
  async delete(k) { for (const x of [].concat(k)) { try { fs.unlinkSync(file(x)); fs.unlinkSync(file(x) + '.meta'); } catch {} } },
  async list({prefix = '', limit = 1000, cursor = null} = {}) {
    const out = []; const giro = d => { let v = []; try { v = fs.readdirSync(d, {withFileTypes: true}); } catch {} for (const e of v) { const p = path.join(d, e.name); if (e.isDirectory()) giro(p); else if (!e.name.endsWith('.meta') && !e.name.endsWith('.tmp')) out.push(path.relative(DIR, p).split(path.sep).map(decodeURIComponent).join('/')); } };
    giro(DIR); const chiavi = out.filter(k => k.startsWith(prefix)).sort(); const da = cursor ? +cursor : 0, pag = chiavi.slice(da, da + limit);
    const objects = await Promise.all(pag.map(async k => { const o = await this.head(k); return {key: k, size: o.size, uploaded: o.uploaded, customMetadata: o.customMetadata}; }));
    return {objects, truncated: da + limit < chiavi.length, cursor: da + limit < chiavi.length ? String(da + limit) : undefined, delimitedPrefixes: []}; }
};
const env = {BUCKET}; const ctx = {waitUntil: p => Promise.resolve(p).catch(() => {}), passThroughOnException() {}};

// ---- orari del giorno, di ieri e di domani dallo statico corrente (processo separato: lo statico e' grande)
const romeDay = (t = Date.now()) => new Intl.DateTimeFormat('en-CA', {timeZone: 'Europe/Rome', year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date(t));
const giornoServizio = () => romeDay(Date.now() - 3 * 3600 * 1000);
let ultimoOrario = 0;
function aggiornaOrari() { const g = giornoServizio(), d = new Date(g + 'T12:00:00Z');
  const giorni = [-1, 0, 1].map(k => new Date(d.getTime() + k * 86400000).toISOString().slice(0, 10));
  return new Promise(ok => { const p = spawn(process.execPath, ['--max-old-space-size=380', 'orario-cli.mjs', DIR, ...giorni], {stdio: 'inherit'}); p.on('exit', c => { ultimoOrario = Date.now(); console.log('orari', giorni.join(' '), 'uscita', c); ok(); }); }); }

// ---- intervalli fra i passaggi (vista «Quanto passa tra un bus e l'altro») dal servizio in diretta, nello schema della Release 44
async function aggiornaIntervalli() {
  try { const r = await fetch(DIRETTA + '/api/v2/headways-r44', {signal: AbortSignal.timeout(60000)}); if (!r.ok) throw Error('HTTP ' + r.status);
    const v = await r.text(); await BUCKET.put('headways/latest.json', v, {httpMetadata: {contentType: 'application/json'}}); }
  catch (e) { console.log('intervalli:', e.message); } }

setInterval(() => { if (Date.now() - ultimoOrario > 6 * 3600 * 1000 || !fs.existsSync(file('schedule/' + giornoServizio() + '.json'))) aggiornaOrari(); }, 10 * 60 * 1000);
setInterval(aggiornaIntervalli, 60 * 1000);

http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://' + (req.headers.host || 'localhost'));
    if (u.pathname === '/api/presenti') { const l = async p => (await BUCKET.list({prefix: p, limit: 5000})).objects.map(o => o.key.slice(p.length).replace(/\.json$/, ''));
      res.writeHead(200, {'Content-Type': 'application/json', 'Cache-Control': 'no-store'}); return res.end(JSON.stringify({history: await l('history/'), schedule: await l('schedule/')})); }
    if (u.pathname === '/api/percorsi-linee') { const r = await fetch(DIRETTA + '/percorsi.json'); res.writeHead(r.status, {'Content-Type': 'application/json', 'Cache-Control': 'max-age=3600'}); return res.end(Buffer.from(await r.arrayBuffer())); }
    if (req.method !== 'GET' && req.method !== 'HEAD' && (/^\/api\/(history|schedule|headways|fleet-peaks-reader|archive-save-status|operations|reader-source)$/.test(u.pathname) || /-work$/.test(u.pathname))
        && (!process.env.LETTORE_TOKEN || req.headers['x-lettore-token'] !== process.env.LETTORE_TOKEN)) { res.writeHead(401, {'Content-Type': 'text/plain'}); return res.end('Non autorizzato'); }
    const chunks = []; for await (const c of req) chunks.push(c);
    const request = new Request(u, {method: req.method, headers: Object.entries(req.headers).filter(([k]) => !['host', 'connection'].includes(k)).map(([k, v]) => [k, String(v)]), body: ['GET', 'HEAD'].includes(req.method) ? undefined : Buffer.concat(chunks)});
    const r = await worker.fetch(request, env, ctx);
    const h = {}; r.headers.forEach((v, k) => { h[k] = v; });
    res.writeHead(r.status, h); res.end(Buffer.from(await r.arrayBuffer()));
  } catch (e) { console.error(e); if (!res.headersSent) res.writeHead(500, {'Content-Type': 'text/plain'}); res.end('Errore: ' + e.message); }
}).listen(PORT, () => console.log('Osservatorio in ascolto su', PORT));
aggiornaOrari().then(aggiornaIntervalli);
