// Uso: node orario-cli.mjs <cartella-bucket> <giorno> [<giorno>...] — scrive <cartella>/schedule/<giorno>.json
import fs from 'node:fs'; import path from 'node:path';
import {scaricaStatico, costruisciGiorni} from './orario.mjs';
const [dir, ...giorni] = process.argv.slice(2);
const s = await scaricaStatico();
fs.mkdirSync(path.join(dir, 'schedule'), {recursive: true});
for (const g of giorni) {
  const v = costruisciGiorni(s, [g])[g];
  if (Object.keys(v.trips).length) {
    const f=path.join(dir, 'schedule', g+'.json');
    fs.writeFileSync(f+'.tmp',JSON.stringify(v));
    fs.renameSync(f+'.tmp',f);
    console.log('orario',g,Object.keys(v.trips).length,'corse');
  }
  global.gc?.();
}
console.log('orario picco RSS KiB',process.resourceUsage().maxRSS);
