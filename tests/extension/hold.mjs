// The tab of a task: it stays the task's own while the person looks at another one, and everything goes on in it
// though nobody sees it. A browser of its own, without Playwright: that one makes every page believe it is in
// front, and what is to be seen here is what the browser does to a page that is not.
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { brepper, chromeFile, copyExtension, freePort, pages, sleep, until } from './lib.mjs';
import { page } from './show-pages.mjs';

export const own = true;

async function browser(dir) {
  const profile = mkdtempSync(join(tmpdir(), 'brepper-hold-')), port = await freePort();
  const p = spawn(chromeFile(), ['--headless=new', '--no-first-run', '--no-default-browser-check', `--user-data-dir=${profile}`, `--disable-extensions-except=${dir}`, `--load-extension=${dir}`,
    '--disable-features=DisableLoadExtensionCommandLineSwitch,HttpsUpgrades', `--remote-debugging-port=${port}`, '--window-size=1280,900', '--mute-audio', 'about:blank'], { stdio: 'ignore' });
  const list = async () => (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).filter((t) => t.type === 'page');
  const send = (url, method, params) => new Promise((resolve, reject) => {
    const s = new WebSocket(url), late = setTimeout(() => { s.close(); reject(new Error(method + ' did not answer')); }, 8000);
    s.onopen = () => s.send(JSON.stringify({ id: 1, method, params }));
    s.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id !== 1) return; clearTimeout(late); s.close(); if (d.error) reject(new Error(d.error.message)); else resolve(d.result); };
    s.onerror = () => { clearTimeout(late); reject(new Error('no line to the page')); };
  });
  return {
    list,
    // something is asked of the page whose address ends so; it does not come to the front by it
    js: async (path, expression) => {
      const t = (await list()).find((x) => x.url.endsWith(path));
      if (!t) throw new Error('no page ' + path);
      const r = await send(t.webSocketDebuggerUrl, 'Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception.description);
      return r.result.value;
    },
    // the person opens a tab, or goes to one
    person: async (url) => { await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(url)}`, { method: 'PUT' }); await sleep(400); },
    goTo: async (path) => { const t = (await list()).find((x) => x.url.endsWith(path)); await fetch(`http://127.0.0.1:${port}/json/activate/${t.id}`); await sleep(300); },
    close: async () => { p.kill(); await sleep(500); rmSync(profile, { recursive: true, force: true, maxRetries: 8, retryDelay: 250 }); },
  };
}

