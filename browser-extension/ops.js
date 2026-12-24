// The PC control in the page in front. tree, choose, find, where, pointer and pointer_reset answer as the
// extension "Brepper Do it" 0.1.0 did (the functions are its own); click, type, scroll and text are new.
// The page's side: page_tree.js (the numbered controls), page_ops.js (what is done with them) and page_rest.js
// (when it keeps still again). Every step can wait for that by itself: `rest`. A request with `hold` is for the
// tab of its task (tabs.js), wherever the person looks; the page in front is what every other one is for.

const CLOSED = 'The browser does not let extensions into this page.';

// Where the words stand on the page (runs there on its own). find: scrolls to the best place and says which of
// how many it is; asked for the same words again while that one can still be seen, it goes on to the next.
// where: the box of the best place.
function look(want, find) {
  const plain = (s) => String(s || '').replace(/[\u00ad\u200b-\u200d\u2060\ufeff]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  const tight = (s) => plain(s).replace(/ /g, '');
  want = plain(want);
  if (!want) return find ? 'not on the page' : null;
  const FIELD = 'input:not([type=button]):not([type=submit]):not([type=reset]),textarea,select';
  const LEADS = 'a[href],button,summary,[role=button],[role=link],h1,h2,h3,h4,h5,h6,[role=heading]';
  const BESIDE = 'nav,aside,[role=navigation],[role=banner],[role=contentinfo],[role=complementary],[role=search],ins,[class*=advert i],[id*=advert i],[class*=sponsor i],[class~=ad],[class~=ads],[class^=ad-],[id^=ad-]';
  const seen = (el) => {
    const r = el.getBoundingClientRect();
    return r.width >= 2 && r.height >= 2 && r.right + scrollX > -5000 && r.bottom + scrollY > -5000 && !el.closest('[aria-hidden=true]')
      && el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  };
  const places = [];
  const add = (el, text, field) => {
    if (!seen(el)) return null;
    const edge = el.closest('header,footer');
    places.push({ el, text, order: [field, plain(text) !== want, !!el.closest(BESIDE) || (!!edge && !edge.closest('main,article,[role=main]')), !(el.closest(LEADS) || el.querySelector(LEADS)), plain(text).length] });
    return true;
  };
  const typing = (el) => el.isContentEditable && el.contains(document.activeElement);
  // the innermost elements with the words, down only where they are (textContent has no space between two boxes).
  // true: one is in there, null: only one that cannot be seen
  const down = (el) => {
    if (places.length >= 300 || /^(script|style|noscript|template|textarea|select|svg)$/.test(el.localName) || !tight(el.textContent).includes(tight(want))) return false;
    const inside = [], own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join(' ');
    for (let c = el.firstElementChild; c; c = c.nextElementSibling) inside.push(down(c));       // (a booking form has a field "children")
    if (inside.includes(true)) return true;
    if (inside.includes(null) && !plain(own).includes(want)) return null;
    if (el === document.body || (inside.length > 3 && !own.trim()) || getComputedStyle(el).display === 'contents' || !plain(el.innerText).includes(want)) return false;
    return add(el, el.innerText, typing(el));
  };
  if (document.body) down(document.body);
  for (const el of document.querySelectorAll('[aria-label],input,textarea,select')) {
    const field = el.matches(FIELD), button = el.localName === 'input' && !field;
    const name = el.getAttribute('aria-label') || (button ? el.value : '');
    if (plain(name).includes(want)) { if (field || button || !plain(el.innerText)) add(el, name, false); }
    else if (field && el.type !== 'password') {
      const holds = el.localName === 'select' ? el.selectedOptions[0] && el.selectedOptions[0].text : el.value;
      if (plain(holds).includes(want)) add(el, holds, true);
    }
  }
  places.sort((a, b) => a.order.reduce((d, x, i) => d || x - b.order[i], 0));
  const all = places.filter((p) => p.order[0] === places[0].order[0]);         // what a field holds: only when it is nowhere else
  if (!all.length) return find ? 'not on the page' : null;
  const box = (el) => el.getBoundingClientRect();
  if (!find) {
    all[0].el.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
    const r = box(all[0].el);
    return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), w: Math.round(r.width), h: Math.round(r.height) };
  }
  const last = globalThis.brepperFound;
  let i = 0;
  if (last && last.want === want && last.el.isConnected) {
    const y = box(last.el).top + Math.min(box(last.el).height, innerHeight) / 2;
    if (y > 0 && y < innerHeight) i = (all.findIndex((p) => p.el === last.el) + 1) % all.length;
  }
  globalThis.brepperFound = { want, el: all[i].el };
  all[i].el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
  return `scrolled to "${String(all[i].text).replace(/\s+/g, ' ').trim().slice(0, 80)}" (${i + 1} of ${all.length})`;
}

