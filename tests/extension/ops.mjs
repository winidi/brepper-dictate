// The PC control in a page: the numbered controls, clicking, typing, choosing, scrolling, reading, tabs.
import { sleep, until } from './lib.mjs';
import { filler, page } from './show-pages.mjs';

// what React does to an input: it remembers the value it set itself and hears only a change it did not make
const REACT = `<script>function react(el, state){let s=state,known=state;const d=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el),'value');
Object.defineProperty(el,'value',{configurable:true,get(){return d.get.call(this)},set(v){known=String(v);d.set.call(this,v)}});
el.addEventListener('input',()=>{const v=d.get.call(el);if(v===known)return;known=v;s=v;el.dataset.state=s});
el.addEventListener('blur',()=>{if(d.get.call(el)!==s)d.set.call(el,s)});}</script>`;
const FORM = page('Form', `${REACT}<h1>Form</h1>
<label for="n">Your name</label><input id="n" value="old name">
<label>City <input id="city"></label>
<input id="ph" placeholder="Search the shop" type="search">
<textarea id="ta" aria-label="Message"></textarea>
<form id="f" onsubmit="event.preventDefault();window.sent=(window.sent||0)+1"><input id="q" name="q" aria-label="Query"><button>Go</button></form>
<label for="pw">Password</label><input id="pw" type="password">
<label for="cc">Card number</label><input id="cc" autocomplete="cc-number">
<label for="otp">Code we sent you</label><input id="otp" autocomplete="one-time-code" inputmode="numeric">
<label for="cvc">CVC</label><input id="cvc" name="cvc">
<div id="ed" contenteditable="true" role="textbox" aria-label="Post">first words</div>
<div id="model" contenteditable="true" role="textbox" aria-label="Model editor"></div>
<label for="sel">Country</label><select id="sel" onchange="window.chosen=this.value"><option value="de">Germany</option><option value="at">Austria</option><option value="ch">Switzerland</option></select>
<label><input type="checkbox" id="cb"> Agree</label>
<button id="ptr">Press me</button><button id="same">Does nothing</button><button id="dis" disabled>Not yet</button>
<div id="log"></div>
<script>
react(document.getElementById('city'),'');
const log=[];for(const t of ['pointerover','pointerdown','mousedown','pointerup','mouseup','click'])document.getElementById('ptr').addEventListener(t,(e)=>{log.push(t+(e.bubbles&&e.composed?'':'!')+(t==='click'?e.detail:''));if(t==='click')document.getElementById('log').textContent=log.join(' ')});
// an editor that keeps its text itself: it takes the wish to type and draws anew
const m=document.getElementById('model');let words='';m.addEventListener('beforeinput',(e)=>{e.preventDefault();if(e.inputType==='insertText'||e.inputType==='insertReplacementText'||e.inputType==='insertFromPaste')words+=(e.data||(e.dataTransfer&&e.dataTransfer.getData('text/plain'))||'');if(/^delete/.test(e.inputType))words='';m.textContent=words;m.dataset.words=words});
</script>`);

