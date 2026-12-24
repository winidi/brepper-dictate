// "Show me the place": opens the page a passage was read on, finds the passage, brings it into view and
// marks it. The page's side is show_page.js; this one opens and waits, decides where to look next and
// gives the answer:
//   exact    the passage stands there, marked, and can really be seen (looked at after scrolling)
//   close    the nearest passage is marked: some words changed, or only the lines around it are left
//   blocked  something lies over the page (a cookie notice, a sign-in, a robot check). The mark is set where
//            it can be; the tab is watched, and when the way is free within three minutes, it is shown then
//   gone     the page is open, but the passage is not on it any more
// `why` says more where there is more to say: 'dialog', 'consent', 'check', 'sign-in', 'hidden', 'error'.

// (inserted as AUTHOR: a ::highlight rule of origin USER is computed by Chrome 158, but never painted)
const SHOW_CSS = [
  ['#ffd23f', '#111'], ['#ffdb66', '#111'], ['#ffe694', '#111'], ['rgba(255,214,79,.45)', 'currentcolor'], ['rgba(255,214,79,.2)', 'currentcolor'],
].map(([b, c], i) => `::highlight(brepper-spot-${i}){background-color:${b} !important;color:${c} !important;`
  + (c === 'currentcolor' ? '' : `-webkit-text-fill-color:${c} !important;text-shadow:none !important;`) + '}').join('\n');
const SCROLL_MS = 11000;          // at most this long is searched further down in a list or feed
const AGAIN_MS = 180000;          // so long a tab whose page was covered is watched

let showNumber = 0;               // a new request ends the one before
const styled = new Set();         // documents that have the colours of the mark
const LATE_MS = 60000;
const bareAddress = (u) => String(u || '').split('#')[0];
const waitingFor = new Map();     // tabId -> { req, addrs, until, busy }

const theirs = (req) => ({ quote: req.quote, lines: req.lines });
// One look in one frame (show_page.js is put in when it is not there yet). null: nothing to look at (yet)
async function lookIn(tabId, frameId, req, more = {}, ms = 6000) {
  const ask = () => inFrame(tabId, frameId, (r) => {
    const s = globalThis.brepperShow;
    if (!s || !s.alive()) return { missing: true };
    return s.look(r);
  }, [{ ...theirs(req), ...more }], ms);
  let r = await ask();
  if (r && r.missing) {
    if (await fileInFrame(tabId, frameId, 'show_page.js') === undefined) return null;
    r = await ask();
  }
  return r && !r.missing ? r : null;
}
const pageDo = (tabId, frameId, name, args, ms = 8000) => inFrame(tabId, frameId, (n, a) => (globalThis.brepperShow ? globalThis.brepperShow[n](...a) : null), [name, args], ms);
async function colours(tabId, frame) {
  if (!frame || styled.has(frame.documentId)) return;
  const target = { tabId, documentIds: [frame.documentId] };
  await within(chrome.scripting.insertCSS({ target, css: SHOW_CSS, origin: 'AUTHOR' }).then(() => {
    styled.add(frame.documentId);
    if (styled.size > 300) styled.delete(styled.values().next().value);
  }, () => {}), 2000);
}
// Marks what the last look in a frame found; in a frame below the page, the page around it follows.
async function placeIn(tabId, frameId, req) {
  let frame = await chrome.webNavigation.getFrame({ tabId, frameId }).catch(() => null);
  const page = await mainFrame(tabId);
  await colours(tabId, frame);
  const r = await pageDo(tabId, frameId, 'place', [theirs(req)]);
  if (r && page) r.page = page.documentId;
  if (!r || !r.how || !frame || frameId === 0) return r;
  r.frameId = frameId;
  let rect = r.rect, share = 1, out = false;
  const all = await chrome.webNavigation.getAllFrames({ tabId }).catch(() => null) || [];
  while (frame && frame.parentFrameId >= 0) {
    const up = frame.parentFrameId, url = frame.url;
    const own = all.filter((f) => f.parentFrameId === up);
    const index = own.findIndex((f) => f.url === url);
    if (await inFrame(tabId, up, () => !globalThis.brepperShow || !globalThis.brepperShow.alive(), [], 1500)) await fileInFrame(tabId, up, 'show_page.js');
    const p = await pageDo(tabId, up, 'placeFrame', [url, index, rect]);
    if (p) { share = Math.min(share, p.share); out = out || p.out; if (p.rect) rect = p.rect; }
    frame = all.find((f) => f.frameId === up);
  }
  return share < 0.5 && r.how !== 'blocked' ? { ...r, ...(out ? { how: 'close', why: 'hidden' } : { how: 'blocked', why: 'dialog' }) } : r;
}
// The last look, when the page has come to rest (see hold in show_page.js)
async function settled(tabId, req, r, live) {
  if (r.how !== 'exact' && r.how !== 'close') return r;
  if (!r.frameId) {
    const h = await pageDo(tabId, 0, 'hold', [3500], 6000);
    // no answer: the page went on to another one meanwhile (a sign-in, another address of it), and that is looked at
    for (let i = 0; i < 20; i++) {
      const now = await mainFrame(tabId);
      if (now && r.page && now.documentId !== r.page) return searchTab(tabId, req, { until: Date.now() + 8000, live });
      if (h) break;
      await pause(100);
    }
    return h ? { ...r, ...h } : r;
  }
  const young = async () => (await inFrame(tabId, 0, () => performance.now(), [], 1000) || 9999) < 2300;
  if (!await young()) return r;
  for (let i = 0; i < 20 && await young(); i++) await pause(120);
  const again = await placeIn(tabId, r.frameId, req);
  return again && again.how ? { ...r, ...again } : r;
}
// the best look in the frames below the page
async function lookBelow(tabId, req, more) {
  const fs = (await subFrames(tabId)).slice(0, 14);
  const rs = await Promise.all(fs.map((f) => lookIn(tabId, f.frameId, req, more, 1800).then((r) => ({ f: f.frameId, r }), () => null)));
  let best = null;
  for (const x of rs) {
    if (!x || !x.r || !x.r.how) continue;
    const v = (x.r.how === 'exact' ? 2 : x.r.share) + (x.r.laid ? 1 : 0) + Math.min(5, x.r.lines) / 10;
    if (!best || v > best.v) best = { ...x, v };
  }
  return best;
}

