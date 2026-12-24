#!/usr/bin/env node
// node run.mjs [suite …] [--only words of a case] [--out folder for pictures of what failed]
// Suites: show, ops, hold, hands, line, pair, real, reading, notes, secrets, update. Exit code 0: everything held.
import { mkdirSync } from 'node:fs';
import { brepper, copyExtension, freePort, launch, pages } from './lib.mjs';

const args = process.argv.slice(2);
const take = (n) => { const i = args.indexOf(n); return i < 0 ? null : args.splice(i, 2)[1]; };
const only = take('--only'), out = take('--out');
if (out) mkdirSync(out, { recursive: true });
const wanted = args.length ? args : ['show', 'ops', 'hold', 'hands', 'line', 'pair', 'real', 'reading', 'notes', 'secrets', 'update'];
const results = [];
const check = (name, ok, say = '') => { results.push({ name, ok: !!ok }); console.log(`${ok ? 'ok  ' : 'FAIL'} ${name}${say ? '  (' + say + ')' : ''}`); };
const t0 = Date.now();
for (const name of wanted) {
  const suite = await import(`./${name}.mjs`);
  if (suite.own) { try { await suite.run({ check, only, out }); } catch (x) { check(name, false, String(x && x.stack || x)); } continue; }
  const b = await brepper({ settings: { recall: false } });
  const e = copyExtension(b.port, await freePort());
  const w = await pages({ '/favicon.ico': { status: 204 } });
  const br = await launch({ dir: e.dir });
  try { await b.wait(); await suite.run({ b, br, w, e, check, only, out }); } catch (x) { check(name, false, String(x && x.stack || x)); }
  await br.close(); await b.close(); await w.close(); e.remove();
}
const bad = results.filter((r) => !r.ok);
console.log(`${results.length - bad.length} of ${results.length} held, ${((Date.now() - t0) / 1000).toFixed(0)} s`);
process.exit(bad.length ? 1 : 0);
