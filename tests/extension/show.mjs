// "Show me the place", against the pages of show-pages.mjs: the answer must be the right one, and "exact"
// must be true on a screenshot too.
import { until, sleep } from './lib.mjs';
import { cases, filler, page } from './show-pages.mjs';
import { yellow } from './pixels.mjs';

export async function run({ b, br, w, check, only, out }) {
  for (const [i, c] of cases.entries()) {
    if (only && !c.name.includes(only)) continue;
    const path = '/show' + i;
    w.routes[path] = typeof c.html === 'function' ? c.html(w) : c.html;
    for (const [k, v] of Object.entries(c.more || {})) w.routes[k] = v;
    let quote = c.quote;
    if (c.quoteFrom) quote = new RegExp(`id="${c.quoteFrom}">([^<]+)`).exec(w.routes[path])[1];
    if (c.first) { await b.ask('show', { url: w.base + path, quote: c.first, wait: 25 }); await sleep(600); }
    const t0 = Date.now();
    const r = await b.ask('show', { url: w.base + (c.asked || path), quote, lines: c.lines || [], wait: 25 });
    const ms = Date.now() - t0;
    const p = br.ctx.pages().find((x) => x.url().startsWith(w.base + path) || (c.at && x.url().startsWith(w.base + c.at)));
    const want = [].concat(c.how);
    let ok = want.includes(r.how) && (!c.why || r.why === c.why), say = `${r.how}${r.why ? '/' + r.why : ''} ${ms} ms`;
    if (c.quick && ms > c.quick) { ok = false; say += ' (too slow)'; }
    if (ok && p && (r.how === 'exact' || r.how === 'close') && c.pixels !== false) {
      if (c.stays) await sleep(3500); else await sleep(300);
      const y = await until(async () => { const v = await yellow(br.ctx, await p.screenshot()); return v.n > 150 ? v : null; }, 2500, 200);
      if (!y) { ok = false; say += ' but no mark on the screenshot'; }
      else say += ` mark ${y.n} px at y ${y.top}–${y.bottom}`;
      if (c.target === 'iframe') {               // the mark lies in the frame, and the frame in the window
        const box = await p.locator('iframe').boundingBox();
        if (!y || !box || y.top < box.y - 2 || y.bottom > box.y + box.height + 2) { ok = false; say += ' but not in the frame'; }
      } else if (c.target) {
        const inside = await p.evaluate((s) => { for (let k = 0; k < 5; k++) { const h = CSS.highlights.get('brepper-spot-' + k); if (h) for (const g of h) return document.querySelector(s).contains(g.startContainer); } return false; }, c.target);
        if (!inside) { ok = false; say += ' at the wrong one'; }
      }
    }
    if (ok && c.lateFor) {
      await p.waitForSelector('#ok', { timeout: 9000 });
      await sleep(c.lateFor);
      await p.click('#ok');
      await sleep(400);
      const y = await until(async () => { const v = await yellow(br.ctx, await p.screenshot()); return v.n > 150 ? v : null; }, 6000, 300);
      if (!y) { ok = false; say += ', gone after the late notice'; } else say += ', still there after the late notice';
    }
    if (ok && c.then) {
      // the person answers the dialog: the place is shown by itself then
      await p.click('#' + c.then);
      const y = await until(async () => { const q = br.ctx.pages().find((x) => x.url().startsWith(w.base + (c.at || path))); if (!q) return null; const v = await yellow(br.ctx, await q.screenshot()); return v.n > 150 ? v : null; }, 9000, 300);
      if (!y) { ok = false; say += ', not shown after the dialog was closed'; } else say += ', shown after the dialog was closed';
    }
    if (!ok && out && p) await p.screenshot({ path: `${out}/show${i}.png` }).catch(() => {});
    check(`show: ${c.name}`, ok, say);
    if (p) await p.close().catch(() => {});
    delete w.routes[path];
  }
  // the time after the answer
  const after = async (name, body, f) => {
    if (only && !name.includes(only)) return;
    w.routes['/after'] = page('After', filler(40) + '<p id="target">' + cases[0].quote + '</p>' + filler(40) + body);
    const r = await b.ask('show', { url: w.base + '/after', quote: cases[0].quote, wait: 15 });
    const p = br.ctx.pages().find((x) => x.url().endsWith('/after'));
    const [ok, say] = await f(p, r);
    check('show: ' + name, ok, say); await p.close();
  };
  await after('the person scrolls under a notice: the page is not pulled back', '<div style="position:fixed;inset:0;background:#fff;z-index:9">Dear readers</div>', async (p, r) => {
    const had = await p.evaluate(() => scrollY); await p.mouse.move(600, 400); await p.mouse.wheel(0, 700); await sleep(1500);
    const by = await p.evaluate(() => scrollY) - had; return [r.how === 'blocked' && by > 600, `${r.how}, scrolled by ${by}`];
  });
  await after('the passage is taken away: the mark lets go after its time', '<script>setTimeout(()=>{target.textContent="Something else"},3500)</script>', async (p, r) => {
    const watched = () => br.sw.evaluate(async () => { const [t] = await chrome.tabs.query({ active: true }); return (await chrome.scripting.executeScript({ target: { tabId: t.id }, func: () => globalThis.brepperShow.marked() }))[0].result; });
    await sleep(3000); const first = await watched(); await sleep(20000); const then = await watched(); return [r.how === 'exact' && first && !then, `${r.how}, ${first}, 23 s later ${then}`];
  });
}