// The controls of the page in front; those in frames of other origins (a payment box, a cookie notice,
// a player) come after the page's own, their places counted from the page's corner.
const READ = ['page_rest.js', 'page_tree.js'], DO = ['page_rest.js', 'page_ops.js'];
let numbered = { tab: 0, frames: [] };         // which frame gave which numbers: { frameId, from, to }
async function treeOf(tabId) {
  const own = await fileInFrame(tabId, 0, READ, 8000);
  if (own === undefined) throw new Error(CLOSED);
  if (!own) return null;
  const more = await inFrame(tabId, 0, () => { const T = globalThis.brepperTree; return T ? { last: T.last, others: T.others } : null; }, [], 2000);
  numbered = { tab: tabId, frames: [{ frameId: 0, from: 1, to: more ? more.last : 250 }] };
  if (!more || !more.others.length) return own;
  const page = JSON.parse(own);
  const subs = (await subFrames(tabId)).filter((f) => f.parentFrameId === 0);
  let last = more.last;
  for (const o of more.others.slice(0, 8)) {
    const i = subs.findIndex((f) => f.url === o.url || f.url.split('#')[0] === o.url.split('#')[0]);
    // (a frame that moved on since it was put in: the only one left of its kind)
    const f = i >= 0 ? subs.splice(i, 1)[0] : subs.length === 1 && more.others.length === 1 ? subs.pop() : null;
    if (!f || page.controls.length >= 300) continue;
    await inFrame(tabId, f.frameId, (n) => { globalThis.brepperFrom = n; }, [last], 1500);
    const s = await fileInFrame(tabId, f.frameId, READ, 2500);
    if (!s) continue;
    const from = last + 1;
    for (const c of JSON.parse(s).controls) {
      last = Math.max(last, c.id);
      if (c.x < o.left || c.x > o.right || c.y < o.top || c.y > o.bottom) continue;       // outside what the page shows of the frame
      page.controls.push({ ...c, x: c.x + o.x, y: c.y + o.y });
    }
    if (last >= from) numbered.frames.push({ frameId: f.frameId, from, to: last });
  }
  return JSON.stringify(page);
}
async function frameOfNumber(tabId, n) {
  const has = (frameId) => inFrame(tabId, frameId, (x) => { const T = globalThis.brepperTree; const e = T && T.numbers.get(x); return !!e && (e.isConnected || !!T.again(x)); }, [Number(n)], 2000);
  const f = numbered.tab === tabId ? numbered.frames.find((x) => n >= x.from && n <= x.to) : null;
  if (f && await has(f.frameId)) return f.frameId;
  for (const id of [0, ...(await subFrames(tabId)).map((x) => x.frameId)]) if (await has(id)) return id;
  return null;
}
async function pageOp(tab, frameId, name, args, ms) {
  if (await fileInFrame(tab.id, frameId, DO) === undefined) throw new Error(CLOSED);
  return inFrame(tab.id, frameId, (op, a) => globalThis.brepperOps[op](...a), [name, args], ms);
}
async function pageInFront(q) {
  if (q && q.hold) return heldTab(q.hold);
  const t = await frontTab();
  if (!t) throw new Error('No page is open in the browser.');
  return t;
}
// something in the page is done with a control: in the frame that holds it
async function withControl(q, op, args, ms) {
  const tab = await pageInFront(q), number = q.number;
  const frameId = await frameOfNumber(tab.id, Number(number));
  if (frameId === null) throw new Error('That is no longer on the page.');
  // A page that is left, or a frame that is taken away, by what is done there never answers: seen here, not waited for
  const doc = await frameNow(tab.id, frameId);
  let over = false, gone = false;
  const left = (async () => {
    while (!over && doc) {
      await pause(80);
      const f = await frameNow(tab.id, frameId);
      if (!f || f.documentId !== doc.documentId) { gone = true; await pause(150); return null; }      // (the answer may be on its way)
    }
    return new Promise(() => {});
  })();
  let r = null;
  try { r = await Promise.race([pageOp(tab, frameId, op, args, ms), left]); } finally { over = true; }
  if (!r && doc && !gone) { const f = await frameNow(tab.id, frameId); gone = !f || f.documentId !== doc.documentId; }
  return { tab, frameId, r, gone };
}
const frameNow = (tabId, frameId) => chrome.webNavigation.getFrame({ tabId, frameId }).catch(() => null);
// ------------------------------------------------------------------ until the page keeps still
// A page on its way into a tab, by the browser's own word: tabId -> { ready: its document is read in }
const coming = new Map();
const listening = new Set();                   // who waits for the next word
const heard = () => { for (const f of [...listening]) f(); };
const word = (ms) => new Promise((r) => {
  const f = () => { listening.delete(f); clearTimeout(t); r(); }, t = setTimeout(f, ms);
  listening.add(f);
});
const ofPages = (f) => (d) => { if (d.frameId === 0) { f(d.tabId, d); heard(); } };
chrome.webNavigation.onBeforeNavigate.addListener(ofPages((id) => coming.set(id, { ready: false })));
chrome.webNavigation.onDOMContentLoaded.addListener(ofPages((id) => coming.set(id, { ready: true })));
chrome.webNavigation.onCompleted.addListener(ofPages((id) => coming.delete(id)));
chrome.webNavigation.onErrorOccurred.addListener(ofPages((id) => coming.delete(id)));
chrome.tabs.onRemoved.addListener((id) => { coming.delete(id); heard(); });
const onItsWay = (tabId) => { const c = coming.get(tabId); return !!c && !c.ready; };