// Looks for the passage in a tab until it is marked, or the page has come to rest without it.
// opts: { until, live() (false: a newer request), quick (an open tab: only what stands there now) }
async function searchTab(tabId, req, opts) {
  const start = Date.now();
  let doc = null, first = 0, scrolled = false, below = 0, best = null, hidden = 0;
  while (Date.now() < opts.until && opts.live()) {
    if (failed.has(tabId)) return { how: 'gone', why: 'error', error: failed.get(tabId).error };
    const f = await mainFrame(tabId);
    if (!f) { if (!(await chrome.tabs.get(tabId).catch(() => null))) throw new Error('That tab is closed.'); await pause(100); continue; }
    if (!/^https?:/.test(f.url || '')) { if (f.url && !/^about:/.test(f.url)) return { how: 'gone', why: 'error' }; await pause(60); continue; }
    if (f.documentId !== doc) { doc = f.documentId; first = Date.now(); scrolled = false; }       // (the page went on to another)
    const top = await lookIn(tabId, 0, req);
    if (!top) { if (opts.quick && Date.now() - start > 1500) return null; await pause(120); continue; }
    if (top.how === 'exact' && top.laid) {
      const r = await placeIn(tabId, 0, req);
      if (r && r.how === 'close' && r.why === 'hidden' && Date.now() - first < 2500) { best = r; await pause(300); continue; }
      if (r && r.how) return r;
    }
    // a page still at work: its text may come any moment
    const age = Date.now() - first;
    // (with little text yet, more is still to come: an app that asks its server first)
    const young = age < 1500 || (top.chars < 1500 && age < 4500 && top.quiet < 2500);
    const rest = (top.ready === 'complete' && !young && (top.quiet > 900 || age > 5000)) || (top.ready === 'interactive' && !young && (top.quiet > 2500 || age > 9000)) || age > 14000;
    if (top.ready !== 'loading' && (rest || Date.now() - below > 900)) {
      below = Date.now();
      const sub = await lookBelow(tabId, req);
      if (sub && sub.r.how === 'exact' && sub.r.laid) { const r = await placeIn(tabId, sub.f, req); if (r && r.how && r.how !== 'close') return r; best = best || r; }
    }
    if (!rest) { if (opts.quick && Date.now() - start > 2500) return null; await pause(top.ms > 60 ? 300 : 150); continue; }
    // the page has come to rest. Folded away?
    if (top.how === 'exact' && !top.laid && hidden++ < 1) {
      const r = await placeIn(tabId, 0, req);
      if (r && r.how && r.how !== 'close') return r;
      if (r && r.how) best = r;
    }
    if (opts.quick) return best && best.how === 'exact' ? best : null;
    const near = await lookIn(tabId, 0, req, { close: true });
    // further down: lists that hold only the rows in view, feeds and comments that load on the way
    if (!scrolled && near && near.more && top.how !== 'exact') {
      scrolled = true;
      const stop = Math.min(opts.until - 2500, Date.now() + SCROLL_MS);
      let same = 0;
      // a notice over most of the window: whatever is found below would lie under it. Said at once; the search
      // down the page comes when it is closed (watchTab)
      const under = async () => { const w = await pageDo(tabId, 0, 'what', [], 2000); return w && w.why === 'dialog' ? { how: 'blocked', why: w.why, over: w.over, bare: true } : null; };
      for (let n = 0, ends = 0; n < 60 && ends < 2 && Date.now() < stop && opts.live(); n++) {
        if (n % 6 === 0) { const w = await under(); if (w) { await pageDo(tabId, 0, 'step', ['back'], 2000); return w; } }
        // three windows further and nothing has changed: the page holds all it has, only its end is left
        const s = await pageDo(tabId, 0, 'step', [same === 3 ? 'end' : 'on'], 3000);
        if (!s) break;
        const l = await lookIn(tabId, 0, req);
        same = s.changed ? 0 : same + 1;
        if (l && l.how === 'exact' && l.laid) { const r = await placeIn(tabId, 0, req); if (r && r.how && r.how !== 'close') return r; }
        if (s.person) break;                // the person scrolls by themselves now
        ends = s.end ? ends + 1 : 0;
      }
      if (!opts.live()) break;
      const l = await lookBelow(tabId, req);
      if (l && l.r.how === 'exact' && l.r.laid) { const r = await placeIn(tabId, l.f, req); if (r && r.how && r.how !== 'close') return r; }
      await pageDo(tabId, 0, 'step', ['back'], 2000);
      if (Date.now() < opts.until - 1500) { await pause(150); }
    }
    // closed shadow roots on ordinary elements, then the nearest passage, on the page or in a frame
    const deep = await lookIn(tabId, 0, req, { deep: true, close: true });
    if (deep && deep.how === 'exact' && deep.laid) { const r = await placeIn(tabId, 0, { ...req, deep: true }); if (r && r.how && r.how !== 'close') return r; }
    const sub = await lookBelow(tabId, req, { close: true });
    if (sub && sub.r.laid && sub.r.share > (deep && deep.how ? deep.share : 0) + 0.1) { const r = await placeIn(tabId, sub.f, req); if (r && r.how) return { ...r, share: sub.r.share }; }
    if (deep && deep.how) {
      const r = await placeIn(tabId, 0, { ...req, close: true });
      if (r && r.how) return { ...r, share: r.share_words };
    }
    if (best && best.how) return best;
    const w = await pageDo(tabId, 0, 'what', [], 3000);
    return w && w.why ? { how: 'blocked', why: w.why, over: w.over, bare: true } : { how: 'gone' };
  }
  if (best && best.how) return best;
  if (!opts.live()) return { how: 'gone', why: 'newer' };
  const w = await pageDo(tabId, 0, 'what', [], 2000);
  return w && w.why ? { how: 'blocked', why: w.why, over: w.over, bare: true } : { how: 'gone', why: w ? '' : 'error' };
}

