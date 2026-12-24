// Tabs and windows: what show.js, ops.js and bridge.js need of them. Only http and https addresses are
// ever opened, whoever asks.

const pause = (ms) => new Promise((r) => setTimeout(r, ms));
const within = (p, ms, else_ = null) => Promise.race([p, pause(ms).then(() => else_)]);

function webAddress(u) {
  try { const x = new URL(String(u || '').trim()); return x.protocol === 'http:' || x.protocol === 'https:' ? x.href : null; } catch (e) { return null; }
}
// The same page? Without the fragment (but for apps that route by it), "www.", http or https, a slash at the
// end, the order of the query, and what only counts visitors, names the session or lets somebody pass once
// (Brepper keeps no address with these: recall_address.py, the same rules).
const COUNTS = /^(utm_\w+|mtm_\w+|pk_\w+|piwik_\w+|itm_\w+|fbclid|gclid|gclsrc|gbraid|wbraid|msclkid|dclid|yclid|twclid|ttclid|srsltid|mc_[ce]id|igshid|igsh|si|ref_src|ref_url|_ga|_gl|_hsenc|_hsmi|mkt_tok|cmpid|wt_\w+|sc_camp\w*|vero_id|oly_\w+_id|(__)?cf_chl_\w+)$/i;
const SESSION = /^((php|j|asp|cf)?sess(ion)?_?(id)?|aspsessionid\w*|oscsid|zenid|cftoken|sid)$/i, RANDOM = /^([0-9a-f]{24,}|(?=.*\d)(?=.*[a-z])[a-z0-9]{26,})$/i;
function passes(k, v) {
  if (COUNTS.test(k) || (SESSION.test(k) && RANDOM.test(v))) return true;
  for (const part of v.includes('eyJ') ? v.split('.').slice(0, 2) : []) {       // JSON in base64 that says when it ends
    try {
      const end = JSON.parse(atob(part.replace(/-/g, '+').replace(/_/g, '/'))).exp;
      if (typeof end === 'number') return (end > 1e11 ? end / 1000 : end) < Date.now() / 1000 + 2 * 86400;
    } catch (e) { /* something else */ }
  }
  return false;
}
function pageKey(u) {
  try {
    const x = new URL(u);
    if (!/^https?:$/.test(x.protocol)) return null;
    const q = [...x.searchParams].filter(([k, v]) => !passes(k, v)).map(([k, v]) => k + '=' + v).sort().join('&');
    return x.host.replace(/^www\./, '') + x.pathname.replace(/;(jsessionid|phpsessid)=[^/;]*/i, '').replace(/\/+$/, '') + (q ? '?' + q : '') + (/^#!?\//.test(x.hash) ? x.hash : '');
  } catch (e) { return null; }
}
const samePage = (a, b) => { const k = pageKey(a); return !!k && k === pageKey(b); };

async function frontTab() {
  let [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) {
    const w = await chrome.windows.getLastFocused({ windowTypes: ['normal'] }).catch(() => null);
    if (w) [tab] = await chrome.tabs.query({ active: true, windowId: w.id });
  }
  return tab && tab.id !== undefined ? tab : null;
}
async function tabOf(id, hold) {
  if (id === undefined || id === null) {
    if (hold) return heldTab(hold);
    const t = await frontTab();
    if (!t) throw new Error('No page is open in the browser.');
    return t;
  }
  const t = await chrome.tabs.get(Number(id)).catch(() => null);
  if (!t) throw new Error('That tab is closed.');
  return t;
}
async function toFront(tab) {
  await chrome.tabs.update(tab.id, { active: true }).catch(() => {});
  await chrome.windows.update(tab.windowId, { focused: true }).catch(() => {});
}
async function newTab(url) {
  const w = await chrome.windows.getLastFocused({ windowTypes: ['normal'] }).catch(() => null);
  if (w && w.id !== undefined) {
    const t = await chrome.tabs.create({ url, active: true, windowId: w.id });
    await chrome.windows.update(w.id, { focused: true }).catch(() => {});
    return t;
  }
  const n = await chrome.windows.create({ url, focused: true });
  return n.tabs && n.tabs[0] ? n.tabs[0] : (await chrome.tabs.query({ windowId: n.id }))[0];
}
// ------------------------------------------------------------------ the tab of a task
// A task of "Do it" keeps its tab while the person looks at another one. `hold` pins a tab and answers a key; a
// request that brings this key (`hold`) is for the pinned tab, every other one for the tab in front, as ever. The
// tab a task opens takes the place of the one it was in. `let_go` ends it, and a quarter of an hour in which
// nobody asked. A key whose tab is closed, or that is over, is an error and never means the tab in front: what was
// meant for the task's page must not happen in the person's.
const holds = new Map();                       // key -> { tab: its id, null: none yet, at: when it was last asked for, trail: the tabs before }
const HELD_MS = 15 * 60 * 1000, BY_US_MS = 2500;
function goesTo(h, id) { if (h.tab !== null && h.tab !== id) h.trail = [...h.trail.filter((t) => t !== id), h.tab].slice(-5); h.tab = id; }
function holdOf(key) {
  const h = holds.get(String(key));
  if (!h || Date.now() - h.at > HELD_MS) { holds.delete(String(key)); throw new Error('The tab of this task is no longer held.'); }
  h.at = Date.now();
  return h;
}
async function heldTab(key) {
  const h = holdOf(key);
  if (h.tab === null) throw new Error('No page is open in the browser.');
  return tabOf(h.tab);
}
chrome.tabs.onReplaced.addListener((now, was) => { for (const h of holds.values()) if (h.tab === was) h.tab = now; });
// A window for signing in that closes itself after our click: the task is again in the tab it came from. One that
// closes at any other time was closed by the person.
chrome.tabs.onRemoved.addListener((id) => {
  for (const h of holds.values()) { h.trail = h.trail.filter((t) => t !== id); if (h.tab === id && h.trail.length && Date.now() - h.at < BY_US_MS) h.tab = h.trail.pop(); }
});
// Does the person see this tab: is it the one its window shows, and the window the one in front?
async function inView(id) {
  const t = await chrome.tabs.get(id).catch(() => null);
  const w = t && t.active ? await chrome.windows.get(t.windowId).catch(() => null) : null;
  return !!w && w.focused && w.state !== 'minimized';
}
const placeOf = async (t) => ({ tab: t.id, window: t.windowId, title: t.title || '', url: t.url || t.pendingUrl || '', active: !!t.active, front: await inView(t.id) });
// How a page of the task comes: in front of everything, while the task's own tab is what the person sees; else
// `behind` it all: 'window' leaves the window where it is (the page shows in it only where the task's tab did),
// 'tab' leaves the tab the window shows as well. A caller that does not say leaves it to what is seen now.
async function comes(h, behind) {
  const from = h.tab === null ? null : await chrome.tabs.get(h.tab).catch(() => null);
  if (behind === undefined || behind === null) behind = from && await inView(from.id) ? false : 'window';
  return { from, front: !behind, shows: !!behind && behind !== 'tab' && !!from && from.active && !(await inView(from.id)) };
}
async function taskTab(url, h, behind) {
  const { from, front, shows } = await comes(h, behind);
  const w = from || front ? null : await chrome.windows.getLastFocused({ windowTypes: ['normal'] }).catch(() => null);
  const t = front || (!from && !w) ? await newTab(url)
    : await chrome.tabs.create({ url, active: shows, windowId: from ? from.windowId : w.id, ...(from ? { openerTabId: from.id, index: from.index + 1 } : {}) });
  goesTo(h, t.id);
  return t;
}
async function taskTo(t, h, behind) {
  const { from, front, shows } = await comes(h, behind);
  goesTo(h, t.id);
  if (front) return toFront(t);
  if (shows && from.windowId === t.windowId) await chrome.tabs.update(t.id, { active: true }).catch(() => {});
  else if (t.discarded) await chrome.tabs.reload(t.id).catch(() => {});       // (put away to save memory: it has no page until it is shown)
}
// tab: that one, none: the task has no page yet, else the one in front
async function opHold({ tab, none }) {
  const t = none === true ? null : await tabOf(tab), key = crypto.randomUUID();
  holds.set(key, { tab: t ? t.id : null, at: Date.now(), trail: [] });
  if (holds.size > 20) holds.delete(holds.keys().next().value);
  return { hold: key, ...(t ? await placeOf(t) : {}) };
}
async function opLetGo({ hold }) { return { held: holds.delete(String(hold)) }; }
// where the task's tab is now: `active` it is the one its window shows, `front` the person sees it
const opHeld = async ({ tab, hold }) => placeOf(await tabOf(tab, hold));

// open tabs that show one of these pages, the one used last first
async function tabsWith(url) {
  const key = pageKey(url);
  const all = key ? (await chrome.tabs.query({})).filter((t) => pageKey(t.pendingUrl || t.url || '') === key) : [];
  return all.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0));
}