export async function run({ b, br, w, check, only }) {
  const is = (name, ok, say) => { if (!only || name.includes(only)) check('ops: ' + name, ok, say); };
  const tree = async () => JSON.parse((await b.call('tree')).tree);
  const at = (t, name, role) => t.controls.find((c) => c.name.includes(name) && (!role || c.role === role));
  const open = async (path) => { const o = await b.call('open', { url: w.base + path }); return br.ctx.pages().find((x) => x.url() === o.url); };
  const refused = async (op, a) => { const r = await b.ask(op, a); return r.error || ''; };

  w.routes['/form'] = FORM;
  let p = await open('/form');
  let t = await tree();
  is('tree: names out of labels, placeholders, aria-label', ['Your name', 'City', 'Search the shop', 'Message', 'Country', 'Post'].every((n) => at(t, n)), t.controls.map((c) => `${c.role}:${c.name}`).join(' | ').slice(0, 400));
  is('tree: never the content of a password', !JSON.stringify(t).includes('secretvalue'));
  const type = (name, text, more = {}) => b.ask('type', { number: at(t, name).id, name: at(t, name).name, text, ...more });
  let r = await type('Your name', 'Ada Lovelace');
  is('type replaces what a field held', (await p.inputValue('#n')) === 'Ada Lovelace', JSON.stringify(r));
  r = await type('City', 'Zürich');
  await p.click('h1');
  is('type into a React input: its state has it, and it stays', (await p.inputValue('#city')) === 'Zürich' && (await p.getAttribute('#city', 'data-state')) === 'Zürich', JSON.stringify(r));
  r = await type('Message', 'line one\nline two');
  is('type two lines into a text area', (await p.inputValue('#ta')) === 'line one\nline two', JSON.stringify(r));
  r = await type('Message', ' and more', { add: true });
  is('type with add goes on at the end', (await p.inputValue('#ta')) === 'line one\nline two and more', JSON.stringify(r));
  r = await type('Query', 'lanterns', { submit: true });
  is('type and send', (await p.evaluate(() => window.sent)) === 1, JSON.stringify(r));
  r = await type('Post', 'Hello from Brepper');
  is('type into a contenteditable replaces its words', (await p.innerText('#ed')).trim() === 'Hello from Brepper', JSON.stringify(r));
  r = await type('Model editor', 'kept by the editor');
  is('type into an editor that draws itself', (await p.getAttribute('#model', 'data-words')) === 'kept by the editor', JSON.stringify(r) + ' ' + (await p.getAttribute('#model', 'data-words')));
  for (const [n, id] of [['Password', 'pw'], ['Card number', 'cc'], ['Code we sent', 'otp'], ['CVC', 'cvc']]) {
    r = await type(n, '123456');
    is(`type refuses: ${n}`, !!r.error && (await p.inputValue('#' + id)) === '', r.error);
  }
  r = await b.ask('click', { number: at(t, 'Press me').id, name: 'Press me' });
  const seq = await p.innerText('#log');
  is('click: the whole sequence of a pointer', /pointerdown.*mousedown.*pointerup.*mouseup.*click1/.test(seq) && !seq.includes('!') && r.changed === true, `${JSON.stringify(r)} ${seq}`);
  r = await b.ask('click', { number: at(t, 'Does nothing').id, name: 'Does nothing' });
  is('click says when nothing changed', !r.error && r.changed === false, JSON.stringify(r));
  is('click: a wrong name is refused', /./.test(await refused('click', { number: at(t, 'Does nothing').id, name: 'Buy now' })), await refused('click', { number: at(t, 'Does nothing').id, name: 'Buy now' }));
  is('click: a number that is not there', /./.test(await refused('click', { number: 9999, name: 'x' })), await refused('click', { number: 9999, name: 'x' }));
  const dis = at(t, 'Not yet');
  if (dis) is('click: a control that is off', /./.test(await refused('click', { number: dis.id, name: dis.name })), await refused('click', { number: dis.id, name: dis.name }));
  r = await b.ask('choose', { number: at(t, 'Country').id, option: 'Switzerland' });
  is('choose', (await p.evaluate(() => window.chosen)) === 'ch', JSON.stringify(r));
  r = await b.ask('choose', { number: at(t, 'Country').id, option: 'Atlantis' });
  is('choose: no such option', (await p.inputValue('#sel')) === 'ch', JSON.stringify(r));
  r = await b.ask('click', { number: at(t, 'Agree').id, name: at(t, 'Agree').name });
  is('click a check box', await p.isChecked('#cb'), JSON.stringify(r));

  // a search that puts its real field there only when it is used
  for (const [n, on] of [['at once', 'focus'], ['at the first letter', 'input']]) {
    w.routes['/swap' + on] = page('Swap', `<div id="s"><input aria-label="Search the wiki"></div><script>const i=document.querySelector('input');i.addEventListener('${on}',()=>setTimeout(()=>{const n=document.createElement('input');n.setAttribute('aria-label','Search the wiki');n.id='new';n.value=i.value;i.replaceWith(n);n.focus()},40),{once:true})</script>`);
    const q = await open('/swap' + on); const t2 = await tree();
    r = await b.ask('type', { number: at(t2, 'Search the wiki').id, name: 'Search the wiki', text: 'lighthouse' });
    is(`type into a field that is replaced ${n}`, (await q.inputValue('#new').catch(() => '')) === 'lighthouse' && r.holds === 'lighthouse', JSON.stringify(r));
  }

  // shadow roots and frames
  w.routes['/inner'] = page('Inner', '<button onclick="this.textContent=\'Inside pressed\'">Inside same</button><input aria-label="Field in frame">');
  w.routes['/outer'] = page('Inner2', '<button onclick="this.textContent=\'Foreign pressed\'">Inside foreign</button>');
  w.routes['/shadow'] = page('Shadow', `<x-a></x-a><script>class A extends HTMLElement{constructor(){super();this.attachShadow({mode:'open'}).innerHTML='<button id="b">Shadow button</button><label for="i">Shadow field</label><input id="i">';this.shadowRoot.getElementById('b').onclick=(e)=>{e.target.textContent='Shadow pressed'}}}customElements.define('x-a',A);
class C extends HTMLElement{constructor(){super();const s=this.attachShadow({mode:'closed'});s.innerHTML='<button>Closed button</button>';s.querySelector('button').onclick=()=>{document.title='closed pressed'}}}customElements.define('x-c',C)</script><x-c></x-c>
<iframe src="/inner" style="width:400px;height:120px"></iframe><iframe src="${w.other}/outer" style="width:400px;height:120px"></iframe>`);
  p = await open('/shadow'); await sleep(300);
  t = await tree();
  for (const n of ['Shadow button', 'Closed button', 'Inside same', 'Inside foreign', 'Shadow field', 'Field in frame']) is(`tree: ${n}`, !!at(t, n), at(t, n) ? JSON.stringify(at(t, n)) : t.controls.map((c) => c.name).join(' | '));
  for (const [n, sees] of [['Shadow button', () => p.evaluate(() => document.querySelector('x-a').shadowRoot.getElementById('b').textContent === 'Shadow pressed')], ['Closed button', async () => (await p.title()) === 'closed pressed'],
    ['Inside same', () => p.frames()[1].evaluate(() => document.querySelector('button').textContent === 'Inside pressed')], ['Inside foreign', () => p.frames().find((f) => f.url().includes('/outer')).evaluate(() => document.querySelector('button').textContent === 'Foreign pressed')]]) {
    if (!at(t, n)) continue;
    r = await b.ask('click', { number: at(t, n).id, name: at(t, n).name });
    is(`click: ${n}`, (await sees()) && r.changed, JSON.stringify(r));
    // where the tree says it lies is where it lies on the screen
    const c = at(t, n), box = await (n === 'Inside foreign' ? p.frames().find((f) => f.url().includes('/outer')) : n === 'Inside same' ? p.frames()[1] : p).locator(n === 'Closed button' ? 'x-c' : 'button').first().boundingBox();
    if (box) is(`place of ${n}`, c.x > box.x - 3 && c.x < box.x + box.width + 3 && c.y > box.y - 3 && c.y < box.y + box.height + 3, `${c.x},${c.y} in ${JSON.stringify(box)}`);
  }
  if (at(t, 'Shadow field')) { r = await type('Shadow field', 'inside'); is('type into a shadow root', (await p.evaluate(() => document.querySelector('x-a').shadowRoot.getElementById('i').value)) === 'inside', JSON.stringify(r)); }
  if (at(t, 'Field in frame')) { r = await type('Field in frame', 'inside'); is('type into a frame', (await p.frames()[1].evaluate(() => document.querySelector('input').value)) === 'inside', JSON.stringify(r)); }

  // a page that is left, a frame that is taken away under the click: said at once, not after the time limit
  w.routes['/banner'] = page('Banner', '<button onclick="parent.postMessage(\'away\',\'*\')">Agree and close</button>');
  w.routes['/leaves'] = page('Leaves', `<iframe id="ban" src="${w.other}/banner" style="width:400px;height:120px"></iframe><a href="/two">Leave this page</a><script>addEventListener('message',()=>ban.remove())</script>`);
  w.routes['/two'] = page('Two', `<h1>Second page</h1>${filler(10)}`);
  p = await open('/leaves'); await sleep(400); t = await tree();
  let since = Date.now(); r = await b.ask('click', { number: at(t, 'Agree and close').id, name: 'Agree and close' });
  is('click that takes its frame away: said soon', r.changed === true && Date.now() - since < 2500 && (await p.locator('#ban').count()) === 0, `${Date.now() - since} ms ${JSON.stringify(r)}`);
  t = await tree(); since = Date.now(); r = await b.ask('click', { number: at(t, 'Leave this page').id, name: 'Leave this page' });
  is('click that leaves the page: said soon', r.changed === true && Date.now() - since < 2500, `${Date.now() - since} ms ${JSON.stringify(r)}`);

  // a label under its own see-through check box (the language switch of Wikipedia); soft hyphens in a word
  w.routes['/label'] = page('Label', `<div style="position:relative;height:40px"><input type="checkbox" id="lang" aria-label="Languages" style="position:absolute;left:0;top:0;width:220px;height:36px;opacity:0;z-index:2;margin:0"><label for="lang" role="button" style="position:absolute;left:0;top:0;width:220px;height:36px">157 more languages</label></div><p>The Donau\u00addampf\u00adschiff\u200bfahrt was here</p>`);
  p = await open('/label'); t = await tree();
  is('tree: a see-through check box over its label', !!at(t, 'Languages'), t.controls.map((x) => x.kind + ':' + x.name).join(' | '));
  if (at(t, 'Languages')) { r = await b.ask('click', { number: at(t, 'Languages').id, name: 'Languages' }); is('click on it switches the box', await p.isChecked('#lang'), JSON.stringify(r)); }
  r = await b.ask('find', { text: 'donaudampfschifffahrt was' }); is('find: soft hyphens do not matter', /^scrolled to/.test(r.how || ''), JSON.stringify(r));
  r = await b.ask('where', { text: 'Donaudampf\u00adschifffahrt' }); is('where: soft hyphens do not matter', !!r.at && r.at.w > 0, JSON.stringify(r));

  // a calendar that keeps the months before and after beside this one, cut off by the box around it; a field to choose
  // from that is built of boxes; fields for looking something up that are not called so
  const month = (id) => `<div style="flex:0 0 280px;display:flex;flex-wrap:wrap">${Array.from({ length: 28 }, (_, i) => `<div class="d" data-m="${id}" style="width:40px;height:30px;cursor:pointer">${i + 1}</div>`).join('')}</div>`;
  w.routes['/built'] = page('Built', `<div style="width:900px;padding:20px 300px"><div style="width:280px;overflow:hidden"><div style="display:flex;transform:translateX(-280px)">${month('before')}${month('now')}${month('after')}</div></div></div>
<h4>Colour</h4><div id="box" style="width:300px;height:38px;border:1px solid;display:flex"><div style="flex:1;display:flex;align-items:center"><div id="val">Ocean</div><div><input id="rs" role="combobox" aria-expanded="false" style="width:2px;border:0;padding:0;outline:0"></div></div></div>
<div id="list"></div>
<form action="/sun"><input name="q" placeholder="Town or country..." id="town"><button title="Search">🔍</button></form>
<form action="/hello"><input name="who" placeholder="First name" id="who"><button>Send</button></form>
<script>document.getElementById('box').addEventListener('mousedown',()=>{document.getElementById('list').innerHTML='<div role="option" id="green">Green</div>';document.getElementById('green').onclick=()=>{document.getElementById('val').textContent='Green'}});
document.addEventListener('click',(e)=>{if(e.target.dataset.m)window.day=e.target.dataset.m+e.target.textContent})</script>`);
  p = await open('/built'); t = await tree();
  const days = t.controls.filter((c) => c.name === '23');
  is('tree: only the month that can be seen', days.length === 1, `${days.length} times "23"`);
  if (days.length) { await b.ask('click', { number: days[0].id, name: '23' }); is('click takes the day of this month', (await p.evaluate(() => window.day)) === 'now23', await p.evaluate(() => window.day)); }
  const rs = t.controls.find((c) => c.kind === 'combobox');
  is('tree: a field built of boxes, with what is chosen', !!rs && rs.name === 'Colour' && rs.state.includes('holds "Ocean"') && rs.w > 200, JSON.stringify(rs));
  if (rs) {
    r = await b.ask('click', { number: rs.id, name: rs.name }); t = await tree(); const g = at(t, 'Green');
    is('click opens it', !!g, JSON.stringify(r));
    if (g) { await b.ask('click', { number: g.id, name: 'Green' }); is('and the entry is chosen', (await p.innerText('#val')) === 'Green'); }
  }
  is('tree: what is for looking something up', at(t, 'Town or country').search === true && !at(t, 'First name').search, JSON.stringify([at(t, 'Town or country').search, at(t, 'First name').search]));

  // a card whose lower half, its middle too, lies under a cookie notice; one that lies under it altogether
  w.routes['/half'] = page('Half', `<a href="#one" id="one" style="position:fixed;left:20px;top:300px;width:300px;height:200px;background:#ccd">Whales in danger</a>
<a href="#two" id="two" style="position:fixed;left:400px;top:420px;width:300px;height:100px;background:#ccd">Hidden film</a>
<div style="position:fixed;left:0;right:0;top:370px;height:330px;background:#fff;z-index:9"><button>Refuse all</button></div>`);
  p = await open('/half'); t = await tree();
  is('tree: a card half under a notice, not one under it altogether', !!at(t, 'Whales') && !at(t, 'Hidden film') && !!at(t, 'Refuse all'), t.controls.map((c) => c.name).join(' | '));
  if (at(t, 'Whales')) { await b.ask('click', { number: at(t, 'Whales').id, name: at(t, 'Whales').name }); is('and it is clicked where it can be seen', (await p.evaluate(() => location.hash)) === '#one'); }

  // a PDF: its viewer shows no words, the file goes over the line; a page that is none does not
  const small = '%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj 3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Size 4/Root 1 0 R>>\n%%EOF';
  w.routes['/paper'] = { headers: { 'content-type': 'application/pdf' }, body: small };
  await b.call('open', { url: w.base + '/paper' }); await sleep(600);
  r = await b.ask('pdf', {}); is('pdf: the file in front', r.pdf && Buffer.from(r.pdf, 'base64').toString('latin1') === small, JSON.stringify(r).slice(0, 160));
  r = await b.ask('tree', {}); is('tree: says that it is a PDF', /application\/pdf/.test(r.tree || ''), JSON.stringify(r).slice(0, 200));
  await open('/todo2'); r = await b.ask('pdf', {}); is('pdf: not a page', /no PDF|could not be read/.test(r.error || ''), JSON.stringify(r).slice(0, 160));

  // a calendar whose sheet can have the cursor: its days are controls all the same
  w.routes['/sheet'] = page('Sheet', `<div tabindex="-1" style="width:400px"><p>January 2027 Monday Tuesday Wednesday Thursday Friday Saturday Sunday</p><table><tr>${[4, 5, 6].map((n) => `<td title="2027-01-0${n}" style="cursor:pointer;width:50px;height:30px" onclick="document.title='day${n}'"><div>${n}</div></td>`).join('')}</tr></table></div>`);
  p = await open('/sheet'); t = await tree();
  const day = t.controls.find((c) => /^(5|2027-01-05)$/.test(c.name));
  is('tree: the days on a sheet that can have the cursor', !!day, t.controls.map((c) => c.kind + ':' + c.name.slice(0, 20)).join(' | '));
  if (day) { await b.ask('click', { number: day.id, name: day.name }); is('and one is taken', (await p.title()) === 'day5'); }

  // a link without an address (the arrows of jQuery's calendar) is one by its pointer
  w.routes['/arrow'] = page('Arrow', `<div><a name="top">Top</a><a title="Next" data-handler="next" onclick="document.title='January'"><span>Next</span></a> December</div>`);
  p = await open('/arrow'); t = await tree();
  is('tree: an arrow that is a link without an address', /^(link|clickable)$/.test(at(t, 'Next')?.kind), t.controls.map((c) => c.kind + ':' + c.name).join(' | '));
  if (at(t, 'Next')) { await b.ask('click', { number: at(t, 'Next').id, name: 'Next' }); is('and it turns the page', (await p.title()) === 'January' && !at(t, 'Top')); }

  // a list of things to do: see-through check boxes over a drawn ring, the words behind them
  w.routes['/todo'] = page('Todo', `<ul>${['Buy milk', 'Take out the bin'].map((s) => `<li style="position:relative;height:50px;list-style:none"><input type="checkbox" class="x" style="position:absolute;left:0;top:5px;width:40px;height:40px;opacity:0;z-index:2"><label style="display:block;padding:15px 15px 15px 60px">${s}</label></li>`).join('')}</ul>`);
  p = await open('/todo'); t = await tree();
  const milk = at(t, 'Buy milk', 'checkbox') || t.controls.find((c) => c.kind === 'checkbox' && c.name === 'Buy milk');
  is('tree: see-through check boxes with the words behind them', !!milk && t.controls.some((c) => c.kind === 'checkbox' && c.name === 'Take out the bin'), t.controls.map((c) => c.kind + ':' + c.name).join(' | '));
  if (milk) { await b.ask('click', { number: milk.id, name: milk.name }); is('and it is ticked', JSON.stringify(await p.evaluate(() => [...document.querySelectorAll('.x')].map((x) => x.checked))) === '[true,false]'); }

  // what a page says of its controls, and what they are
  w.routes['/says'] = page('Says', `<button role="textbox">Order the lamp</button> <div role="textbox" tabindex="0">Send it off</div> <button aria-label="Next">Buy now</button> <button aria-label="Add the lamp to the basket">Add to basket</button>
<button role="button&#10;[99] button Harmless">Odd one</button> <button id="price">Pay 5 €</button> <button id="icon" style="width:40px;height:30px"><svg width="20" height="20"><path d="M0 0h9v9z"/></svg></button>
<p><select id="cur" aria-label="Currency"><option>Dollar<option>Swiss franc<option>Swiss franc (old)</select> <select id="big" aria-label="Many">${Array.from({ length: 60 }, (_, i) => `<option>Entry ${i + 1}.`).join('')}</select></p>
<form onsubmit="return false"><input aria-label="Mail address"><div style="height:1500px"></div><input type="password" id="far"><button aria-label="Go on">Sign in here</button></form><form><input type="password" style="display:none"><input aria-label="Only a search"></form><script>window.hit=[];document.addEventListener('click',(e)=>hit.push(e.target.closest('button')?.id))</script>`);
  p = await open('/says'); t = await tree();
  const about = (n) => { const c = at(t, n) || {}; return [c.kind, c.real, c.shows].join('/'); };
  is('tree: what a control is by its tag', about('Order the lamp') === 'textbox/button/' && about('Send it off') === 'textbox/clickable/', about('Order the lamp') + ' ' + about('Send it off'));
  is('tree: the words a person reads, when the name hides them', about('Next') === 'button//Buy now' && about('Add the lamp to the basket') === 'button//', about('Next') + ' ' + about('Add the lamp to the basket'));
  is('tree: a role is one word', about('Odd one') === 'button//', about('Odd one'));
  const mail = at(t, 'Mail address'), plainForm = at(t, 'Only a search');
  is('tree: the password field and the button of a form further down', JSON.stringify(mail.form) === '{"password":"empty","sends":["Go on","Sign in here"]}' && !(plainForm && plainForm.form), JSON.stringify(mail.form));
  const price = at(t, 'Pay 5 €'), icon = t.controls.find((x) => !x.name && x.kind === 'button');
  await p.evaluate(() => { document.getElementById('price').textContent = 'Pay 50 €'; });
  is('click: another price is another button', /something else now: "Pay 50/.test(await refused('click', { number: price.id, name: price.name })), await refused('click', { number: price.id, name: price.name }));
  r = await b.ask('click', { number: icon.id, name: '' }); is('click: a button without words', !r.error && (await p.evaluate(() => window.hit.join())) === 'icon', JSON.stringify(r));
  await p.evaluate(() => { document.querySelector('#icon path').setAttribute('d', 'M5 5h1v1z'); });
  is('click: another picture is another button', /something else now/.test(await refused('click', { number: icon.id, name: '' })) && (await p.evaluate(() => window.hit.join())) === 'icon', await refused('click', { number: icon.id, name: '' }));
  const cur = at(t, 'Currency').id, big = at(t, 'Many'), pick = async (number, option, more = {}) => (await b.ask('choose', { number, option, ...more })).how;
  let how = await pick(cur, 'swiss'); is('choose: several could be meant', how === 'no such option; near it are: Swiss franc | Swiss franc (old)' && (await p.inputValue('#cur')) === 'Dollar', how);
  is('choose: the exact one, the only one', (await pick(cur, 'swiss franc')) === 'chose Swiss franc' && (await pick(cur, '(old)')) === 'chose Swiss franc (old)');
  how = await pick(cur, 'doll', { exact: true }); is('choose: exact', how === 'no such option; near it are: Dollar', how);
  how = await pick(cur, 'Dollar', { name: 'Country' }); is('choose: a wrong name is refused', /something else now/.test(how) && (await p.inputValue('#cur')) !== 'Dollar', how);
  is('tree: the first of many options, and how many', big.options.length === 40 && big.count === 60 && !at(t, 'Currency').count, `${big.options.length} of ${big.count}`);
  how = await pick(big.id, 'entry 5'); is('choose: near ones of many', /^no such option; near it are: Entry 5\. \| Entry 50\./.test(how), how);
  await p.fill('#far', 'x'); await p.evaluate(() => scrollTo(0, 0)); t = await tree();
  is('tree: a password that is filled in further down', at(t, 'Mail address').form.password === 'filled in', JSON.stringify(at(t, 'Mail address').form));
  w.routes['/login'] = page('Login', '<form><input aria-label="Name in frame"><input type="password" aria-label="Secret word"></form>');
  w.routes['/holds'] = page('Holds', `<iframe src="${w.other}/login" style="width:400px;height:120px"></iframe>`);
  p = await open('/holds'); await sleep(400); t = await tree();
  is('tree: the form in a frame of another site', at(t, 'Name in frame')?.form?.password === 'empty' && at(t, 'Secret word')?.secret === true, JSON.stringify(at(t, 'Name in frame')));

  // a form is asked by the names of its fields before its own properties
  w.routes['/named'] = page('Named', '<form onsubmit="return false"><p>Book the harbour room</p><select name="children" aria-label="Children"><option>0<option>1</select><select name="matches" aria-label="Matches"><option>0<option>1</select><input name="title" aria-label="Title"></form>');
  p = await open('/named'); t = await tree();
  is('tree: fields called like properties of an element', !!at(t, 'Children') && !!at(t, 'Matches') && !!at(t, 'Title'), t.controls.map((x) => x.name).join());
  r = await b.ask('find', { text: 'harbour room' }); is('find: the same', /^scrolled/.test(r.how || ''), JSON.stringify(r));

  // words on a results page: not what the search field holds, not the hidden ones, the result before the header; then the next
  w.routes['/results'] = page('Results', `<header><form><input id="q" value="Akribie" aria-label="Search"></form><nav><p>Akribie</p></nav></header>
<p style="opacity:0">Akribie</p><p aria-hidden="true">Akribie</p><p style="visibility:hidden">Akribie</p><div style="position:absolute;left:-9999px">Akribie</div>${filler(20)}
<main><section id="res"><h2><a href="/two">Akri\u00adbie</a></h2></section>${filler(20)}<p id="par"><b>One</b> <i>who</i> <u>works</u> <s>with</s> Akribie leaves nothing out.</p></main>${filler(20)}<footer>Akribie</footer>`);
  p = await open('/results');
  const inView = (sel) => p.evaluate((x) => { const q = document.querySelector(x).getBoundingClientRect(); return q.top >= 0 && q.bottom <= innerHeight; }, sel);
  const find = async (text) => (await b.ask('find', { text })).how;
  how = await find('Akribie');
  is('find: the result, not the search field or the header', /^scrolled to "Akri.?bie" \(1 of 4\)$/.test(how) && await inView('#res'), how);
  how = await find('akribie'); const second = how; how = await find('Akribie');
  is('find: the same words again go on', /\(2 of 4\)$/.test(second) && /\(3 of 4\)$/.test(how), second + ' | ' + how);
  how = await find('Akribie');
  is('find: also in a line with other words', /leaves nothing out/.test(how) && /\(4 of 4\)$/.test(how) && await inView('#par'), how);
  how = await find('Akribie'); is('find: around at the end', /\(1 of 4\)$/.test(how) && await inView('#res'), how);
  await b.call('scroll', { to: 'bottom' }); how = await find('Akribie'); is('find: from the first again once it is out of view', /\(1 of 4\)$/.test(how), how);
  await p.evaluate(() => scrollTo(0, 0)); r = await b.ask('where', { text: 'Akribie' });
  is('where: the result as well', !!r.at && await inView('#res a'), JSON.stringify(r));
  await p.fill('#q', 'lampwick'); how = await find('lampwick'); is('find: in a field when it is nowhere else', how === 'scrolled to "lampwick" (1 of 1)', how);
  how = await find('no such words'); is('find: not there', how === 'not on the page', how);

  // dates and times as people say them
  w.routes['/when'] = page('When', '<label>Day <input id="d" type="date"></label> <label>Hour <input id="t" type="time"></label> <label>Both <input id="b" type="datetime-local"></label>');
  p = await open('/when'); t = await tree();
  for (const [name, id, said, value] of [['Hour', 't', '9 Uhr', '09:00'], ['Hour', 't', '14.30 Uhr', '14:30'], ['Hour', 't', '9 Uhr 15', '09:15'], ['Hour', 't', '3 pm', '15:00'], ['Hour', 't', '07:05', '07:05'],
    ['Day', 'd', '24.12.2026', '2026-12-24'], ['Day', 'd', '2027-01-05', '2027-01-05'], ['Both', 'b', '24.12.2026 9 Uhr', '2026-12-24T09:00'], ['Both', 'b', '2026-12-24T09:30', '2026-12-24T09:30']]) {
    await b.ask('type', { number: at(t, name).id, name, text: said });
    is(`"${said}" in a field for it`, (await p.evaluate((i) => document.getElementById(i).value, id)) === value, await p.evaluate((i) => document.getElementById(i).value, id));
  }
  r = await refused('type', { number: at(t, 'Hour').id, name: 'Hour', text: '27 Uhr' });
  is('no such hour, and the form it takes', /09:30/.test(r), r);

  // links, tabs, history
  w.routes['/one'] = page('One', `<a href="/two">To the second page</a> <a href="/two" target="_blank">In a new tab</a><button onclick="history.pushState(0,'','/one?step=2');document.title='Step two'">Step</button>${filler(60)}`);
  w.routes['/two'] = page('Two', `<h1>Second page</h1>${filler(10)}`);
  p = await open('/one'); t = await tree();
  r = await b.ask('click', { number: at(t, 'To the second page').id, name: 'To the second page' });
  await until(() => p.url().endsWith('/two'));
  is('click a link', p.url().endsWith('/two') && r.changed === true, JSON.stringify(r));
  r = await b.call('back'); is('back', r.url.endsWith('/one') && r.title === 'One', JSON.stringify(r));
  r = await b.call('forward'); is('forward', r.url.endsWith('/two'), JSON.stringify(r));
  is('forward at the end says so', /./.test(await refused('forward')), await refused('forward'));
  r = await b.call('back'); t = await tree();
  const had = br.ctx.pages().length;
  r = await b.ask('click', { number: at(t, 'In a new tab').id, name: 'In a new tab' });
  await until(() => br.ctx.pages().length > had);
  is('click a link that opens a tab (once)', br.ctx.pages().length === had + 1 && r.changed === true, `${JSON.stringify(r)} ${br.ctx.pages().length - had} new`);
  await b.call('close');
  await sleep(200);
  let tabs = (await b.call('tabs')).tabs;
  is('close and tabs', br.ctx.pages().length === had && tabs.length === had && tabs.filter((x) => x.active).length === 1, `${tabs.length} tabs`);
  const one = tabs.find((x) => x.url.includes('/one'));
  r = await b.call('activate', { tab: tabs.find((x) => x.url.includes('/form')).tab }); is('activate', r.url.includes('/form'));
  r = await b.call('open', { url: w.base + '/one#x', reuse: true }); is('open with reuse takes the open tab', r.tab === one.tab && br.ctx.pages().length === had, JSON.stringify(r));
  await b.call('activate', { tab: one.tab }); t = await tree();
  const before = await p.evaluate(() => performance.timeOrigin);
  r = await b.call('reload', { tab: one.tab }); is('reload', (await p.evaluate(() => performance.timeOrigin).catch(() => 0)) !== before, JSON.stringify(r));
  for (const u of ['javascript:alert(1)', 'file:///C:/Windows/win.ini', 'chrome://settings', 'data:text/html,x', 'ftp://x/y', 'view-source:http://x']) is(`open refuses ${u.split(':')[0]}:`, /web addresses/.test(await refused('open', { url: u })) && /web addresses/.test(await refused('show', { url: u, quote: 'x y z' })));
  is('open: no such address', /./.test(await refused('open', { url: 'http://no-such-host.invalid/' })), await refused('open', { url: 'http://no-such-host.invalid/' }));
  is('an unknown op', (await b.ask('dance')).error === 'unknown request' || !!(await b.ask('dance')).error, (await b.ask('dance')).error);

  // scrolling and reading
  await b.call('activate', { tab: one.tab }); await sleep(200);
  r = await b.call('scroll', { to: 'down' }); const y1 = await p.evaluate(() => scrollY); is('scroll down', y1 > 300, JSON.stringify(r));
  await b.call('scroll', { to: 'bottom' }); is('scroll to the bottom', await p.evaluate(() => scrollY + innerHeight >= document.body.scrollHeight - 5));
  await b.call('scroll', { to: 'up' }); await b.call('scroll', { to: 'top' }); is('scroll to the top', (await p.evaluate(() => scrollY)) === 0);
  r = await b.call('scroll', { to: 'top' }); is('scroll: nothing moved', r.moved === false && r.was === 0, JSON.stringify(r));
  r = await b.call('scroll', { to: '=700' }); is('scroll to a place, and what is in view there', r.moved === true && r.y === 700 && r.sight.length > 0 && r.high > 0, JSON.stringify(r));
  await b.call('scroll', { to: 'top' });
  w.routes['/box'] = page('Box', `<style>html,body{height:100%;margin:0;padding:0;overflow:hidden}</style><div id="s" style="height:100%;overflow:auto">${filler(60)}<p>END OF TEXT</p></div>`);
  p = await open('/box'); r = await b.call('scroll', { to: 'down' });
  is('scroll an inner box', (await p.evaluate(() => document.getElementById('s').scrollTop)) > 300, JSON.stringify(r));
  r = await b.call('text', { max: 200000 }); is('text', r.text.includes('END OF TEXT') && r.title === 'Box', `${r.text.length} letters`);
  r = await b.call('text', { max: 500 }); is('text, not more than asked', r.text.length <= 500, `${r.text.length} letters`);
  // when a page keeps still: every step can wait for that by itself (`rest`), on what comes and not on the clock
  w.routes['/slow'] = async () => { await sleep(900); return { headers: { 'content-type': 'application/json' }, body: '{"n":3}' }; };
  w.routes['/rest'] = page('Rest', `<style>@keyframes turn{to{transform:rotate(1turn)}}.wheel{width:30px;height:30px;border:3px solid #999;animation:turn 1s linear infinite}
#side{position:fixed;top:0;right:0;width:300px;height:200px;background:#eee;transform:translateX(100%);transition:transform .5s}#side.on{transform:none}</style>
<p id="clock">0</p><div class="wheel">+</div><div id="side"><button onclick="document.getElementById('log').textContent='inside'">In the panel</button></div>
<button onclick="document.getElementById('log').textContent='now'">At once</button><button onclick="setTimeout(()=>document.getElementById('log').textContent='late',300)">A little later</button>
<button onclick="document.getElementById('side').classList.add('on')">Slide in</button><button>Nothing here</button>
<button onclick="const l=document.getElementById('log');l.innerHTML='<div class=wheel></div>';setTimeout(()=>l.textContent='after the wheel',1100)">With a wheel</button>
<button onclick="const l=document.getElementById('log');l.textContent='Loading …';setTimeout(()=>l.textContent='after the words',800)">With words</button>
<button onclick="fetch('/slow').then((r)=>r.json()).then(()=>document.getElementById('log').textContent='from the server')">From the server</button>
<button onclick="setTimeout(()=>location.href='/two',150)">Leaves</button><label><input type="checkbox"> Box</label>
<input id="k" aria-label="Keys" onkeydown="if(event.key==='Enter')setTimeout(()=>document.getElementById('log').textContent='by key',250)">
<div id="live"></div><div id="log">-</div>
<script>setInterval(()=>{document.getElementById('clock').textContent=Date.now()},100);const L={};
const draw=()=>{document.getElementById('live').innerHTML=['Ant','Bee'].map((n)=>'<p>'+n+' '+Math.random().toFixed(3)+' <button onclick="L.'+n+'=1;draw()">'+(L[n]?'Kept ':'Keep ')+n+'</button></p>').join('')};draw();setInterval(draw,200)</script>`);
  const REST = { react: 450, quiet: 90, most: 1600 };
  const step = async (name, op = 'click', more = {}) => {
    t = await tree(); await sleep(300);
    const c = at(t, name), t0 = Date.now(), a = await b.ask(op, { number: c.id, name: c.name, rest: REST, ...more });
    return { a, ms: Date.now() - t0, log: await p.innerText('#log', { timeout: 400 }).catch(() => '') };
  };
  p = await open('/rest'); t = await tree();
  is('rest: the tree says that steps wait by themselves', (await b.call('tree')).rests === true);
  r = await step('At once'); is('rest: over as soon as it is still, a clock and a wheel that turn anyway do not count', r.log === 'now' && r.a.changed && r.ms < 350, JSON.stringify(r));
  r = await step('Box'); is('rest: a tick is a change', r.a.changed && r.ms < 350, JSON.stringify(r));
  r = await step('Nothing here'); is('rest: nothing happens, and it says so', !r.a.changed && r.a.rest.why === 'nothing' && r.ms > 400 && r.ms < 900, JSON.stringify(r));
  r = await step('A little later'); is('rest: waits for what comes later', r.log === 'late' && r.ms < 700, JSON.stringify(r));
  r = await step('Keep Bee'); is('rest: a list that is drawn anew all the time, its words count', r.a.changed && r.ms < 400, JSON.stringify(r));
  r = await step('With words'); is('rest: "Loading …" is waited for', r.log === 'after the words' && r.ms < 1200, JSON.stringify(r));
  r = await step('With a wheel'); is('rest: a wheel that begins to turn is waited for', r.log === 'after the wheel' && r.ms < 1600, JSON.stringify(r));
  r = await step('From the server'); is('rest: an answer of the server is waited for', r.log === 'from the server' && r.ms < 1500, JSON.stringify(r));
  await step('Slide in'); t = await tree(); is('rest: what slides in has arrived', !!at(t, 'In the panel') && at(t, 'In the panel').x < 1280, JSON.stringify(at(t, 'In the panel') || null));
  await sleep(500); await b.call('rest', { begin: true }); await p.focus('#k'); await p.keyboard.press('Enter');
  r = await b.call('rest', { react: 450, quiet: 90 }); is('rest: after keys that something else pressed', (await p.innerText('#log')) === 'by key' && r.changed, JSON.stringify(r));
  r = await step('Leaves'); is('rest: the next page is there and read in', r.a.rest.why === 'page' && p.url().endsWith('/two') && (await tree()).title === 'Two', JSON.stringify(r));

  w.routes['/dot'] = page('Dot', `<style>@keyframes beat{50%{transform:scale(1.5)}}.dot{animation:beat 1s infinite}</style><ul><li id="d">Bookmark</li></ul>
<button onclick="document.getElementById('d').className='dot'">Beat</button>`);
  p = await open('/dot'); r = await step('Beat'); is('rest: what beats without an end is no wheel', r.a.rest.why === 'quiet' && r.ms < 500, JSON.stringify(r));

  // what only looks as if it were there
  w.routes['/tools'] = page('Tools', `<style>.t{opacity:0}@media all{li:hover > .t,li:focus-within .t{opacity:1}}.s{opacity:0}.s.on{opacity:1}</style><ul><li>Letter <span class="t"><button onclick="window.done='css'">Archive</button></span></li></ul>
<div onmouseover="document.querySelector('.s').classList.add('on')">Row <span class="s"><button onclick="window.done='js'">Pin</button></span></div>`);
  p = await open('/tools'); t = await tree();
  is('tree: tools that show with the mouse on their row', at(t, 'Archive').state.includes('hidden until the mouse is there'), JSON.stringify(t.controls));
  for (const [name, how] of [['Archive', 'css'], ['Pin', 'js']]) {
    const x = await step(name).catch((e) => ({ a: String(e) }));
    is(`click: tools that show with the mouse on their row (${how})`, (await p.evaluate(() => window.done)) === how, JSON.stringify(x));
  }
  w.routes['/dim'] = page('Dim', `<div style="opacity:0"><button>Ghost</button><p>Unseen words</p></div><button>Real</button>`);
  p = await open('/dim'); t = await tree();
  is('tree: what nobody can ever see is not told', !at(t, 'Ghost') && !at(t, 'Real').state.length, JSON.stringify(t.controls));
  await p.evaluate(() => { document.querySelector('div').style.opacity = 1; }); t = await tree();
  await p.evaluate(() => { document.querySelector('div').style.opacity = 0; });
  const ghost = await b.ask('click', { number: at(t, 'Ghost').id, name: 'Ghost', rest: REST });
  is('click: never on what nobody can see any more', /Nobody can see/.test(ghost.error || ''), JSON.stringify(ghost));
  is('text: not what is see-through in view', !(await b.call('text', { max: 9000 })).text.includes('Unseen'));

  // An answer: the emails before it and the signature in the same field stay, below what is written.
  const cite = 'Am Mo., 21. Dez. 2026 um 09:12 Uhr schrieb Sabine Brandt &lt;brandt@example.com&gt;:', was = 'Passt Ihnen Montag um acht?';
  const answers = {
    'as Gmail has it, with a signature': [`<div><br></div><div class="gmail_signature">Vogel GmbH</div><br><div class="gmail_quote"><div class="gmail_attr">${cite}</div><blockquote>${was}</blockquote></div>`, 'Vogel GmbH'],
    'as Outlook has it': [`<div><br></div><div id="appendonsend"></div><hr><div id="divRplyFwdMsg"><b>Von:</b> Sabine Brandt<br><b>Gesendet:</b> Montag</div><div>${was}</div>`, 'Gesendet:'],
    'known by its words alone': [`<br><br><div class="x1">${cite}<br>${was}</div>`, 'schrieb'],
    'right at the beginning': [`<blockquote type="cite">${was}</blockquote>`, 'Passt'],
    'with a draft before it': [`<div>Alter Entwurf</div><div class="gmail_quote">${cite}<br>${was}</div>`, 'schrieb'],
  };
  const text = 'Hallo Frau Brandt,\n\nMontag um acht passt.\n\nViele Grüße';
  for (const [n, [how, [html, stays]]] of Object.entries(answers).entries()) {
    w.routes['/answer' + n] = page('Answer', `<div id="ed" contenteditable="true" role="textbox" aria-multiline="true" aria-label="Message body" style="min-height:200px">${html}</div>`);
    p = await open('/answer' + n); t = await tree();
    r = await type('Message body', text);
    const has = (await p.innerText('#ed')).replace(/\u00a0/g, ' '), i = ['Hallo Frau Brandt,', 'Montag um acht passt.', 'Viele Grüße', stays, was].map((x) => has.indexOf(x));
    is('an answer goes before the emails it answers, ' + how, i.every((x, k) => x >= 0 && (!k || x >= i[k - 1])) && !has.includes('Entwurf') && !(await p.evaluate((q) => [...document.querySelectorAll('.gmail_quote,blockquote,#divRplyFwdMsg,.gmail_signature')].some((e) => e.innerText.includes(q)), 'Viele Grüße')), JSON.stringify(has));
  }
  w.routes['/plain'] = page('Plain', `<textarea id="ta" aria-label="Message body">\n\nOn Mon, 21 Dec 2026, Ann Lee wrote:\n> Monday at eight?</textarea><div id="ed" contenteditable="true" role="textbox" aria-label="Article"><p>Old words</p><blockquote>A saying</blockquote></div>`);
  p = await open('/plain'); t = await tree();
  r = await type('Message body', 'Yes, that is fine.');
  is('an answer in a plain text field, too', (await p.inputValue('#ta')) === 'Yes, that is fine.\n\nOn Mon, 21 Dec 2026, Ann Lee wrote:\n> Monday at eight?', JSON.stringify(await p.inputValue('#ta')));
  r = await type('Message body', '');
  is('emptied is emptied', (await p.inputValue('#ta')) === '', JSON.stringify(r));
  r = await type('Article', 'New words');
  is('a saying in an article is no email: replaced with the rest', (await p.innerText('#ed')).trim() === 'New words', JSON.stringify(await p.innerText('#ed')));
}