// What a page still asks its server for, from the moment a step is done in it until stop(). Only how many
// there are is known here, nothing of them is kept. Without the permission: none.
const siteOf = (u) => { try { return new URL(u).hostname.split('.').slice(-2).join('.'); } catch (e) { return ''; } };
function requestsOf(tab) {
  const open = new Map(), site = siteOf(tab.url || tab.pendingUrl);
  if (!chrome.webRequest || !tab.url || !/^https?:/.test(tab.url)) return { open: () => 0, stop() {} };
  const on = (d) => { open.set(d.requestId, { at: Date.now(), near: siteOf(d.url) === site }); };
  const off = (d) => { if (open.delete(d.requestId)) heard(); };
  const which = { urls: ['http://*/*', 'https://*/*'], tabId: tab.id, types: ['xmlhttprequest', 'sub_frame', 'script'] };
  const R = chrome.webRequest;
  R.onBeforeRequest.addListener(on, which); R.onCompleted.addListener(off, which); R.onErrorOccurred.addListener(off, which);
  return {
    // (one that stays open is a line, not an answer; what goes to others mostly only counts visitors)
    open: () => [...open.values()].filter((r) => Date.now() - r.at < (r.near ? 4000 : 400)).length,
    stop() { R.onBeforeRequest.removeListener(on); R.onCompleted.removeListener(off); R.onErrorOccurred.removeListener(off); },
  };
}

