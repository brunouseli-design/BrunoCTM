// Uso: node orario-cli.mjs <cartella-bucket> <giorno> [<giorno>...] — scrive <cartella>/schedule/<giorno>.json
import fs from 'node:fs'; import path from 'node:path';
import {scaricaStatico, costruisciGiorni} from './orario.mjs';
const [dir, ...giorni] = process.argv.slice(2);
const s = await scaricaStatico(); const out = costruisciGiorni(s, giorni);
fs.mkdirSync(path.join(dir, 'schedule'), {recursive: true});
for (const [g, v] of Object.entries(out)) if (Object.keys(v.trips).length) { const f = path.join(dir, 'schedule', g + '.json'); fs.writeFileSync(f + '.tmp', JSON.stringify(v)); fs.renameSync(f + '.tmp', f); console.log('orario', g, Object.keys(v.trips).length, 'corse'); }
console.log('memoria MB', process.memoryUsage().rss / 1e6 | 0);