const WORK = page('Work', `<h1>Work</h1><button id="b" onclick="n.textContent=+n.textContent+1">Count</button> <span id="n">0</span>
<label>Name <input id="name"></label><button id="late" onclick="setTimeout(()=>{out.textContent='came later'},300)">Later</button>
<button id="ask" onclick="dlg.classList.add('on')">Ask</button><p id="out"></p>
<style>#dlg{opacity:0;visibility:hidden;transition:opacity .3s,visibility .3s;border:1px solid;padding:20px}#dlg.on{opacity:1;visibility:visible}</style>
<div id="dlg" role="dialog"><p>Really go on?</p><button onclick="out.textContent='yes said'">Yes, go on</button></div>
<p><a id="new" href="/second" target="_blank">Second page</a> <a href="/next">Next page</a></p>
<input id="look" aria-label="Look up" onfocus="this.dataset.focus=1"><div id="rows"></div>
<script>const more=()=>{for(let i=0;i<40;i++){const p=document.createElement('p');p.textContent='Row '+rows.children.length;rows.append(p)}};more();
document.addEventListener('scroll',()=>{if(innerHeight+scrollY>document.body.scrollHeight-300)more()})</script>`);
const SECOND = page('Second', '<h1>Second</h1><button onclick="document.title=\'done\'">Finish</button>');
const OTHER = page('Other', '<h1>Other</h1><button onclick="document.body.dataset.hit=1">Count</button><label>Name <input id="name" oninput="document.body.dataset.hit=2"></label>');

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('hold: ' + name, ok, say); };
  const b = await brepper({ settings: { recall: false } }), e = copyExtension(b.port, await freePort());
  const w = await pages({ '/favicon.ico': { status: 204 }, '/work': WORK, '/next': page('Next', '<h1>Next</h1><button>Go on</button>'), '/second': SECOND, '/other': OTHER });
  const br = await browser(e.dir);
  const rest = { react: 450, quiet: 90, most: 1600 };
  let hold = '', q = {};
  const tree = async (more = q) => { const r = await b.call('tree', more); return { ...JSON.parse(r.tree), place: r.place }; };
  const at = (t, name) => t.controls.find((c) => c.name.includes(name));
  const click = async (name) => { const c = at(await tree(), name); return b.ask('click', { ...q, number: c.id, name: c.name, rest }); };
  const front = async () => ((await b.call('tabs')).tabs.find((t) => t.active) || {}).url || '';
  const untouched = async () => !(await br.js('/other', 'document.body.dataset.hit||""'));
  try {
    await b.wait();
    await b.call('open', { url: w.base + '/work' });
    let r = await b.call('hold');
    hold = r.hold; q = { hold };
    is('pins the tab in front, and says where it is', !!hold && r.title === 'Work' && r.active === true, JSON.stringify(r));
    r = await click('Count');
    is('in front it goes as ever', (await br.js('/work', 'n.textContent')) === '1', JSON.stringify(r));

    await br.person(w.base + '/other');
    is('the page is one nobody sees', (await br.js('/work', 'document.hidden')) === true && (await front()).endsWith('/other'), await front());
    let t = await tree();
    is('tree: the task has its own page, and hears that nobody sees it', t.title === 'Work' && t.place.active === false && t.place.front === false, JSON.stringify(t.place));
    is('everybody else has the page in front', (await tree({})).title === 'Other');
    r = await click('Count');
    is('click', (await br.js('/work', 'n.textContent')) === '2' && r.changed === true, JSON.stringify(r));
    const f = at(await tree(), 'Name');
    r = await b.ask('type', { ...q, number: f.id, name: f.name, text: 'Ada', rest });
    is('type', (await br.js('/work', 'document.getElementById("name").value')) === 'Ada', JSON.stringify(r));
    r = await click('Later');
    is('what the page puts off for a moment is waited for', (await br.js('/work', 'out.textContent')) === 'came later' && r.changed === true, JSON.stringify(r));
    r = await click('Ask'); t = await tree();
    is('a dialog that fades in is there', !!at(t, 'Yes, go on'), t.controls.map((c) => c.name).join(' | '));
    if (at(t, 'Yes, go on')) { r = await click('Yes, go on'); is('and can be answered', (await br.js('/work', 'out.textContent')) === 'yes said', JSON.stringify(r)); }
    const l = at(await tree(), 'Look up');
    await b.ask('type', { ...q, number: l.id, name: l.name, text: 'x', rest });
    is('a field hears that it has the cursor', (await br.js('/work', 'look.dataset.focus')) === '1');
    r = await b.ask('scroll', { ...q, to: 'bottom', rest });
    is('scroll: a list that goes on below does so', Number(await br.js('/work', 'rows.children.length')) > 40 && r.below > 300, JSON.stringify(r));
    await b.ask('scroll', { ...q, to: 'top', rest });
    is('text', (await b.call('text', { ...q, max: 5000 })).text.includes('yes said'));
    is('the page of the person was not touched, and it is still in front', await untouched() && (await front()).endsWith('/other'));

    r = await click('Next page');
    is('a page that leads on in the same tab', (await tree()).title === 'Next', JSON.stringify(r));
    r = await b.ask('back', q); is('back', (await tree()).title === 'Work', JSON.stringify(r));
    r = await click('Second page');
    t = await tree();
    is('a link into a new tab: the task goes on there', t.title === 'Second' && t.place.active === false, JSON.stringify([r, t.place]));
    is('and the person stays where they are', (await front()).endsWith('/other') && await untouched());

    r = await b.call('open', { ...q, url: w.base + '/next', reuse: false });
    t = await tree();
    is('open: a tab beside, not in front', t.title === 'Next' && t.place.active === false && (await front()).endsWith('/other'), JSON.stringify(t.place));
    await b.call('activate', { ...q, behind: false });
    is('to the front when it is asked for', (await front()).endsWith('/next') && (await b.call('held', q)).active === true, await front());
    r = await b.call('open', { ...q, url: w.base + '/second?front', behind: 'tab' });
    is('"in the background": the tab in front stays although the task had it', (await front()).endsWith('/next') && (await tree()).url.endsWith('?front'), await front());

    // how fast: the same steps in a page that is seen and in one that is not
    const pace = async () => { const t0 = Date.now(); for (let i = 0; i < 8; i++) await click('Count'); return 8000 / (Date.now() - t0); };
    await br.goTo('/other'); r = await b.call('hold', {}); q = { hold: r.hold };
    const seen = await pace();
    await b.call('open', { url: w.base + '/work?speed' }); r = await b.call('hold'); q = { hold: r.hold };
    await br.goTo('/other');
    const unseen = await pace();
    is('steps in a hidden tab, not far behind', unseen > 0.7, `${seen.toFixed(1)} a second in front, ${unseen.toFixed(1)} hidden`);
    await br.js('/other', 'delete document.body.dataset.hit');

    r = await b.call('hold', { none: true });
    is('a task that has no page yet', r.hold && r.tab === undefined && /No page/.test((await b.ask('tree', { hold: r.hold })).error || ''), JSON.stringify(r));
    r = await b.ask('open', { hold: r.hold, url: w.base + '/second?later', behind: 'window' });
    is('gets one beside the page of the person', !r.error && (await front()).endsWith('/other'), JSON.stringify(r));

    const tab = (await b.call('held', q)).tab;
    await b.call('close', { tab });
    const e1 = (await b.ask('click', { ...q, number: 1, name: 'Count' })).error, e2 = (await b.ask('scroll', q)).error;
    is('closed: an error, never the page in front', /closed/.test(e1 || '') && /closed/.test(e2 || '') && await untouched(), `${e1} ${e2}`);
    await b.call('let_go', { hold });
    is('let go: the same', /no longer held/.test((await b.ask('tree', { hold })).error || '') && /no longer held/.test((await b.ask('open', { hold, url: w.base + '/next' })).error || ''));
  } finally { await br.close(); await b.close(); await w.close(); e.remove(); }
}