// The next page is there: its document is read in. Its documentId; null when none came after all.
async function arrived(tabId, not, end) {
  while (Date.now() < end) {
    const f = await mainFrame(tabId), new_ = f && f.documentId !== not;
    if (!f || (!new_ && !onItsWay(tabId))) return null;
    if (new_ && !onItsWay(tabId)) {
      if (!/^https?:/.test(f.url || '')) return f.documentId;
      const state = await inFrame(tabId, 0, () => document.readyState, [], 800);
      if (state && state !== 'loading') return f.documentId;
    }
    await word(60);
  }
  const f = await mainFrame(tabId);
  return f && f.documentId !== not ? f.documentId : null;
}
// Waits until what a step began is over: the next page is there, the page has drawn what came, no answer of
// its server is on the way. react, quiet, most: as in page_rest.js; page: how long the next page may take.
async function still(tabId, { frames = [0], doc, began = Date.now(), requests, react = 450, quiet = 90, most = 1600, page = 7000 }) {
  let changed = false, why = 'most', since, ready = 0, over = false, bare = false;
  const left = (async () => {
    while (!over) { if (onItsWay(tabId)) return 'left'; await word(150); }
    return null;
  })();
  try {
    while (Date.now() < began + page + 3000) {
      const f = await mainFrame(tabId);
      if (!f) return { changed: true, why: 'closed', ms: Date.now() - began };
      if (doc && (f.documentId !== doc || onItsWay(tabId))) {
        const next = await arrived(tabId, doc, began + page);
        if (next) {
          changed = true; why = 'page'; doc = next; frames = [0]; since = undefined; react = 90; quiet = 90; ready = Date.now();
          await fileInFrame(tabId, 0, 'page_rest.js', 1500);
        } else if (Date.now() >= began + page) { if (onItsWay(tabId)) { changed = true; why = 'loading'; } break; }
        if (onItsWay(tabId)) continue;
      }
      const time = Math.max(80, (ready || began) + (ready && !bare ? Math.min(most, 700) : most) - Date.now());     // (pictures push a new page about for seconds)
      const ask = Promise.all(frames.map((id) => inFrame(tabId, id, (o) => (globalThis.brepperRest ? globalThis.brepperRest.wait(o) : null), [{ react, quiet, most: time, since }], time + 4000)));
      const r = await (ready ? ask : Promise.race([ask, left]));
      if (r === 'left') { if (!onItsWay(tabId)) await word(30); continue; }
      const now = await mainFrame(tabId);
      if (!now || (doc && now.documentId !== doc)) continue;
      const own = r && r[0];
      if (r) { changed = changed || r.some((x) => x && x.changed) || (frames.length > 1 && !r[1]); why = own ? own.why : why; }
      since = own ? own.at : undefined;
      if (!own) break;
      if (ready && !own.much && !bare) { bare = true; if (own.why === 'most' && Date.now() < ready + most) continue; }     // next to nothing on it yet
      // a page that was only just read in still puts its hands on its buttons
      if (ready && own.ready !== 'complete' && Date.now() - ready < 600) { react = 60; continue; }
      // (a new page with something on it already mostly asks for more than anybody waits for)
      const long = !changed ? 5000 : ready && own.much ? 1000 : Math.max(most, 2200);
      if (!requests || !requests.open() || Date.now() > (ready || began) + long) break;
      await word(200);
      react = 140;
    }
  } finally { over = true; heard(); }
  return { changed, why: ready && why !== 'loading' ? 'page' : why, ms: Date.now() - began };
}
const FULL = { react: 1200, quiet: 150 };      // for one who does not say how long
const orders = (o, own = {}) => {
  const r = { ...(o && typeof o === 'object' ? {} : FULL), ...own };
  for (const [k, most] of [['react', 5000], ['quiet', 2000], ['most', 10000], ['page', 20000]]) if (o && Number(o[k]) > 0) r[k] = Math.min(most, Number(o[k]));
  return r;
};
// before a step that is not done here (keys): begin; after it, or after a page was opened: without
let prepared = null;
async function opRest({ begin, react, quiet, most, page, hold }) {
  const tab = await pageInFront({ hold });
  if (prepared) { clearTimeout(prepared.timer); if (begin || prepared.tab !== tab.id) { prepared.requests.stop(); prepared = null; } }
  if (begin) {
    const f = await mainFrame(tab.id);
    if (await fileInFrame(tab.id, 0, 'page_rest.js') === undefined) throw new Error(CLOSED);
    await inFrame(tab.id, 0, () => { globalThis.brepperRest.begin(null); }, [], 1000);
    prepared = { tab: tab.id, doc: f && f.documentId, began: Date.now(), requests: requestsOf(tab) };
    prepared.timer = setTimeout(() => { if (prepared) prepared.requests.stop(); prepared = null; }, 15000);
    return {};
  }
  const p = prepared, f = await mainFrame(tab.id);
  prepared = null;
  try {
    if (!p) await fileInFrame(tab.id, 0, 'page_rest.js', 3000);
    return await still(tab.id, { doc: p ? p.doc : f && f.documentId, requests: p && p.requests, ...orders({ react, quiet, most, page }) });
  } finally { if (p) p.requests.stop(); }
}
// Does a step in the page in front, or in the task's own, and waits as told; what it opened besides is waited for
// as well. While a task holds its tab only what that tab opened counts (the person may open one meanwhile), and
// the hold goes on with it.
async function andRest(q, own, step) {
  const at = await pageInFront(q), doc = await mainFrame(at.id), rest = q.rest, h = q.hold ? holdOf(q.hold) : null;
  const [shown] = h && !(await inView(at.id)) ? await chrome.tabs.query({ active: true, windowId: at.windowId }) : [];
  const born = [], add = (t) => { if (t && !born.some((b) => b.id === t.id)) born.push(t); };
  const onNew = (t) => { if (!h || t.openerTabId === at.id) add(t); };
  const onFrom = (d) => { if (h && d.sourceTabId === at.id) chrome.tabs.get(d.tabId).then(add, () => {}); };       // (a window of its own knows no opener)
  const requests = requestsOf(at), began = Date.now();
  chrome.tabs.onCreated.addListener(onNew);
  chrome.webNavigation.onCreatedNavigationTarget.addListener(onFrom);
  try {
    const { tab, frameId = 0, r, gone, more = {} } = await step();
    if (r && r.error) throw new Error(r.error);
    if (r && r.opens && !born.length) born.push(await (h ? taskTab(webAddress(r.opens), h, q.behind) : newTab(webAddress(r.opens))));
    const s = await still(tab.id, { frames: [...new Set([0, frameId])], doc: doc && doc.documentId, began, requests, ...orders(rest, { ...own, ...more }), ...(born.length ? { react: h ? 40 : 60 } : {}) });
    if (born.length) {
      if (h) await wentOn(h, at, born[0], shown);
      await arrived(born[0].id, '', began + 8000);
      await fileInFrame(born[0].id, 0, 'page_rest.js', 1500);
      const b = await mainFrame(born[0].id);
      if (b) await still(born[0].id, { doc: b.documentId, ...orders(rest), react: 120 });
      s.changed = true;
    }
    return { r, gone, tab, s: { ...s, changed: s.changed || !!gone, ms: Date.now() - began } };
  } finally { chrome.tabs.onCreated.removeListener(onNew); chrome.webNavigation.onCreatedNavigationTarget.removeListener(onFrom); requests.stop(); }
}
// The task goes on in the tab its page opened. shown: what the window showed instead of the task's tab; that is
// what it shows again, should the new one have taken its place.
async function wentOn(h, at, born, shown) {
  goesTo(h, born.id);
  const t = shown && shown.id !== at.id ? await chrome.tabs.get(born.id).catch(() => null) : null;
  if (t && t.active && t.windowId === shown.windowId) await chrome.tabs.update(shown.id, { active: true }).catch(() => {});
}
async function opClick(q) {
  const { number, name } = q;
  const { r, s } = await andRest(q, {}, () => withControl(q, 'click', [Number(number), name === undefined ? '' : String(name)], 6000));
  // no answer: the page went away under the click, which is an answer too
  if (!r && !s.changed) throw new Error('The page did not answer.');
  return { how: r ? r.how : `clicked "${name || number}"`, changed: s.changed, rest: s };
}
async function opType(q) {
  const { number, name, text, submit, add } = q;
  const { r, gone, tab, s } = await andRest(q, {}, async () => {
    const a = await withControl(q, 'type', [Number(number), name === undefined ? '' : String(name), text, submit === true, add === true], 8000);
    return { ...a, more: submit === true ? {} : { react: a.r && a.r.lists ? 900 : 1 } };
  });
  if (r) return { how: r.how, holds: r.holds, rest: s };
  const now = await chrome.tabs.get(tab.id).catch(() => null);
  if (submit && now) return { how: 'typed and sent', holds: '', rest: s };          // the page went on to the next one
  if (gone && now) return { how: 'typed, and the page went on', holds: '', rest: s };
  throw new Error('The page did not answer.');
}
async function opChoose(q) {
  const { number, option, name, exact } = q, tab = await pageInFront(q);
  const frameId = await frameOfNumber(tab.id, Number(number));
  if (frameId === null) return { how: 'not a dropdown' };
  const choose = () => pageOp(tab, frameId, 'choose', [Number(number), option, name === undefined ? '' : String(name), exact === true], 4000);
  if (!q.rest) return { how: await choose() };             // (the old way, word for word)
  let how = '';
  const { s } = await andRest(q, {}, async () => { how = await choose(); return { tab, frameId, more: /^chose/.test(String(how)) ? {} : { react: 1 } }; });
  return { how, rest: s };
}
// whom a message written here would reach, by what the page shows (page_ops.js, whom); in the frame of the control
async function opWhom({ number, hold }) {
  const tab = await pageInFront({ hold });
  const frameId = Number(number) ? await frameOfNumber(tab.id, Number(number)) : 0;
  return (await pageOp(tab, frameId === null ? 0 : frameId, 'whom', [Number(number) || 0], 3000)) || {};
}
async function opMark(q) {
  const { number, name, text } = q;
  if (Number(number)) {
    const { r } = await withControl(q, 'mark', [Number(number), name === undefined ? '' : String(name), text], 4000);
    if (!r) throw new Error('The page did not answer.');
    if (r.error) throw new Error(r.error);
    return r;
  }
  const tab = await pageInFront(q);
  let why = '';
  for (const id of [0, ...(await subFrames(tab.id)).map((x) => x.frameId)]) {       // many editors write in a frame of their own
    const r = await pageOp(tab, id, 'mark', [0, '', text], 3000).catch(() => null);
    if (r && !r.error) return r;
    why = why || (r && r.error) || '';
  }
  throw new Error(why || 'The page did not answer.');
}
async function opChange(q) {
  const { number, name, old, new: neu, every } = q;
  const args = [Number(number) || 0, name === undefined ? '' : String(name), String(old || ''), String(neu || ''), every === true];
  let r = null, why = '';
  if (args[0]) ({ r } = await withControl(q, 'change', args, 7000));
  else {
    const tab = await pageInFront(q);
    for (const id of [0, ...(await subFrames(tab.id)).map((x) => x.frameId)]) {
      r = await pageOp(tab, id, 'change', args, 7000).catch(() => null);
      if (r && !/ does not stand in a field here/.test(r.error || '')) break;
      why = why || (r && r.error) || '';
    }
  }
  if (!r) throw new Error(why || 'The page did not answer.');
  if (r.error) throw new Error(r.error);
  return r;
}
async function opMarked(q) {
  const tab = await pageInFront(q);
  for (const id of [0, ...(await subFrames(tab.id)).map((x) => x.frameId)]) {
    const r = await pageOp(tab, id, 'marked', [], 1500).catch(() => null);
    if (r && r.look) return r;
  }
  return {};
}
async function opHolds(q) {
  const { number, name } = q;
  const { r } = await withControl(q, 'holds', [Number(number), name === undefined ? '' : String(name)], 2000);
  return r || {};
}
// where words stand that something is dragged onto (page_ops.js, dropAt)
async function opDrop({ words, number, hold }) {
  const tab = await pageInFront({ hold });
  const r = await pageOp(tab, 0, 'dropAt', [String(words || ''), Number(number) || 0], 3000);
  if (!r) throw new Error('The page did not answer.');
  if (r.error) throw new Error(r.error);
  return r;
}
async function opScroll(q) {
  const { to, pages } = q;
  let r = null;
  const { s } = await andRest(q, { react: 1 }, async () => { const tab = await pageInFront(q); r = await pageOp(tab, 0, 'scroll', [String(to || 'down'), pages], 4000); return { tab }; });
  if (!r) throw new Error('The page did not answer.');
  return { ...r, rest: s };
}
// The browser's own PDF viewer shows no text to anybody: the file goes to Brepper, which reads it itself.
const PDF_MOST = 11 * 1024 * 1024;             // (as text in one message of the bridge: 16 MB)
async function opPdf(q) {
  const tab = await pageInFront(q);
  if (!/^https?:/.test(tab.url || '')) throw new Error('This is no file of a web site.');
  const r = await fetch(tab.url, { credentials: 'include', cache: 'force-cache', signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw new Error('The file could not be read.');
  if (Number(r.headers.get('content-length')) > PDF_MOST) throw new Error('The file is too large.');
  const b = new Uint8Array(await r.arrayBuffer());
  if (b.length > PDF_MOST) throw new Error('The file is too large.');
  if (!String.fromCharCode(...b.subarray(0, 1024)).includes('%PDF')) throw new Error('This is no PDF.');
  const parts = [];
  for (let i = 0; i < b.length; i += 0x8000) parts.push(String.fromCharCode(...b.subarray(i, i + 0x8000)));
  return { url: tab.url, pdf: btoa(parts.join('')) };
}
async function opText({ max, hold }) {
  const tab = await pageInFront({ hold }), r = await pageOp(tab, 0, 'text', [max], 8000);
  if (!r) throw new Error('The page did not answer.');
  return hold ? { ...r, place: await placeOf(tab) } : r;
}
// The browser gives the timers of a page nobody sees only once a second, and once a minute after a while. The ones
// of this worker keep their time: page_rest.js and page_ops.js let it count for them there.
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || msg.t !== 'beat' || sender.id !== chrome.runtime.id) return false;
  setTimeout(() => reply(true), Math.min(1000, Math.max(0, Number(msg.ms) || 0)));
  return true;
});

// What "Brepper Do it" answered, word for word.
async function doIt(req) {
  const tab = req.hold ? await heldTab(req.hold) : await frontTab();
  if (!tab) return { error: 'no page in front' };
  if (req.op === 'tree') return { tree: await treeOf(tab.id), rests: true, ...(req.hold ? { place: await placeOf(tab) } : {}) };       // (rests: its steps wait by themselves, see still())
  if (req.op === 'choose') return opChoose(req);
  if (req.op === 'find') return { how: await inFrame(tab.id, 0, look, [req.text, true]) };
  if (req.op === 'where') return { at: await inFrame(tab.id, 0, look, [req.text, false]) };
  if (req.op === 'pointer_reset') return { at: await inFrame(tab.id, 0, () => { window.__brepperAt = null; return null; }) };
  if (req.op === 'pointer') return { at: await inFrame(tab.id, 0, () => window.__brepperAt || null) };
  return { error: 'unknown request' };
}
