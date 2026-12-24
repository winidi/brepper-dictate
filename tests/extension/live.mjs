#!/usr/bin/env node
// "Show me the place" on pages of the real web: a first browser reads each page along (the capture itself
// says what stands there), a second one with a fresh profile is asked to show passages of it again, and a
// picture tells whether the mark can be seen. Nothing is signed in to, sent or bought; only a cookie notice
// is answered, in the throw-away profile, to see whether the place is shown after it.
//   node live.mjs read  <folder> [--sites words] [--part 1/3]   writes <folder>/passages-*.json
//   node live.mjs show  <folder> [--part 1/3] [--only words]    writes <folder>/result-*.json and pictures
//   node live.mjs sum   <folder>
// The network and the sites change: this is a measurement, not a test that must be green.
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { brepper, copyExtension, freePort, launch, sleep, until } from './lib.mjs';
import { yellow } from './pixels.mjs';

// [kind, address, a link to follow from there (the first one that fits)]
const SITES = [
  ['news', 'https://www.tagesschau.de/', /tagesschau\.de\/(inland|ausland|wirtschaft|wissen)\/.+-\d+\.html/],
  ['news', 'https://www.spiegel.de/', /spiegel\.de\/.+-a-[0-9a-f-]{20,}/],
  ['news', 'https://www.heise.de/', /heise\.de\/news\/.+\.html/],
  ['news', 'https://www.zeit.de/index', /zeit\.de\/\w+\/20\d\d-\d\d\/[\w-]+/],
  ['news', 'https://www.dw.com/de/themen/s-9077', /dw\.com\/de\/.+\/a-\d+/],
  ['news', 'https://www.bbc.com/news', /bbc\.com\/news\/articles\/\w+/],
  ['news', 'https://www.theguardian.com/international', /theguardian\.com\/.+\/20\d\d\/\w{3}\/\d\d\/.+/],
  ['news', 'https://apnews.com/', /apnews\.com\/article\/.+/],
  ['news', 'https://netzpolitik.org/', /netzpolitik\.org\/20\d\d\/.+/],
  ['wiki', 'https://de.wikipedia.org/wiki/Leuchtturm'],
  ['wiki', 'https://en.wikipedia.org/wiki/Lighthouse'],
  ['wiki', 'https://en.wikipedia.org/wiki/Byzantine_Empire'],
  ['wiki', 'https://wiki.archlinux.org/title/Systemd'],
  ['wiki', 'https://minecraft.wiki/w/Redstone_Dust'],
  ['wiki', 'https://starwars.fandom.com/wiki/Lighthouse'],
  ['wiki', 'https://de.wiktionary.org/wiki/Turm'],
  ['forum', 'https://news.ycombinator.com/', /news\.ycombinator\.com\/item\?id=\d+/],
  ['forum', 'https://news.ycombinator.com/item?id=1'],
  ['forum', 'https://lobste.rs/', /lobste\.rs\/s\/\w+\/.+/],
  ['forum', 'https://old.reddit.com/r/AskHistorians/top/?t=all', /old\.reddit\.com\/r\/AskHistorians\/comments\/.+/],
  ['forum', 'https://www.reddit.com/r/AskHistorians/top/?t=all', /reddit\.com\/r\/AskHistorians\/comments\/.+/],
  ['forum', 'https://stackoverflow.com/questions/231767/what-does-the-yield-keyword-do-in-python'],
  ['forum', 'https://superuser.com/questions/1234567'],
  ['forum', 'https://meta.discourse.org/t/discourse-new-user-guide/96331'],
  ['forum', 'https://community.home-assistant.io/top?period=yearly', /community\.home-assistant\.io\/t\/.+\/\d+/],
  ['forum', 'https://forum.ubuntuusers.de/forum/systemverwaltung/', /forum\.ubuntuusers\.de\/topic\/.+/],
  ['forum', 'https://www.gutefrage.net/', /gutefrage\.net\/frage\/.+/],
  ['forum', 'https://www.mikrocontroller.net/forum/mikrocontroller-elektronik', /mikrocontroller\.net\/topic\/\d+/],
  ['docs', 'https://developer.mozilla.org/en-US/docs/Web/CSS/position'],
  ['docs', 'https://docs.python.org/3/library/asyncio-task.html'],
  ['docs', 'https://react.dev/learn/you-might-not-need-an-effect'],
  ['docs', 'https://learn.microsoft.com/de-de/windows/wsl/install'],
  ['docs', 'https://kubernetes.io/docs/concepts/workloads/pods/'],
  ['docs', 'https://www.postgresql.org/docs/current/sql-select.html'],
  ['shop', 'https://www.thomann.de/de/yamaha_c40.htm'],
  ['shop', 'https://www.ikea.com/de/de/p/billy-buecherregal-weiss-00263850/'],
  ['shop', 'https://www.otto.de/p/', /otto\.de\/p\/.+/],
  ['shop', 'https://store.steampowered.com/app/620/Portal_2/'],
  ['shop', 'https://www.manufactum.de/', /manufactum\.de\/.+-a\d+\//],
  ['blog', 'https://simonwillison.net/', /simonwillison\.net\/20\d\d\/\w{3}\/\d+\/.+/],
  ['blog', 'https://paulgraham.com/greatwork.html'],
  ['blog', 'https://danluu.com/input-lag/'],
  ['blog', 'https://www.joelonsoftware.com/2000/04/06/things-you-should-never-do-part-i/'],
  ['blog', 'https://blog.fefe.de/'],
  ['github', 'https://github.com/microsoft/playwright'],
  ['github', 'https://github.com/python/cpython/issues/91048'],
  ['github', 'https://github.com/psf/requests/blob/main/src/requests/models.py'],
  ['github', 'https://github.com/nodejs/node/releases'],
  ['video', 'https://www.youtube.com/watch?v=aircAruvnKk'],
  ['video', 'https://www.youtube.com/watch?v=jNQXAC9IVRw'],
  ['recipe', 'https://www.chefkoch.de/rezepte/745721177147257/Lasagne.html'],
  ['recipe', 'https://www.bbcgoodfood.com/recipes/classic-lasagne'],
  ['recipe', 'https://www.seriouseats.com/the-best-slow-cooked-bolognese-sauce-recipe'],
  ['recipe', 'https://www.lecker.de/', /lecker\.de\/.+-\d+\.html/],
  ['other', 'https://arxiv.org/abs/1706.03762'],
  ['other', 'https://www.gutenberg.org/files/1342/1342-h/1342-h.htm'],
  ['other', 'https://www.gesetze-im-internet.de/bgb/__823.html'],
  ['other', 'https://www.gov.uk/browse/driving', /gov\.uk\/[a-z-]{8,}$/],
  ['other', 'https://www.nasa.gov/', /nasa\.gov\/.+\/.{20,}/],
  ['other', 'https://pypi.org/project/requests/'],
  ['other', 'https://www.npmjs.com/package/express'],
  ['other', 'https://huggingface.co/openai/whisper-large-v3'],
  ['other', 'https://mastodon.social/@Gargron'],
  ['other', 'https://www.verbraucherzentrale.de/', /verbraucherzentrale\.de\/.+-\d+$/],
  ['other', 'https://www.imdb.com/title/tt0111161/'],
  ['other', 'https://www.goodreads.com/book/show/1885.Pride_and_Prejudice'],
  ['other', 'https://www.nature.com/articles/d41586-019-03595-0'],
  ['other', 'https://www.wikihow.com/Tie-a-Tie'],
  ['other', 'https://bsky.app/profile/bsky.app'],
];

const args = process.argv.slice(2);
const take = (n) => { const i = args.indexOf(n); return i < 0 ? null : args.splice(i, 2)[1]; };
const part = (take('--part') || '1/1').split('/').map(Number), words = take('--sites'), only = take('--only');
const [what, dir] = args;
if (!dir) { console.error('node live.mjs read|show|sum <folder>'); process.exit(2); }
mkdirSync(dir, { recursive: true });
const mine = (_, i) => i % part[1] === part[0] - 1;
const save = (name, o) => writeFileSync(join(dir, name), JSON.stringify(o, null, 1));
const load = (prefix) => readdirSync(dir).filter((f) => f.startsWith(prefix) && f.endsWith('.json')).sort().flatMap((f) => JSON.parse(readFileSync(join(dir, f), 'utf8')));
const NOTICE = /^(alle ablehnen|ablehnen|nur (technisch )?(notwendige|erforderliche).*|reject( all| additional cookies)?|decline( all)?|alle akzeptieren|alles akzeptieren|akzeptieren|zustimmen|einwilligen und weiter|accept( all)?( cookies)?|i agree|agree|consent|allow all|got it|yes, i.?m happy|ok|continue)$/i;
async function answerNotice(p) {
  for (const f of p.frames()) {
    if (!/^https?:/.test(f.url())) continue;
    // (a frame that is not loaded yet never answers)
    const at = await Promise.race([sleep(3000), f.evaluateHandle((src) => {
      const re = new RegExp(src, 'i'), out = [];
      const walk = (root) => { for (const e of root.querySelectorAll('*')) { if (e.shadowRoot) walk(e.shadowRoot); if (/^(button|a)$/.test(e.localName) || e.getAttribute('role') === 'button') { const t = (e.innerText || e.getAttribute('aria-label') || '').trim(); const r = e.getBoundingClientRect(); if (re.test(t) && r.width > 20 && r.height > 10) out.push(e); } } };
      walk(document); return out[0] || null;
    }, NOTICE.source).catch(() => null)]);
    const el = at && at.asElement();
    if (el) { await el.click({ timeout: 2500 }).catch(() => el.evaluate((e) => e.click()).catch(() => {})); return true; }
  }
  return false;
}

async function start(recall) {
  const b = await brepper({ settings: { recall } });
  const e = copyExtension(b.port, await freePort());
  const br = await launch({ dir: e.dir });
  await b.wait();
  return { b, br, end: async () => { await br.close(); await b.close(); e.remove(); } };
}

if (what === 'read') {
  const { b, br, end } = await start(true);
  const out = [];
  let p = br.ctx.pages()[0];
  for (const [kind, from, follow] of SITES.filter(mine).filter((s) => !words || words.split(',').some((w) => s[1].includes(w)))) {
    const t0 = Date.now();
    // a tab of its own for each: a page that asks before it is left would hold up the next one
    const old = p;
    p = await br.ctx.newPage();
    await old.close({ runBeforeUnload: false }).catch(() => {});
    try {
      await p.goto(from, { waitUntil: 'domcontentloaded', timeout: 25000 });
      await sleep(1500);
      if (await answerNotice(p)) await sleep(1500);
      if (follow) {
        const to = await until(() => p.evaluate((src) => { const re = new RegExp(src); const a = [...document.querySelectorAll('a[href]')].find((x) => re.test(x.href) && (x.innerText || '').trim().length > 12); return a && a.href; }, follow.source), 6000, 500);
        if (!to) throw new Error('no link to follow');
        await p.goto(to, { waitUntil: 'domcontentloaded', timeout: 25000 });
        await sleep(1500);
        if (await answerNotice(p)) await sleep(1500);
      }
      await sleep(2000);
      // as a person reads: down the page for a while
      for (let i = 0; i < 5; i++) { await p.mouse.move(600, 500); await p.mouse.wheel(0, 700); await sleep(500); }
      await sleep(1500);
      const url = p.url(), path = new URL(url).pathname;
      const blocks = b.batches.filter((x) => { try { return new URL(x.session.url).pathname === path; } catch (z) { return false; } }).flatMap((x) => x.blocks.map((y) => ({ ...y, page: x.session.url, title: x.session.title })));
      const seen = new Set();
      const good = blocks.filter((x) => x.text.length >= 45 && !x.typed && /\p{L}{3}.*\s.*\p{L}{3}/u.test(x.text) && !/cookie|datenschutz|privacy|consent/i.test(x.text) && !seen.has(x.text) && seen.add(x.text));
      const long = good.filter((x) => x.text.split(/\s+/).length >= 9);
      const from2 = long.length >= 4 ? long : good;
      const chosen = [...new Set([0.12, 0.45, 0.8].map((q) => from2[Math.floor(from2.length * q)]))].filter(Boolean);
      for (const [i, x] of chosen.entries()) {
        // a whole paragraph, one sentence of it, a piece as an answer cites it
        const s = x.text.split(/(?<=[.!?])\s+/).filter((y) => y.length > 40);
        const quote = i === 0 ? x.text.slice(0, 600) : i === 1 && s.length ? s[Math.floor(s.length / 2)].slice(0, 400) : x.text.split(/\s+/).slice(0, 14).join(' ');
        const k = blocks.indexOf(x);
        out.push({ kind, url: x.page, link: x.link || '', at: x.at || '', quote, lines: blocks.slice(Math.max(0, k - 4), k + 5).filter((y) => y !== x).map((y) => y.text.slice(0, 300)), title: x.title });
      }
      console.log(`${kind} ${new URL(url).host}: ${blocks.length} blocks, ${chosen.length} passages, ${((Date.now() - t0) / 1000).toFixed(0)} s${chosen.length ? '' : ' — ' + (await p.title()).slice(0, 60)}`);
    } catch (x) { console.log(`${kind} ${from}: ${String(x.message || x).split('\n')[0].slice(0, 140)}`); }
    save(`passages-${part[0]}.json`, out);
  }
  await end(); process.exit(0);
}

// What is marked, asked of the page itself in every frame (not what the extension says it marked)
async function marksOn(p) {
  const texts = await Promise.all(p.frames().map((f) => Promise.race([sleep(1500), f.evaluate(() => {
    let t = '';
    for (let k = 0; k < 5; k++) { const h = CSS.highlights.get('brepper-spot-' + k); if (h) for (const g of h) t += ' ' + g.toString(); }
    return t.trim();
  }).catch(() => '')])));
  return texts.filter(Boolean);
}
const wordsOf = (t) => new Set(String(t).toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
const shareOf = (quote, text) => { const q = wordsOf(quote), t = wordsOf(text); return q.size ? [...q].filter((x) => t.has(x)).length / q.size : 0; };

if (what === 'show') {
  const all = load('passages-').map((x, i) => ({ ...x, n: i }));
  const { b, br, end } = await start(true);         // reading along at the same time, as in a person's browser
  const out = [];
  for (const x of all.filter((_, i) => Math.floor(i / 3) % part[1] === part[0] - 1).filter((y) => !only || y.url.includes(only))) {
    const host = new URL(x.url).host;
    const r = await b.ask('show', { url: x.url, link: x.link, at: x.at, quote: x.quote, lines: x.lines, wait: 25 }, 45000).catch((e) => ({ how: 'none', why: String(e.message) }));
    const p = br.ctx.pages().filter((q) => q !== br.ctx.__pixels).at(-1);
    await sleep(900);
    const pic = join(dir, `${String(x.n).padStart(3, '0')}-${host.replace(/[^\w.]/g, '')}.png`);
    let y = { n: 0 }, after = '';
    const shoot = async () => { await p.bringToFront().catch(() => {}); const s = await p.screenshot({ path: pic, timeout: 15000 }).catch(() => null); return s ? yellow(br.ctx, s) : { n: 0 }; };
    y = await shoot();
    if (r.how === 'blocked' || (r.how === 'exact' && y.n < 150)) {      // (or the notice came after the answer)
      const did = await answerNotice(p);
      after = did ? 'notice answered' : 'no button found';
      if (did) { await until(async () => { y = await shoot(); return y.n > 150; }, 12000, 700); after += y.n > 150 ? ', shown' : ', not shown'; }
    }
    const marks = await marksOn(p), right = marks.length === 1 ? Math.round(shareOf(x.quote, marks[0]) * 100) : 0;
    const row = { marks: marks.length, right, n: x.n, kind: x.kind, host, how: r.how, why: r.why || '', over: r.over || '', ms: r.ms || 0, marked: r.marked || 0, pixels: y.n, top: y.top, bottom: y.bottom, after, quote: x.quote.slice(0, 120), found: (r.text || '').slice(0, 160), url: x.url, link: x.link };
    out.push(row);
    console.log(`${String(x.n).padStart(3)} ${host} ${row.how}${row.why ? '/' + row.why : ''} ${row.ms} ms, ${y.n} px${after ? ' (' + after + ')' : ''}${r.how === 'exact' && right < 80 ? ` MARKS ${marks.length}, ${right} % of the words` : ''}`);
    save(`result-${part[0]}.json`, out);
    for (const q of br.ctx.pages().slice(0, -1)) if (q !== br.ctx.__pixels && q !== p) await q.close().catch(() => {});
    await p.bringToFront().catch(() => {});
  }
  await end(); process.exit(0);
}

const rows = load('result-');
if (args[2] === 'again') {              // count the pictures again
  const { br, end } = await start(false);
  for (const r of rows) { const f = readdirSync(dir).find((x) => x.startsWith(String(r.n).padStart(3, '0') + '-') && x.endsWith('.png')); if (f) r.pixels = (await yellow(br.ctx, join(dir, f))).n; }
  await end();
}
const by = (f) => { const m = {}; for (const r of rows) (m[f(r)] = m[f(r)] || []).push(r); return m; };
console.log(`${rows.length} passages on ${new Set(rows.map((r) => r.host)).size} sites`);
for (const [k, v] of Object.entries(by((r) => r.how + (r.why ? '/' + r.why : '') + (r.after ? ' (' + r.after + ')' : '') + (r.how === 'exact' && r.pixels < 150 ? ' BUT NOT SEEN' : '')))) console.log(`${String(v.length).padStart(4)}  ${k}: ${[...new Set(v.map((r) => r.host.replace(/^www\./, '') + '#' + r.n))].slice(0, 12).join(', ')}`);
const ms = rows.filter((r) => r.how === 'exact').map((r) => r.marked || r.ms).sort((a, b) => a - b);
console.log(`time until the mark is there, of the exact ones: median ${ms[ms.length >> 1]} ms, nine of ten under ${ms[Math.floor(ms.length * 0.9)]} ms, longest ${ms.at(-1)} ms`);
