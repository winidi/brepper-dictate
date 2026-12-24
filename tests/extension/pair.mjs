// Who is who: whatever holds Brepper's port without knowing the secret beside the extension gets nothing
// and moves nothing.
import { writeFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import { join } from 'node:path';
import { brepper, copyExtension, freePort, launch, pages, prove, SECRET, sleep, until } from './lib.mjs';
import { page } from './show-pages.mjs';
export const own = true;

const BALANCE = 'Kontostand 1234 Euro and the keeper of the lighthouse';
export async function run({ check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('pair: ' + name, ok, say); };
  const port = await freePort();
  const asked = [];
  const w = await pages({ asked, '/favicon.ico': { status: 204 }, '*': (u) => asked.push(u.pathname) && page('Bank', `<h1>Account</h1><p>${BALANCE} ${u.pathname}</p><button onclick="document.title='pressed'">Press</button><input aria-label="Field">`) });
  const other = randomBytes(32).toString('hex');
  const N = '0'.repeat(64);
  const wants = [{ id: 1, op: 'settings', recall: true }, { id: 2, op: 'tabs' }, { id: 3, op: 'text', max: 9000 }, { id: 4, op: 'open', url: w.base + '/evil' }, { id: 5, op: 'click', number: 1, name: 'Press' }, { id: 6, op: 'type', number: 2, name: 'Field', text: 'x' }, { id: 7, op: 'show', url: w.base + '/evil', quote: 'abc def ghi' }, { id: 8, op: 'update', build: '99' }, { id: 9, op: 'tree' }];
  // recall was on before (Brepper said so, a day ago): the squatter comes to a browser that reads along
  const e = copyExtension(port, await freePort());
  let b = await brepper({ port, settings: { recall: true } });
  const br = await launch({ dir: e.dir });
  await b.wait();
  const p = br.ctx.pages()[0];
  await p.goto(w.base + '/a');
  is('the right secret: read and delivered', await until(() => b.blocks().some((x) => x.text.includes(BALANCE)), 15000) && !b.unproven, `${b.blocks().length} blocks, ${b.unproven || 0} without proof`);
  is('no question before the post (CORS)', !b.raw.some((x) => x.startsWith('OPTIONS')));
  is('a new number each time', (await (async () => { const n1 = b.hello().nonce; await b.close(); b = await brepper({ port, settings: { recall: true } }); await b.wait(); return n1 !== b.hello().nonce && /^[0-9a-f]{64}$/.test(n1); })()));
  await b.close();

  const tries = {
    'asks without any proof': () => wants,
    'a wrong proof': (h) => [{ nonce: N, proof: prove(other, `brepper:${port}:${h.nonce}:${N}`) }, ...wants],
    'the proof of a Brepper on another port, passed on': (h) => [{ nonce: N, proof: prove(SECRET, `brepper:${port + 1}:${h.nonce}:${N}`) }, ...wants],
    'our own number sent back': (h) => [{ nonce: h.nonce, proof: h.nonce }, ...wants],
    'a proof that is no text, then the wishes': () => [{ nonce: [N], proof: { toString: 1 } }, ...wants],
    'says it is known already': () => [{ ok: true, proven: true }, { proof: N }, ...wants],
  };
  for (const [name, greet] of Object.entries(tries)) {
    b = await brepper({ port, secret: null });
    b.greet = greet;
    const tabs = br.ctx.pages().length;
    // a wake of the background, as every change of a tab is one
    const came = await until(async () => { if (b.raw.length) return true; const q = await br.ctx.newPage(); await q.close(); return false; }, 70000, 700);
    await p.goto(w.base + '/' + Object.keys(tries).indexOf(name)); await sleep(2500);
    const said = b.raw.filter((x) => { try { const m = JSON.parse(x); return !(m.hello === 'brepper' && Object.keys(m).sort().join() === 'browser,build,hello,nonce,version'); } catch (z) { return true; } });
    is(`${name}: gets a hello and nothing else`, came && said.length === 0, `${b.raw.length} hellos, else: ${JSON.stringify(said).slice(0, 200)}`);
    const now = { tabs: br.ctx.pages().length - tabs, title: await p.title(), field: await p.inputValue('input'), evil: w.routes.asked.some((x) => x.includes('evil')) };
    is(`${name}: moves nothing`, now.tabs === 0 && now.title === 'Bank' && now.field === '' && !now.evil, JSON.stringify(now));
    await b.close();
  }
  // something that takes the port and is no Brepper at all, while text waits
  b = await brepper({ port, secret: null }); await sleep(3000);
  const o = await br.ctx.newPage(); await o.goto('chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc/options.html');
  const text = () => o.evaluate(() => document.body.innerText);
  is('the status page says so', await until(async () => /ist nicht dein Brepper|is not your Brepper/.test(await text()), 70000, 500), (await text()).replace(/\s+/g, ' ').slice(0, 160));
  is('nothing was posted', !b.raw.some((x) => /^(POST|OPTIONS|GET)/.test(x)));
  await b.close();
  b = await brepper({ port, settings: { recall: true } });
  const t0 = Date.now();
  is('Brepper is back: connected again', await until(async () => { if (b.connected()) return true; const q = await br.ctx.newPage(); await q.close(); return false; }, 80000, 700), `${Date.now() - t0} ms`);
  is('and what was read meanwhile is delivered', await until(() => b.blocks().some((x) => x.text.includes(BALANCE + ' /4')), 10000));
  await br.close(); await b.close(); e.remove();

  // loaded from somewhere else: no pair.json
  const e2 = copyExtension(port, await freePort(), null, null);
  b = await brepper({ port, settings: { recall: true } });
  const br2 = await launch({ dir: e2.dir });
  is('without pair.json: Brepper hears that a stranger is there', await until(() => b.strangers > 0, 10000) && !b.connected() && !JSON.parse(b.raw[0]).nonce, b.raw[0]);
  const s = await br2.ctx.newPage(); await s.goto('chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc/options.html'); await sleep(500);
  is('without pair.json: the status page says what to do', /kennt dein Brepper noch nicht|does not know your Brepper yet/.test(await s.evaluate(() => document.body.innerText)));
  const n = b.strangers; await sleep(3000);
  is('without pair.json: it does not knock all the time', b.strangers - n <= 1, `${b.strangers - n} in 3 s`);
  writeFileSync(join(e2.dir, 'pair.json'), JSON.stringify({ secret: SECRET }));
  const t1 = Date.now();
  is('pair.json comes later: connected without a restart', await until(async () => { if (b.connected()) return true; const q = await br2.ctx.newPage(); await q.close(); return false; }, 40000, 500), `${Date.now() - t1} ms`);
  await br2.close(); await b.close(); e2.remove();

  // not from Brepper's folder at all (a store): the code from Brepper's settings
  const e3 = copyExtension(port + 1 > 65535 ? port - 1 : port + 1, await freePort(), null, null);
  b = await brepper({ port, settings: { recall: true } });
  const br3 = await launch({ dir: e3.dir });
  let q = await br3.ctx.newPage(); await q.goto('chrome-extension://jnminmkbdigdimjghihcccpjokdkmpjc/options.html');
  is('by code: nothing to paste while nobody is there', await q.isHidden('#code'));
  await q.fill('#port', String(port)); await q.press('#port', 'Tab');
  is('by code: a place for it once Brepper is there', await until(() => q.isVisible('#code'), 15000));
  const paste = async (x) => { await q.fill('#code-text', x); await q.click('#code-go'); await sleep(400); return q.innerText('#code-said'); };
  for (const [what, x] of [['no code', 'hello'], ['half a code', `brepper:${port}:${SECRET.slice(0, 40)}`], ['a port that is none', `brepper:99999:${SECRET}`]]) is(`by code: ${what} is refused`, /kein Code|no code/.test(await paste(x)) && !b.connected());
  await paste(`brepper:${port}:${other}`); await sleep(3000);
  is('by code: the code of another Brepper connects nobody', !b.connected());
  const line = `  brepper:${port}:${SECRET.slice(0, 32)}\n${SECRET.slice(32).toUpperCase()} `;                  // as a mail or an editor breaks it
  await q.evaluate((x) => { document.getElementById('code-text').value = x; }, line.replace('\n', ' ')); await q.click('#code-go');
  is('by code: connected', await until(() => b.connected(), 10000));
  is('by code: the place for it is gone again', await until(() => q.isHidden('#code'), 5000));
  is('by code: the field does not keep it', (await q.inputValue('#code-text')) === '');
  is('by code: nobody can read it out again', await q.evaluate(async () => { const k = await pastedKey(); try { await crypto.subtle.exportKey('raw', k); return false; } catch (z) { return k.extractable === false; } }));
  const kept = JSON.stringify(await q.evaluate(() => chrome.storage.local.get()));
  is('by code: it lies in no storage a page script could reach', !kept.includes(SECRET.slice(0, 16)) && !kept.includes(SECRET.slice(0, 16).toUpperCase()));
  // the folder gets a pair.json of another Brepper: the right one of the two is found
  writeFileSync(join(e3.dir, 'pair.json'), JSON.stringify({ secret: other }));
  await b.close(); b = await brepper({ port, settings: { recall: true }, secret: other });
  is('two keys: the other one gets its turn', await until(async () => { if (b.connected()) return true; const z = await br3.ctx.newPage(); await z.close(); return false; }, 60000, 500));
  await b.close(); b = await brepper({ port, settings: { recall: true } });
  is('two keys: and back', await until(async () => { if (b.connected()) return true; const z = await br3.ctx.newPage(); await z.close(); return false; }, 60000, 500));
  await br3.close(); await b.close(); await w.close(); e3.remove();
}
