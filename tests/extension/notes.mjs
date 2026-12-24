// Notes on pages (where the person is, the sign, a note typed in the small window), reading time, PDF files,
// crossed-out text.
import { brepper, copyExtension, freePort, launch, pages, sleep, until } from './lib.mjs';
import { page } from './show-pages.mjs';
export const own = true;

function pdf(words) {
  const body = `BT /F1 18 Tf 60 700 Td (${words}) Tj ET`;
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${body.length} >>\nstream\n${body}\nendstream`, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
  let out = '%PDF-1.4\n'; const at = [];
  objects.forEach((o, i) => { at.push(out.length); out += `${i + 1} 0 obj\n${o}\nendobj\n`; });
  const x = out.length;
  out += `xref\n0 6\n0000000000 65535 f \n${at.map((n) => String(n).padStart(10, '0') + ' 00000 n \n').join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${x}\n%%EOF\n`;
  return Buffer.from(out, 'latin1');
}
const tale = (n) => `Paragraph ${n} tells of the harbour, of the boats that come in at night and of the people who wait for them there.`;

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('notes: ' + name, ok, say); };
  const port = await freePort(), doIt = await freePort();
  const e = copyExtension(port, doIt);
  const long = `<nav><a href="/x">Home and all the other parts of this site you may go to</a></nav><h1>The harbour</h1>${Array.from({ length: 40 }, (_, i) => `${i % 10 === 0 ? `<h2>Part ${i / 10 + 1}</h2>` : ''}<p id="p${i}">${tale(i)}</p>`).join('')}`;
  const w = await pages({ '/favicon.ico': { status: 204 }, '/long': page('The harbour', long), '/other': page('Other', '<h1>Other</h1><p>Nothing about boats here, only a few words on trains and their stations.</p>'),
    '/shop': page('Shop', `<style>.old{text-decoration:line-through} .was,.is{position:relative} .was::before{content:'';position:absolute;left:0;top:50%;width:100%;border-top:1px solid} .is::after{content:'';position:absolute;left:0;bottom:0;width:100%;height:2px;background:red}</style><h1>Kettles</h1>
      <div><h3>Kettle One</h3><p>Now 39,99 € instead of <s>59,99 €</s></p></div>
      <div><h3>Kettle Two</h3><p class="old"><span>79,</span><span>99 €</span></p><p>49,99 €</p></div>
      <div><h3>Kettle Three</h3><p>79,99 €</p></div>
      <div><h3>Kettle Four</h3><p>€<span class="is">21,<sup>00</sup></span> <span class="was">€<span>28,<sup>00</sup></span></span></p></div>
      <ul><li><del>Buy milk</del></li><li>Buy bread</li></ul>`),
    '/deals': page('Deals', `<h1>Deals</h1>${Array.from({ length: 30 }, (_, i) => `<div><h3>Thing number ${i}</h3><p class="clock"></p><p>${tale(i)}</p></div>`).join('')}
      <script>const end = Date.now() + 2 * 86400000 + 6 * 3600000; const say = () => document.querySelectorAll('.clock').forEach((c, i) => { const s = Math.round((end + i * 60000 - Date.now()) / 1000) % 86400;
        c.textContent = '2 days, ' + [s / 3600, s / 60 % 60, s % 60].map((n) => String(Math.floor(n)).padStart(2, '0')).join(':'); }); say(); setInterval(say, 1000);</script>`),
    '/rows': page('Rows', `<h1>Spoken</h1><div id="rows" style="position:sticky;top:0">${Array.from({ length: 6 }, () => '<div><span class="t"></span><p class="w"></p></div>').join('')}</div><div style="height:9000px"></div>
      <script>let at = 0; const fill = () => [...document.querySelectorAll('#rows > div')].forEach((d, i) => { const n = at + i; d.querySelector('.t').textContent = '1:' + String(Math.floor(n * 7 / 60)).padStart(2, '0') + ':' + String(n * 7 % 60).padStart(2, '0');
        d.querySelector('.w').textContent = 'What is said at line ' + n + ' about the harbour'; }); fill(); addEventListener('wheel', () => { if (at < 30) { at++; fill(); } });</script>`),
    '/paper.pdf': { status: 200, headers: { 'content-type': 'application/pdf' }, body: pdf('The harbour rules in one page') } });
  const b = await brepper({ port, settings: { recall: true, paused: false } });
  const br = await launch({ dir: e.dir });
  await b.wait();
  const p = br.ctx.pages()[0];
  await sleep(500);

  // ---- crossed out
  await p.goto(w.base + '/shop');
  await until(() => b.blocks().some((x) => x.text === 'Buy bread'), 6000); await sleep(1500);
  const of = (t) => b.blocks().filter((x) => x.text === t).map((x) => (x.struck || []).join('|')).sort();
  is('a crossed-out price in a line is named', of('Now 39,99 € instead of 59,99 €')[0] === '59,99 €', JSON.stringify(b.blocks().map((x) => [x.text, x.struck])));
  is('one of several parts is named as a whole, and is not the same text as the price beside it', of('79,99 €').join() === ',79,99 €', of('79,99 €').join(';'));
  is('what holds is not named', of('49,99 €').join() === '' && of('Buy bread').join() === '' && of('Buy milk').join() === 'Buy milk');

  const drawn = b.blocks().find((x) => /28,/.test(x.text)) || {};
  is('a line that the shop draws across the old price counts too, an underline does not', (drawn.struck || []).join('|').replace(/\s/g, '') === '28,00', JSON.stringify([drawn.text, drawn.struck]));

  // ---- clocks
  await p.goto(w.base + '/deals'); await until(() => b.blocks().some((x) => x.text === 'Thing number 0'), 6000);
  for (let i = 0; i < 24; i++) { await p.mouse.wheel(0, 90); await sleep(400); }
  await sleep(1500);
  const clocks = [...new Set(b.blocks().filter((x) => /days, /.test(x.text)).map((x) => x.id))];
  is('a shop’s countdown is no text a second, also while somebody scrolls', clocks.length >= 30 && clocks.length <= 66, `${clocks.length} records of 30 clocks in 11 s`);
  await p.goto(w.base + '/rows'); await until(() => b.blocks().some((x) => /line 0 /.test(x.text)), 6000);
  for (let i = 0; i < 30; i++) { await p.mouse.wheel(0, 40); await sleep(450); }
  await sleep(2500);
  const times = new Set(b.blocks().filter((x) => /^1:\d\d:\d\d$/.test(x.text)).map((x) => x.text));
  is('but the times of rows that are used again are all kept', times.size >= 34, `${times.size} of 36`);

  // ---- where the person is
  await p.goto(w.base + '/long'); await sleep(800);
  await p.evaluate(() => document.getElementById('p25').scrollIntoView({ block: 'center' })); await sleep(300);
  let r = await b.call('place');
  is('the place: the page and the heading above', r.url === w.base + '/long' && r.title === 'The harbour' && r.heading === 'Part 3' && r.front === true, JSON.stringify(r).slice(0, 300));
  is('the place: a passage near the middle, with its neighbours', /^Paragraph 2[3-6] /.test(r.quote) && !r.marked && r.lines.length > 3 && r.lines.every((x) => !x.includes('Home and')), JSON.stringify([r.quote, r.lines]).slice(0, 300));
  await p.evaluate(() => { const n = document.getElementById('p27').firstChild, s = getSelection(); s.setBaseAndExtent(n, 0, n, 40); });
  r = await b.call('place');
  is('the place: what is marked comes first', r.marked === true && r.quote === tale(27).slice(0, 40).trim(), JSON.stringify(r).slice(0, 200));
  await b.call('settings', { recall: true, blocklist: ['localhost'] });
  await p.goto(w.other + '/long'); await sleep(500);
  r = await b.call('place');
  is('the place: a page that is never read is not named', r.closed === true && !r.url && !r.quote && !r.title, JSON.stringify(r));

  // ---- the sign
  await b.call('settings', { recall: true, blocklist: [], notes: { [w.base + '/long?utm_source=x']: 2 } });
  await p.goto(w.base + '/other'); await sleep(900);
  const sign = async () => { const s = br.ctx.serviceWorkers().at(-1); return s.evaluate(async () => { const [t] = await chrome.tabs.query({ active: true }); const r = await chrome.scripting.executeScript({ target: { tabId: t.id }, func: () => (globalThis.brepperNotes ? globalThis.brepperNotes.look() : null) }); return r[0].result; }); };
  is('no sign on a page without notes', !(await sign())?.shown);
  await p.goto(w.base + '/long');
  is('a sign on a page that has some', await until(async () => (await sign())?.shown, 4000));
  const seen = await p.evaluate(() => [...document.documentElement.children].filter((x) => x.localName === 'div').map((x) => [x.shadowRoot, x.outerHTML, x.getAttributeNames().length]));
  is('the page sees an empty element, not what is in it', seen.length === 1 && seen[0][0] === null && seen[0][1] === '<div></div>', JSON.stringify(seen));
  await p.mouse.click(1272, 900 * 0.34 + 15);
  const want = await until(() => b.heard.find((x) => x.want === 'notes'), 3000);
  is('a click asks Brepper for the notes of this page', want && want.url === w.base + '/long', JSON.stringify(want));
  await b.call('answer', { ask: want.ask, notes: [{ id: 7, text: 'Ask about the night boats', when: 'yesterday, 14:20' }] });
  await sleep(300);
  await p.mouse.click(1100, 900 * 0.34 + 20);
  const go = await until(() => b.heard.find((x) => x.want === 'show'), 3000);
  is('a click on a note asks for its place', go && go.note === 7, JSON.stringify(go));
  await sleep(2500);
  is('the sign is not read as a text of the page', !JSON.stringify(b.batches).includes('night boats'));
  await b.call('settings', { recall: true, notes: false }); await sleep(600);
  is('switched off: the sign goes', !(await sign())?.shown);

  // ---- typed in the small window
  const small = await br.ctx.newPage();
  await small.goto(`chrome-extension://${br.sw.url().split('/')[2]}/options.html`); await sleep(300);
  const sent = br.ctx.serviceWorkers().at(-1).evaluate(() => 1);
  await sent;
  await p.bringToFront(); await sleep(200);
  small.evaluate(() => { document.getElementById('note').hidden = false; document.getElementById('note-text').value = 'A thought by hand'; document.getElementById('note').requestSubmit(); });
  const add = await until(() => b.heard.find((x) => x.want === 'add'), 5000);
  is('a note typed in the small window comes with its place', add && add.text === 'A thought by hand' && add.place.url === w.base + '/long' && add.place.quote.length > 20, JSON.stringify(add).slice(0, 300));
  await b.call('answer', { ask: add.ask, ok: true });
  is('and the window says that it is kept', await until(() => small.evaluate(() => document.getElementById('note-text').value === '' && document.getElementById('note-said').textContent.length > 3), 3000));
  await small.close();

  // ---- reading time
  const before = b.batches.length;
  for (let i = 0; i < 9; i++) { await p.mouse.move(300 + i, 300); await sleep(1000); }
  await p.goto(w.base + '/other');
  const time = () => b.batches.slice(before).filter((x) => x.read && x.session.url.endsWith('/long')).reduce((n, x) => n + x.read[0].ms, 0);
  is('the seconds a page was looked at are told', await until(() => time() > 6000, 5000) && time() < 30000, String(time()));

  // ---- a PDF
  await p.goto(w.base + '/paper.pdf').catch(() => {});
  const file = await until(() => b.heard.find((x) => x.want === 'pdf'), 26000);
  is('a PDF that is read is named, once', file && file.url === w.base + '/paper.pdf' && /^s-/.test(file.sid), JSON.stringify(file || b.heard.slice(-3)));
  if (file) {
    r = await b.ask('pdf');
    is('and can be fetched', r.pdf && Buffer.from(r.pdf, 'base64').toString('latin1').includes('harbour rules'), JSON.stringify(r).slice(0, 120));
    await b.call('answer', { ask: file.ask, ok: true }); await sleep(4500);
    is('once is enough', b.heard.filter((x) => x.want === 'pdf').length === 1);
  }
  await br.close(); await b.close(); await w.close(); e.remove();
}