// Main documents that could not be loaded: tabId -> { url, error, at }
const failed = new Map();
chrome.webNavigation.onErrorOccurred.addListener((d) => {
  if (d.frameId !== 0 || /ERR_ABORTED/.test(d.error || '')) return;       // (aborted: a download, or the next page came first)
  failed.set(d.tabId, { url: d.url, error: d.error, at: Date.now() });
  if (failed.size > 100) failed.delete(failed.keys().next().value);
});
chrome.webNavigation.onBeforeNavigate.addListener((d) => { if (d.frameId === 0) failed.delete(d.tabId); });
chrome.tabs.onRemoved.addListener((id) => failed.delete(id));

const mainFrame = (tabId) => chrome.webNavigation.getFrame({ tabId, frameId: 0 }).catch(() => null);
// Waits until the tab shows a page (its document is there and read in, or for long enough), after `not`,
// the document it showed before. How far it came: 'complete' | 'interactive' | 'loading' | 'failed'
async function loaded(tabId, ms, not) {
  const end = Date.now() + ms;
  let ready = 0;
  while (Date.now() < end) {
    if (failed.has(tabId)) return 'failed';
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t) throw new Error('That tab is closed.');
    const f = await mainFrame(tabId);
    if (f && f.documentId !== not && /^https?:/.test(f.url || '')) {
      if (t.status === 'complete') return 'complete';
      const state = await within(chrome.scripting.executeScript({ target: { tabId }, injectImmediately: true, func: () => document.readyState }).then((r) => r[0] && r[0].result, () => null), 1000);
      if (state === 'interactive' || state === 'complete') { if (!ready) ready = Date.now(); else if (Date.now() - ready > 500) return state; }
    } else if (f && f.documentId !== not && t.status === 'complete' && t.url && t.url !== 'about:blank') return 'complete';     // a page of the browser itself
    await pause(80);
  }
  return ready ? 'interactive' : 'loading';
}
const told = async (tabId) => { const t = await tabOf(tabId); return { tab: t.id, url: t.url || t.pendingUrl || '', title: t.title || '' }; };

