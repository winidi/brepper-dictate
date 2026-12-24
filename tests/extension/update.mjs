// Brepper has put newer files into the folder: the extension loads itself again, once per build, and what
// was open and under way goes on.
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { brepper, copyExtension, EXTENSION, freePort, launch, pages, sleep, until } from './lib.mjs';
import { page } from './show-pages.mjs';
export const own = true;

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('update: ' + name, ok, say); };
  const read = (f) => readFileSync(join(EXTENSION, f), 'utf8');
  const disk = JSON.parse(read('build.json')), BUILD = /const BUILD = '(\d+)'/.exec(read('background.js'))[1];
  is('one build number in all places', disk.build === BUILD && disk.version === JSON.parse(read('manifest.json')).version, `${disk.build} ${BUILD} ${disk.version}`);

  const b = await brepper({ settings: { recall: true } });
  const e = copyExtension(b.port, await freePort());
  const w = await pages({ '/favicon.ico': { status: 204 }, '*': (u) => page('U', `<h1>Page ${u.pathname}</h1><p id="p">The keeper of page ${u.pathname} lights the lamp.</p>`) });
  const br = await launch({ dir: e.dir, developer: true });
  await b.wait();
  const errors = [];
  const p = br.ctx.pages()[0], q = await br.ctx.newPage();
  for (const x of [p, q]) { x.on('pageerror', (z) => errors.push(String(z))); x.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); }); }
  await q.goto(w.base + '/back'); await until(() => b.blocks().some((x) => x.text.includes('/back')), 6000);
  await p.bringToFront(); await p.goto(w.base + '/front'); await until(() => b.blocks().some((x) => x.text.includes('/front')), 6000);
  is('told the build that runs: nothing happens', (await b.ask('update', { build: BUILD })).how === 'up to date');
  const next = String(Number(BUILD) + 1);
  is('told a build that is not in its folder', (await b.ask('update', { build: next })).how === 'other files');
  const bump = (to) => { e.edit('background.js', (s) => s.replace(/const BUILD = '\d+'/, `const BUILD = '${to}'`)); e.edit('build.json', () => JSON.stringify({ ...disk, build: to })); };
  // text that waits to be delivered when the word comes
  b.status = 503;
  await p.evaluate(() => document.body.insertAdjacentHTML('beforeend', '<p>This line waited for Brepper while the update came.</p>')); await sleep(2500);
  bump(next);
  const n = b.heard.filter((x) => x.hello).length;
  const r = await b.ask('update', { build: next }); is('answers before it goes', r.how === 'reloading', JSON.stringify(r));
  is('asked again meanwhile', (await b.ask('update', { build: next })).how === 'reloading');
  await sleep(1500); b.status = 204;
  const t0 = Date.now();
  const back = await until(() => b.heard.filter((x) => x.hello).length > n && b.connected(), 40000);
  is('comes back with the new build', back && b.hello().build === next, `${Date.now() - t0} ms, ${JSON.stringify(b.hello())}`);
  is('what waited was delivered first', b.blocks().some((x) => x.text.includes('waited for Brepper')));
  await sleep(1500);
  const sw = br.ctx.serviceWorkers().at(-1);
  is('settings are still there', (await sw.evaluate(() => chrome.storage.local.get('recall'))).recall === true);
  let from = b.batches.length;
  await p.evaluate(() => document.body.insertAdjacentHTML('beforeend', '<p>Written after the update, to be read once.</p>'));
  await until(() => b.blocks().some((x) => x.text.includes('Written after')), 6000); await sleep(1500);
  let m = b.batches.slice(from).flatMap((x) => x.blocks).filter((x) => x.text.includes('Written after')).length;
  is('the tab in front is read on, once', m === 1, `${m} times`);
  await q.bringToFront(); await sleep(800);
  await q.evaluate(() => document.body.insertAdjacentHTML('beforeend', '<p>The other tab says something new as well.</p>'));
  await until(() => b.blocks().some((x) => x.text.includes('The other tab')), 6000); await sleep(1000);
  m = b.blocks().filter((x) => x.text.includes('The other tab')).length;
  is('another open tab is read on, once', m === 1, `${m} times`);
  const ids = new Map(); let clash = 0;
  for (const x of b.batches) for (const y of x.blocks) { const k = x.session.id + ' ' + y.id; if (ids.has(k) && ids.get(k) !== y.text && x.ext.build !== undefined && ids.get(k + ' b') !== x.ext.build) clash++; ids.set(k, y.text); ids.set(k + ' b', x.ext.build); }
  is('no record of the new build takes the number of an old one', clash === 0, `${clash}`);
  is('show works in a tab from before', (await b.call('show', { url: w.base + '/front', quote: 'The keeper of page /front lights the lamp.' })).how === 'exact');
  is('no errors in the pages', errors.length === 0, errors.slice(0, 3).join(' | '));
  is('told the same build again: nothing', (await b.ask('update', { build: next })).how === 'up to date');

  // files that claim a build their code does not have: once, then never again
  const lie = String(Number(next) + 1);
  e.edit('build.json', () => JSON.stringify({ ...disk, build: lie }));
  const k = b.heard.filter((x) => x.hello).length;
  is('files whose code is older than they say', (await b.ask('update', { build: lie })).how === 'reloading');
  await until(() => b.heard.filter((x) => x.hello).length > k && b.connected(), 20000); await sleep(500);
  is('no circle', (await b.ask('update', { build: lie })).how === 'tried already');
  await sleep(1500); is('no circle: it stays', b.heard.filter((x) => x.hello).length === k + 1);
  e.edit('manifest.json', (s) => s.slice(0, 40));
  is('half copied files are not loaded', (await b.ask('update', { build: String(Number(lie) + 1) })).how === 'not ready');
  await br.close(); await b.close(); await w.close(); e.remove();
}