// The mark of the show before, wherever on the page it is: it would pull the page back to its own place.
async function unmark(tabId) {
  const fs = await chrome.webNavigation.getAllFrames({ tabId }).catch(() => null) || [];
  await Promise.all(fs.slice(0, 40).map((f) => pageDo(tabId, f.frameId, 'clear', [], 800).catch(() => null)));
}

async function opShow(a) {
  const mine = ++showNumber;
  const t0 = Date.now(), live = () => mine === showNumber;
  const until = t0 + Math.min(90, Math.max(5, Number(a.wait) || 25)) * 1000;
  const req = { quote: String(a.quote || '').slice(0, 20000), lines: (Array.isArray(a.lines) ? a.lines : []).slice(0, 24).map((x) => String(x).slice(0, 800)) };
  const addrs = [];
  for (const u of [a.link, a.url, a.at].map(webAddress)) if (u && !addrs.some((x) => samePage(x, u))) addrs.push(u);
  if (!addrs.length) throw new Error('Only web addresses are opened.');
  const answer = async (tab, first) => {
    const marked = Date.now() - t0;                  // from here on the person sees it; the last look only decides what is said
    const r = live() ? await settled(tab, req, first, live) : first;
    const t = await chrome.tabs.get(tab).catch(() => null);
    if (r.how === 'blocked' && live()) { const w = { req, until: Date.now() + AGAIN_MS }; waitingFor.set(tab, w); if (r.bare) watchTab(tab, w); }
    // a notice can come after the answer, and answering it loads some pages again: the same address, soon, once
    else if (r.how === 'exact' && live() && t) waitingFor.set(tab, { req, until: Date.now() + LATE_MS, same: bareAddress(t.url) });
    return { how: r.how, tab, url: t ? t.url || t.pendingUrl || '' : '', text: r.text || '', ...(r.why ? { why: r.why } : {}), ...(r.over ? { over: r.over } : {}), marked, ms: Date.now() - t0 };
  };
  waitingFor.clear();
  if (!req.quote.trim()) { const o = await opOpen({ url: addrs[0], reuse: true }); return { how: 'gone', tab: o.tab, url: o.url, text: '', why: 'no text', ms: Date.now() - t0 }; }
  // it stands on a page that is open already: no new tab
  for (const u of addrs) {
    for (const t of (await tabsWith(u)).slice(0, 2)) {
      if (t.discarded) continue;
      await toFront(t);
      await unmark(t.id);
      const r = await searchTab(t.id, req, { until: Math.min(until, Date.now() + 4000), live, quick: true });
      if (r && (r.how === 'exact' || r.how === 'blocked')) return answer(t.id, r);
    }
  }
  let tab = null, best = null;
  for (const u of addrs) {
    if (!live() || (best && until - Date.now() < 4000)) break;
    if (tab === null) tab = (await newTab(u)).id;
    else {
      const f = await mainFrame(tab);
      failed.delete(tab);
      await chrome.tabs.update(tab, { url: u });
      for (let i = 0; i < 60 && !failed.has(tab); i++) { const g = await mainFrame(tab); if (g && f && g.documentId !== f.documentId) break; await pause(80); }
    }
    const last = u === addrs[addrs.length - 1];
    const r = await searchTab(tab, req, { until: last ? until : Math.min(until - 6000, Date.now() + 18000), live });
    if (r.how === 'exact' || r.how === 'blocked' || (r.how === 'close' && r.share >= 0.75)) return answer(tab, r);
    if (!best || (r.how === 'close' && best.r.how !== 'close')) best = { r, u };
    if (last && best.u !== u && best.r.how === 'close' && until - Date.now() > 3000) {        // the page before held more of it
      await chrome.tabs.update(tab, { url: best.u });
      await pause(300);
      return answer(tab, await searchTab(tab, req, { until, live }));
    }
    if (last) return answer(tab, best.r.how === 'close' ? best.r : r);
  }
  return answer(tab, best ? best.r : { how: 'gone' });
}