// Runs a function in one frame of a tab (or in all: one answer per frame). null: the page went away
// meanwhile, or is closed to extensions.
async function inFrame(tabId, frameId, func, args = [], ms = 10000) {
  const r = await within(chrome.scripting.executeScript({ target: { tabId, frameIds: [frameId] }, injectImmediately: true, func, args }).catch(() => null), ms);
  return r && r[0] && r[0].result !== undefined ? r[0].result : null;
}
async function fileInFrame(tabId, frameId, file, ms = 5000) {
  const r = await within(chrome.scripting.executeScript({ target: { tabId, frameIds: [frameId] }, injectImmediately: true, files: [].concat(file) }).then((x) => x || [], () => null), ms);
  return r ? (r[0] ? r[0].result : null) : undefined;            // undefined: it could not run there
}
// the frames of a tab below its page that can be read
async function subFrames(tabId) {
  const fs = await chrome.webNavigation.getAllFrames({ tabId }).catch(() => null) || [];
  return fs.filter((f) => f.frameId !== 0 && !f.errorOccurred && (!f.documentLifecycle || f.documentLifecycle === 'active'));
}

// ------------------------------------------------------------------ what Brepper may ask about tabs
async function opTabs() {
  const front = await frontTab();
  return { tabs: (await chrome.tabs.query({})).map((t) => ({ tab: t.id, window: t.windowId, title: t.title || '', url: t.url || t.pendingUrl || '',
    active: !!front && t.id === front.id, audible: !!t.audible })) };
}
async function opOpen({ url, reuse, wait, hold, behind }) {
  const u = webAddress(url), h = hold ? holdOf(hold) : null;
  if (!u) throw new Error('Only web addresses are opened.');
  if (reuse) {
    const [t] = await tabsWith(u);
    if (t) { await (h ? taskTo(t, h, behind) : toFront(t)); await loaded(t.id, 4000); return told(t.id); }
  }
  const t = await (h ? taskTab(u, h, behind) : newTab(u));
  const how = await loaded(t.id, Math.min(30, Number(wait) || 8) * 1000);
  if (how === 'failed') { const e = failed.get(t.id); throw new Error(/NAME_NOT_RESOLVED/.test(e.error) ? 'There is no such address.' : 'The page could not be loaded.'); }
  return told(t.id);
}
// (was: the tab that window showed before. quiet: that one is given back: its window shows it, wherever the window is)
async function opActivate({ tab, hold, behind, quiet }) {
  const t = await tabOf(tab, hold), [was] = await chrome.tabs.query({ active: true, windowId: t.windowId });
  if (quiet === true) await chrome.tabs.update(t.id, { active: true });
  else if (hold) await taskTo(t, holdOf(hold), behind); else await toFront(t);
  return { ...(await told(t.id)), ...(was ? { was: was.id } : {}) };
}
async function opClose({ tab, hold }) {
  const t = await tabOf(tab, hold);
  await chrome.tabs.remove(t.id);
  return { tab: t.id, url: t.url || '', title: t.title || '' };
}
async function moved({ tab, hold }, go, none, ms = 8000) {
  const t = await tabOf(tab, hold), f = await mainFrame(t.id), was = t.url;
  try { await go(t.id); } catch (e) { throw new Error(none); }
  // a step inside an app keeps the document: its address changes then
  const end = Date.now() + ms;
  for (;;) {
    await pause(60);
    const n = await chrome.tabs.get(t.id).catch(() => null), g = await mainFrame(t.id);
    if (!n) throw new Error('That tab is closed.');
    if ((g && f && g.documentId !== f.documentId) || (n.url !== was && n.status === 'complete')) break;
    // (nothing is even on its way)
    if (Date.now() > end || (Date.now() > end - ms + 1500 && n.status === 'complete' && !n.pendingUrl)) throw new Error(none);
  }
  await loaded(t.id, 6000);
  return told(t.id);
}
const opReload = (q) => moved(q, (id) => chrome.tabs.reload(id), 'The page could not be loaded again.');
// By the page's own history: the browser's back button leaves out pages the person never clicked in, and a
// page Brepper came through counts as one.
const step = (id, n) => chrome.scripting.executeScript({ target: { tabId: id }, injectImmediately: true, func: (k) => history.go(k), args: [n] });
const opBack = (q) => moved(q, (id) => step(id, -1).catch(() => chrome.tabs.goBack(id)), 'There is no page before this one.');
const opForward = (q) => moved(q, (id) => step(id, 1).catch(() => chrome.tabs.goForward(id)), 'There is no page after this one.');
