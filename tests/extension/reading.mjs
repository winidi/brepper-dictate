// Reading along: nothing before Brepper says so, the switches, what stays after the browser was closed,
// tabs that were open before. What the capture itself reads and leaves out is tested in brepper-recall.
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { brepper, copyExtension, freePort, launch, pages, sleep, until } from './lib.mjs';
import { page } from './show-pages.mjs';
export const own = true;

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('reading: ' + name, ok, say); };
  const port = await freePort(), doIt = await freePort();
  const e = copyExtension(port, doIt);
  const say = (n) => `Sentence number ${n} is about the lighthouse and its keeper.`;
  const w = await pages({ '/favicon.ico': { status: 204 }, '*': (u) => page('P' + u.pathname.slice(1), `<h1>Page ${u.pathname.slice(1)}</h1><p>${say(u.pathname.slice(1))}</p>${/3/.test(u.pathname) ? '<label for="pw">Password</label><input id="pw" type="password">' : ''}<label for="t">Note</label><input id="t">`) });
  const profile = mkdtempSync(join(tmpdir(), 'brepper-profile-'));
  let b = await brepper({ port });                               // says nothing about Recall
  let br = await launch({ dir: e.dir, profile });
  await b.wait();
  const p = br.ctx.pages()[0];
  const has = (n) => b.blocks().some((x) => x.text.includes(say(n)));
  const running = async () => { const s = br.ctx.serviceWorkers().at(-1); return s.evaluate(async () => { const [t] = await chrome.tabs.query({ active: true }); const r = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: () => globalThis.__mitlesenRunning }); return r[0].result; }); };
  await p.goto(w.base + '/1'); await sleep(2500);
  is('nothing is read before Brepper says so', b.batches.length === 0 && !(await running()), `${b.batches.length} batches, script in the page: ${await running()}`);
  await b.call('settings', { recall: false }); await sleep(800);
  is('nothing with recall: false', b.batches.length === 0 && !(await running()));

  await b.call('settings', { recall: true, paused: false, typed: false, secretPages: false, categories: { bank: true, nonsense: 'x' }, blocklist: ['localhost'] });
  is('switched on: the page in front is read', await until(() => has(1), 6000));
  const kept = await br.sw.evaluate(() => chrome.storage.local.get(null));
  is('the settings are written to the capture’s own names', kept.recordTyped === false && kept.readSecretPages === false && kept.readCategories.bank === true && !('nonsense' in kept.readCategories) && kept.blocklist.length === 1, JSON.stringify(kept));
  await p.goto(w.base + '/2');
  is('the next page is read', await until(() => has(2), 6000));
  await p.goto(w.base + '/33'); await sleep(2000);
  is('secretPages: false: a page with a password field is not read', !has(33));
  await p.goto(w.other + '/22'); await sleep(2000);
  is('an address of the list is not read', !has(22));
  await b.call('settings', { recall: true, typed: true, secretPages: true, categories: {}, blocklist: [] });
  await p.goto(w.base + '/3'); await until(() => has(3), 6000);
  await p.click('#pw'); await p.keyboard.type('Sesame-open-77', { delay: 20 }); await p.click('#t'); await p.keyboard.type('a note about marble', { delay: 20 }); await p.click('h1');
  is('typed text is read', await until(() => b.blocks().some((x) => x.text.includes('a note about marble')), 6000), JSON.stringify(b.blocks().filter((x) => x.typed || /note/.test(x.text)).slice(0, 2)));
  await sleep(1500);
  is('a password is not', !JSON.stringify(b.batches).includes('Sesame'));

  await b.call('settings', { recall: true, paused: true }); await sleep(300);
  let n = b.batches.length;
  await p.goto(w.base + '/4'); await sleep(2500);
  is('paused: nothing', b.batches.length === n, `${b.batches.length - n} batches`);
  await b.call('settings', { recall: true, paused: false }); await sleep(300);
  await p.goto(w.base + '/5');
  is('and goes on after it', await until(() => has(5), 6000));

  // a table in which values come again: every row keeps its own, in its place; the same text outside of tables is one record
  w.routes['/table'] = page('Rates', `<p>As of today</p><table><tr><th>Name</th><th>2025</th><th>2026</th></tr>${[['Alpha', '4.35 %', '4.35 %'], ['Beta', '3.90 %', '4.35 %'], ['Gamma', '4.35 %', '3.90 %']]
    .map((r) => `<tr>${r.map((x) => `<td>${x}</td>`).join('')}</tr>`).join('')}</table><p>As of today</p>`);
  await p.goto(w.base + '/table');
  await until(() => b.blocks().some((x) => x.text === 'Gamma'), 6000); await sleep(1500);
  const read = b.blocks().filter((x) => /table/.test(x.at || '') || /^(Alpha|Beta|Gamma|As of today|\d\.\d\d %)$/.test(x.text)).sort((x, y) => (x.order < y.order ? -1 : 1)).map((x) => x.text);
  is('a table keeps every value of every row', read.join('|').includes('Alpha|4.35 %|4.35 %|Beta|3.90 %|4.35 %|Gamma|4.35 %|3.90 %'), read.join('|'));
  is('the same line twice on a page is read once', read.filter((x) => x === 'As of today').length === 1, read.join('|'));

  // what the receiver answers
  b.status = 400; await p.goto(w.base + '/51'); await sleep(2500); b.status = 204;
  await p.goto(w.base + '/52');
  is('a batch that is refused does not hold up the next ones', await until(() => has(52), 6000) && !has(51));
  b.status = 503; await p.goto(w.base + '/53'); await sleep(2000);
  await b.call('settings', { recall: true, paused: true }); await sleep(1000);
  await b.call('settings', { recall: true, paused: false }); b.status = 204;
  is('read before a pause: kept, and delivered after it', await until(() => has(53), 20000));
  b.status = 503; await p.goto(w.base + '/54'); await sleep(2000);
  await b.call('settings', { recall: false }); await sleep(500); b.status = 204;
  await b.call('settings', { recall: true }); await p.goto(w.base + '/55'); await until(() => has(55), 20000);
  is('read before Recall was switched off: dropped', has(55) && !has(54));

  // off and on again in the same page: its records must not take the numbers of the first ones
  const ids = new Set(b.batches.flatMap((x) => x.blocks.map((y) => y.id)));
  await b.call('settings', { recall: false }); await sleep(600); n = b.batches.length;
  await p.evaluate((s) => document.body.insertAdjacentHTML('beforeend', `<p>${s}</p>`), say(60)); await sleep(2000);
  is('off: nothing more is read', b.batches.length === n && !has(60) && !(await running()));
  await p.evaluate(() => { location.hash = 'inbox'; }); await sleep(1500);
  const left = await br.ctx.serviceWorkers().at(-1).evaluate(() => [meta.size, loadUrls.size, routeVerdicts.size]);
  is('off: no address is kept or told', left.join() === '0,0,0', left.join());
  const page2 = await br.ctx.newPage(); await page2.goto(w.base + '/6'); await sleep(1500);
  is('off: no script in a new page', !(await running())); 
  await b.call('settings', { recall: true });
  is('on again: the tab in front', await until(() => has(6), 6000));
  await p.bringToFront();
  is('on again: an older tab when it is looked at', await until(() => has(60), 8000));
  const again = b.batches.slice(n).flatMap((x) => x.blocks.map((y) => [y.id, y.text])).filter(([, t]) => t.includes(say(60)));
  is('its records have numbers of their own', again.length > 0 && again.every(([id]) => !ids.has(id)), JSON.stringify(again[0]));

  // off and on again at once, with a tab that hangs (it holds up the switching off for three seconds): what is
  // read by then belongs to the time after
  const busy = await br.ctx.newPage(); await busy.goto(w.other + '/63'); await p.bringToFront();
  await p.goto(w.base + '/61'); await until(() => has(61)); b.status = 503;
  busy.evaluate(() => { const end = Date.now() + 5000; while (Date.now() < end); }).catch(() => {}); await sleep(200);
  await b.call('settings', { recall: false }); await b.call('settings', { recall: true });
  await p.goto(w.base + '/62'); await sleep(5000); b.status = 204;
  is('off and on at once: what is read then is kept', await until(() => has(62), 20000)); await busy.close();

  // Brepper is closed: pages are read, and delivered when it is back
  await b.close(); await sleep(300);
  await p.goto(w.base + '/7'); await sleep(2500);
  b = await brepper({ port });
  await b.wait(20000);
  is('read while Brepper was away, delivered after', await until(() => has(7), 15000));

  // the browser is closed and opened; Brepper is there but silent about settings
  await br.close(); await b.close();
  b = await brepper({ port }); br = await launch({ dir: e.dir, profile }); await b.wait();
  const q = br.ctx.pages()[0]; await q.goto(w.base + '/8');
  is('still on after the browser was opened again', await until(() => has(8), 8000));
  await b.call('settings', { recall: false }); await br.close(); await b.close();
  b = await brepper({ port }); br = await launch({ dir: e.dir, profile }); await b.wait();
  await br.ctx.pages()[0].goto(w.base + '/9'); await sleep(2500);
  is('still off after the browser was opened again', b.batches.length === 0);
  // a page in the browser's page cache is told nothing: what it does when it comes back
  await br.close();
  await b.call('settings', { recall: true, paused: false }).catch(() => {});
  await b.close(); b = await brepper({ port, settings: { recall: true, paused: false } });
  br = await launch({ dir: e.dir, profile, ignoreDefaultArgs: ['--disable-back-forward-cache'] }); await b.wait(); await sleep(500);
  const c = br.ctx.pages()[0], put = (k) => c.evaluate((s) => document.body.insertAdjacentHTML('beforeend', `<p>${s}</p>`), say(k));
  const away = async (k, change) => {                           // to another page, a change, and back; true: it is the same document
    await c.goto(w.base + '/' + k); await until(() => has(k), 8000); await c.evaluate(() => { window.mine = 1; });
    await c.goto(w.base + '/' + k + '0'); await sleep(600); await change(); await sleep(500);
    await c.goBack({ waitUntil: 'commit' }); await sleep(600); return c.evaluate(() => window.mine === 1);
  };
  let same = await away(71, () => b.call('settings', { recall: true, paused: true }));
  await put(72); await sleep(2000); const quiet = !has(72);
  await b.call('settings', { recall: true, paused: false }); await sleep(300); await put(73);
  is('a page out of the page cache: paused with the others, and read on after it', same && quiet && await until(() => has(73), 6000), `same document: ${same}, quiet: ${quiet}`);
  same = await away(74, () => b.call('settings', { recall: false })); n = b.batches.length;
  await put(75); await sleep(2000);
  is('a page out of the page cache: off with the others', same && b.batches.length === n);
  await br.close(); await b.close(); await w.close(); e.remove(); rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
}
