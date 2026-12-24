// The two lines to Brepper: Brepper starts later, goes away and comes back, the browser has put the
// extension's background to sleep; the old line of "Brepper Do it" answers word for word as it did.
import { brepper, copyExtension, freePort, launch, pages, sleep, until } from './lib.mjs';
import { filler, page } from './show-pages.mjs';
export const own = true;

export async function stopWorker(ctx) {
  const p = await ctx.newPage();
  await p.goto('chrome://serviceworker-internals/');
  await sleep(300);
  await p.evaluate(() => { for (const b of document.querySelectorAll('button.stop')) b.click(); });
  await sleep(700);
  await p.close();
}

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('line: ' + name, ok, say); };
  const port = await freePort(), old = await freePort();
  const e = copyExtension(port, old);
  const w = await pages({ '/': page('Line', `<h1>Buttons</h1><button>Order the lantern</button><select><option>One</option><option>Two</option></select>${filler(40)}<p>Terms of the harbour</p>`), '/favicon.ico': { status: 204 } });
  const br = await launch({ dir: e.dir });
  await sleep(4000);
  let t0 = Date.now();
  let b = await brepper({ port, settings: { recall: false } });
  let h = await b.wait(15000).catch(() => null);
  is('Brepper starts four seconds later', !!h && Date.now() - t0 < 6500, `${Date.now() - t0} ms, ${JSON.stringify(h)}`);
  is('the hello says what the contract asks for', !!h && h.hello === 'brepper' && h.version === '1.0.0' && /^\d+$/.test(h.build) && !!h.browser, JSON.stringify(h));
  is('it says at once that the browser is in front', await until(() => b.heard.some((x) => x.focus === true), 2000));
  is('the origin is the extension', b.origins.every((o) => o === 'chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc'), b.origins[0]);
  await b.close(); await sleep(500);
  t0 = Date.now(); b = await brepper({ port, settings: { recall: false } });
  h = await b.wait(15000).catch(() => null);
  is('Brepper was started again', !!h, `${Date.now() - t0} ms`);
  await b.close();
  await stopWorker(br.ctx); await stopWorker(br.ctx);
  t0 = Date.now(); b = await brepper({ port, settings: { recall: false } });
  const p = br.ctx.pages()[0];
  await p.goto(w.base + '/'); const q = await br.ctx.newPage(); await sleep(100); await q.close();
  h = await b.wait(40000).catch(() => null);
  is('the background slept, a tab was opened', !!h, `${Date.now() - t0} ms`);
  is('the settings come over the line, and are kept', await until(async () => { const s = br.ctx.serviceWorkers().at(-1); return s && (await s.evaluate(() => chrome.storage.local.get('recall')).catch(() => ({}))).recall === false; }, 4000));

  // the old line: a Brepper from before
  const d = await brepper({ port: old, path: '/brepper-do' });
  await br.ctx.newPage().then((x) => x.close()); await sleep(2500);
  is('the old line stays closed by itself', !d.connected() && d.raw.length === 0);
  const sws = await br.ctx.newPage(); await sws.goto('chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc/options.html'); await sws.check('#do-it'); await sleep(300); await sws.close();
  h = await d.wait(40000).catch(() => null);
  is('the old line', !!h && h.hello === 'brepper-do' && !!h.version, JSON.stringify(h));
  if (h) {
    await p.bringToFront(); await sleep(200);
    const tree = JSON.parse((await d.call('tree')).tree);
    const c = tree.controls.find((x) => x.name === 'Order the lantern');
    is('old line: tree', !!c && ['id', 'kind', 'name', 'state', 'x', 'y', 'w', 'h'].every((k) => k in c), JSON.stringify(c));
    const s = tree.controls.find((x) => x.kind !== 'button');
    let r = await d.ask('choose', { number: s.id, option: 'Two' }); is('old line: choose', r.how === 'chose Two', JSON.stringify(r));
    r = await d.ask('find', { text: 'terms of the harbour' }); is('old line: find', r.how === 'scrolled to "Terms of the harbour" (1 of 1)', JSON.stringify(r));
    r = await d.ask('find', { text: 'no such words here' }); is('old line: find nothing', r.how === 'not on the page', JSON.stringify(r));
    r = await d.ask('where', { text: 'terms of the harbour' }); is('old line: where', !!r.at && r.at.w > 0, JSON.stringify(r));
    await d.ask('pointer_reset'); await p.mouse.move(111, 222);
    r = await d.ask('pointer'); is('old line: pointer', !!r.at && r.at.x === 111 && r.at.y === 222, JSON.stringify(r));
    r = await d.ask('type', { number: 1, text: 'x' }); is('old line: nothing more than before', r.error === 'unknown request', JSON.stringify(r));
  }

  const sws2 = await br.ctx.newPage(); await sws2.goto('chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc/options.html'); await sleep(500);
  is('the switch shows that it is on', await sws2.isChecked('#do-it')); await sws2.uncheck('#do-it'); await sleep(500); await sws2.close();
  is('switched off: closed', !d.connected());

  // the status page
  const o = await br.ctx.newPage();
  await o.goto(`chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc/options.html`); await sleep(600);
  const text = () => o.evaluate(() => document.body.innerText);
  is('status page: connected, nothing read', /Mit Brepper verbunden|Connected to Brepper/.test(await text()) && /Recall ist aus|Recall is off/.test(await text()), (await text()).replace(/\s+/g, ' ').slice(0, 200));
  await b.call('settings', { recall: true, paused: true }); await sleep(300);
  is('status page: paused', /pausiert|paused/.test(await text()));
  await b.call('settings', { recall: true, paused: false }); await b.close(); await sleep(2200);
  is('status page: Brepper is gone', /nicht erreichbar|cannot be reached/.test(await text()));
  await br.close(); await d.close(); await w.close(); e.remove();
}
