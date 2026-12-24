// The extension with Brepper's own server (recall_server.py) instead of the stand-in of lib.mjs. Needs a
// Python with Brepper's requirements: BREPPER_PYTHON, else the .venv of the repository.
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { existsSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { copyExtension, freePort, here, launch, pages, SECRET, sleep, until } from './lib.mjs';
import { filler, page } from './show-pages.mjs';
export const own = true;

const python = () => process.env.BREPPER_PYTHON || [join(here, '..', '..', '.venv', 'Scripts', 'python.exe'), join(here, '..', '..', '.venv', 'bin', 'python')].find(existsSync) || 'python3';
function server(secret) {
  const p = spawn(python(), [join(here, 'real_server.py'), secret], { stdio: ['pipe', 'pipe', 'inherit'] });
  const self = { texts: [], port: 0 }, waiting = new Map();
  let n = 0;
  createInterface({ input: p.stdout }).on('line', (l) => { const m = JSON.parse(l); if (m.port) self.port = m.port; if (m.batch) self.texts.push(...m.batch); if (m.id) { waiting.get(m.id)?.(m); waiting.delete(m.id); } });
  self.ask = (m) => new Promise((r) => { const id = ++n; waiting.set(id, r); p.stdin.write(JSON.stringify({ id, ...m }) + '\n'); });
  self.clients = async () => (await self.ask({ op: 'clients' })).answer.clients;
  self.close = () => p.stdin.end();
  return self;
}

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('real server: ' + name, ok, say); };
  const s = server(SECRET);
  if (!await until(() => s.port, 15000)) { is('starts', false); s.close(); return; }
  const e = copyExtension(s.port, await freePort());
  const w = await pages({ '/favicon.ico': { status: 204 }, '*': (u) => page('Real', `${filler(20)}<p>The keeper of page ${u.pathname} lights the lamp.</p>${filler(20)}`) });
  const br = await launch({ dir: e.dir });
  const [c] = await until(async () => { const l = await s.clients(); return l.length ? l : null; }, 15000) || [];
  is('the two know each other', !!c && c.version === '1.0.0' && /^\d+$/.test(c.build), JSON.stringify(c));
  const p = br.ctx.pages()[0];
  await p.goto(w.base + '/one');
  is('told the settings, reads and delivers', await until(() => s.texts.some((t) => t.includes('/one')), 10000));
  const r = await s.ask({ op: 'show', args: { url: w.base + '/one', quote: 'The keeper of page /one lights the lamp', lines: [], wait: 20 } });
  is('show', r.answer?.how === 'exact', JSON.stringify(r));
  is('an error is a sentence', (await s.ask({ op: 'click', args: { number: 5, name: 'x' } })).error?.endsWith('.') === true);
  // pair.json was made anew while the browser was open
  const fresh = randomBytes(32).toString('hex');
  writeFileSync(join(e.dir, 'pair.json'), JSON.stringify({ secret: fresh }));
  await s.ask({ secret: fresh });
  await p.goto(w.base + '/two');
  is('a new pair: what was read is delivered all the same', await until(() => s.texts.some((t) => t.includes('/two')), 40000));
  is('a new pair: connected', await until(async () => (await s.clients()).length === 1, 10000));
  // the extension's file is of another Brepper
  writeFileSync(join(e.dir, 'pair.json'), JSON.stringify({ secret: SECRET }));
  await br.ctx.serviceWorkers().at(-1).evaluate(() => bridge.again()); await sleep(3000);
  is('another secret: not connected', (await s.clients()).length === 0);
  await br.close(); s.close(); await w.close(); e.remove();
}
