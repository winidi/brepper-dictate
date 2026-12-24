// Passwords, codes and card numbers: nothing of them is passed on, also when the page repeats them, late, in
// parts, or out of a frame of another site; and what is no secret still is. Default settings, except where said.
import { brepper, copyExtension, freePort, launch, pages, sleep, until } from './lib.mjs';
import { page } from './show-pages.mjs';
export const own = true;

const field = (label, more = '') => `<label for="f">${label}</label><input id="f" ${more}><p id="o"></p>`;
const repeat = (as = 'f.value') => `<script>f.addEventListener('input',()=>{o.textContent=${as}})</script>`;
const CARD = '4111 1111 1111 1111';
// name, the page, what is typed, what must not get out ('' where it must)
const cases = [
  ['a password the page repeats', field('Password', 'type="password"') + repeat(), 'Sesame77', /Ses|sam|77/],
  ['a short password', field('Password', 'type="password"') + repeat(), 'xy!7', /xy|y!/],
  ['a password repeated late, in a sentence', field('Password', 'type="password"') + `<script>f.addEventListener('input',()=>{const v=f.value;setTimeout(()=>{o.textContent='Your password '+v+' is weak and has to be longer.'},400)})</script>`, 'Sesame77', /Ses|sam|77/, 250],
  ['a password out of a frame of another site', '<p id="o"></p><iframe src="OTHER/inner" width="400" height="80"></iframe><script>onmessage=(m)=>{o.textContent=m.data}</script>', 'Sesame77', /Ses|sam|77/, 250],
  ['a field that is only masked', field('Your word', 'style="-webkit-text-security:disc"') + repeat(), 'Sesame77', /Ses|sam|77/],
  ['a one-time code', field('SMS-Code', 'name="otp" inputmode="numeric"') + repeat(), '482913', /4829|2913/],
  ['a code by its autocomplete', field('Please enter', 'autocomplete="one-time-code"') + repeat(), '482913', /4829|2913/],
  ['a code in six boxes', [0, 1, 2, 3, 4, 5].map((i) => `<input class="b" ${i ? '' : 'id="f"'} aria-label="Digit ${i + 1}" maxlength="1" size="1">`).join('') + `<p id="o"></p><script>const B=[...document.querySelectorAll('.b')];B.forEach((x,i)=>x.addEventListener('input',()=>{if(B[i+1])B[i+1].focus();o.textContent=B.map((y)=>y.value).join('')}))</script>`, '482913', /4829|2913/],
  ['a card number in a field that does not say so', field('Karte', 'name="x1"') + repeat(`'You pay with '+f.value+' today, thank you'`), CARD, /4111|1111/],
  ['a postcode', field('Postcode', 'name="zip"'), '48143', '48143'],
  ['a note', field('Card note', 'name="note"'), 'greetings from the harbour', 'greetings from the harbour'],
  ['a long number that is no card', field('Order', 'name="order"'), '4111 1111 1111 1112', '4111 1111 1111 1112'],
];

export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('secrets: ' + name, ok, say); };
  const port = await freePort(), e = copyExtension(port, await freePort());
  const w = await pages({ '/favicon.ico': { status: 204 },
    '/inner': page('Inner', `<input type="password" id="f"><script>f.addEventListener('input',()=>parent.postMessage(f.value,'*'))</script>`),
    '/writes': page('Inner', `<textarea id="f"></textarea><script>f.addEventListener('input',()=>parent.postMessage(f.value,'*'))</script>`),
    '/draft': () => page('Draft', `<h1>Marker</h1><p id="o"></p><iframe src="${w.other}/writes" width="400" height="80"></iframe><script>onmessage=(m)=>{o.textContent='Draft: '+m.data}</script>`),
    '*': (u) => { const c = cases[+u.pathname.slice(1)]; return c ? page('Case', '<h1>Marker</h1>' + c[1].replace('OTHER', w.other) + '<button>Go on</button>') : null; } });
  const b = await brepper({ port, settings: { recall: true, paused: false, typed: true, secretPages: true } });
  const br = await launch({ dir: e.dir }); await b.wait(); await sleep(300);
  const p = br.ctx.pages()[0];
  const open = async (path) => { b.batches.length = 0; await p.goto(w.base + path); await until(() => b.blocks().some((x) => x.text === 'Marker'), 8000); };
  const said = () => b.blocks().filter((x) => x.text !== 'Marker').map((x) => x.text);
  for (const [i, [name, html, text, out, delay = 40]] of cases.entries()) {
    if (only && !name.includes(only)) continue;
    await open('/' + i);
    const f = html.includes('<iframe') ? p.frames()[1] : p;
    await f.click('#f'); await p.keyboard.type(text, { delay }); await sleep(1800);         // while the cursor is still in it
    await p.click('button'); await sleep(2500);
    const all = JSON.stringify(b.batches);
    is(name + (typeof out === 'string' ? ': is read' : ''), typeof out === 'string' ? all.includes(out) : !out.test(said().join('\n')) && !all.includes(text), JSON.stringify(said()).slice(0, 200));
  }
  // nobody typed it here: it stood in the field when Recall was switched on, or the page put it there
  w.routes['/stood'] = page('Stood', '<h1>Marker</h1><input type="password" id="f"><p id="o"></p><button>Go on</button><script>f.oninput=()=>{o.textContent="You typed "+f.value}</script>');
  w.routes['/makes'] = page('Makes', '<h1>Marker</h1><input type="password" id="f"><p id="o"></p><button onclick="f.value=\'Sesame77\';o.textContent=\'We propose \'+f.value">Go on</button>');
  if (!only || 'a password that stood there before Recall was switched on'.includes(only)) {
    await b.call('settings', { recall: false }); b.batches.length = 0; await p.goto(w.base + '/stood'); await p.click('#f'); await p.keyboard.type('Sesame77'); await p.click('button');
    await b.call('settings', { recall: true }); const read = await until(() => b.blocks().some((x) => x.text === 'Marker'), 8000); await sleep(2500);
    is('a password that stood there before Recall was switched on', read && !JSON.stringify(b.batches).includes('Sesame77'), JSON.stringify(said()));
  }
  if (!only || 'a password the page proposes'.includes(only)) {
    await open('/makes'); await p.click('button'); await sleep(3000);
    is('a password the page proposes', !JSON.stringify(b.batches).includes('Sesame77'), JSON.stringify(said()));
  }
  // typed text is not wanted, the page repeats what is written in a frame of another site, and the background
  // stands still meanwhile: the keys and the repeated text reach it at once
  const name = 'typed: false: what a frame repeats while the background stands still';
  if (!only || name.includes(only)) {
    await b.call('settings', { recall: true, typed: false, secretPages: true }); await sleep(300);
    const got = [];
    for (const [ms, delay] of [[1000, 60], [1600, 60], [2000, 100], [1400, 140]]) {
      await open('/draft'); await sleep(1000); await p.frames()[1].click('#f');
      const still = br.sw.evaluate((n) => { const end = Date.now() + n; while (Date.now() < end); }, ms);
      await p.keyboard.type('Quarterly numbers', { delay }); await still; await sleep(4000);
      got.push(...said().filter((x) => /Draft/.test(x)));
    }
    is(name, got.length === 0, JSON.stringify(got));
  }
  await br.close(); await b.close(); await w.close(); e.remove();
}