// The person answered the cookie notice or passed the check, and the page came (again), or its text came only
// then: now it is shown.
function showNow(tabId, w) {
  if (w.busy || waitingFor.get(tabId) !== w) return;
  if (Date.now() > w.until) { waitingFor.delete(tabId); return; }
  w.busy = true;
  const mine = showNumber;
  searchTab(tabId, w.req, { until: Date.now() + 15000, live: () => mine === showNumber && waitingFor.get(tabId) === w })
    .then((r) => { if (r && (r.how === 'exact' || r.how === 'close') && waitingFor.get(tabId) === w) waitingFor.delete(tabId); }, () => {})
    .finally(() => { w.busy = false; });
}
chrome.webNavigation.onDOMContentLoaded.addListener((d) => {
  const w = d.frameId === 0 ? waitingFor.get(d.tabId) : null;
  if (w && w.same && bareAddress(d.url) !== w.same) waitingFor.delete(d.tabId);     // the person went on
  else if (w) showNow(d.tabId, w);
});
// nothing was marked under the notice: looked for once when it is closed
async function watchTab(tabId, w) {
  while (waitingFor.get(tabId) === w && Date.now() < w.until) {
    await pause(1500);
    if (w.busy) continue;
    const now = await pageDo(tabId, 0, 'what', [], 2000);
    if (now && !now.why) { showNow(tabId, w); return; }
  }
}
chrome.tabs.onRemoved.addListener((id) => waitingFor.delete(id));
