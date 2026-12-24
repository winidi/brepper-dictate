// Mitlesen background. mitlesen.js runs in every frame and reads its own document; this script
// decides whether a document may be read at all, attaches what it read to the session of the
// tab's page, and, when a local port is set, posts every batch to a program on this computer:
// http://127.0.0.1:<port>/ingest. It sends nothing anywhere else.
//
// Every decision rests on what the browser reports about the sender (tab, frame, document, the
// frame's current address, its ancestors, the tab that opened it), never on what the content
// script claims. Settings live in chrome.storage.local, which content scripts cannot read or write.

importScripts('typed.js');               // the memory of typed text and its tests, shared with mitlesen.js
const TY = mitlesenTyped;

// Which background runs: raised by hand with each round. Every POST names it beside the manifest's
// version (`ext`), because after a browser restart with replaced files an old background can keep
// running from the service-worker cache beside a new manifest and new content scripts.
// (Brepper) build.json holds the same number: Brepper compares the build that runs with its own copy.
const BUILD = '26';
const EXT_INFO = { version: chrome.runtime.getManifest().version, build: BUILD };

const CAP = 20000;                       // characters per record (mitlesen.js splits longer texts)
const OUTBOX_CHARS = 3e6;                // undelivered batches kept across a service worker restart
const BLOCKED_ORIGIN_MS = 30 * 60 * 1000;
const KINDS = new Set(['stamp', 'word', 'title', 'card', 'id']);

// ------------------------------------------------------------------ settings
// recordTyped (v2.7): what the person types is recorded (marked) unless the owner switched it off;
// absent means on. Off is the behaviour of v2.6: typed text and its copies are never recorded.
// readSecretPages (v2.7): documents with a password or card field are read like any other (the
// secret fields themselves never); absent means on. Off: the rules of v2.2 (unread while the field
// is there, a card field keeps the tab unread).
// readCategories (v2.7): which categories of the built-in list the owner wants recorded, as
// { "<category>": true|false, "*": true|false }. A category named holds its value; one not named
// takes the value of "*"; without either, the category's shipped "read" in blocklist.json (absent:
// false). A category that is read is not in force (its pages are read like any other, and their
// records carry its name as `category`); the user's own list is always in force.
// (Brepper) recall: Brepper said that Recall is on. Absent means off: without it nothing is read.
const settings = { sinkPort: null, recall: false, paused: false, testHooks: false, recordTyped: true, readSecretPages: true, readCategories: {}, user: [] };
// The built-in list by category, in the file's order: { key, patterns, read (shipped), always }.
// always: the stand-in list when the file cannot be read, never switched off.
let builtinCats = [];
// readCats: the categories read now, in the file's order, { key, res }, for the label of records
let lists = { sources: [], res: [], broken: [], brokenCount: 0, readCats: [] };

// The port must be an integer port; anything else means "no port".
function validPort(v) {
  if (typeof v === 'number' && Number.isInteger(v) && v >= 1 && v <= 65535) return v;
  if (typeof v === 'string' && /^\d{1,5}$/.test(v) && +v >= 1 && +v <= 65535) return +v;
  return null;
}
// An entry of the user's own list made only of letters, digits, dots, hyphens and `*`, with at
// least one dot, is a host name: `*` stands for any run of characters of a host name, and the entry
// covers the host and every host below it ("mybank.de" is also "online.mybank.de"). It is compared
// in the form the browser uses: letters outside ASCII in their encoded form ("bänk.de" is
// "xn--bnk-qla.de"). A scheme in front of a host name and a default port after it are dropped
// ("http://mybank.de", "mybank.de:443" and "https://mybank.de/" are the host name); another port
// is kept and must match. Every other entry is a pattern. An entry that cannot be read, holds
// white space, or can match no address (a host name with an empty label) is reported (stored as
// `blocklistProblems`, a list of { entry, reason }, and counted in every document's status),
// never skipped silently.
const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&');
function asciiLabel(label) {
  if (!/[^\x00-\x7f]/.test(label)) return label;
  if (label.indexOf('*') >= 0) return null;
  try { const h = new URL('http://' + label + '.example').hostname; return h.slice(0, h.lastIndexOf('.')); } catch (e) { return null; }
}
// the pattern of a host entry, null for an entry that is no host name, or { reason } for a host
// name that no address can have or that cannot be written in the browser's form
const HOST_ENTRY = /^(?:([a-z][a-z0-9+.-]*):\/\/)?([\p{L}\p{N}\p{M}.*-]+)(?::(\d{1,5}))?\/?$/iu;
const DEFAULT_PORTS = new Set(['80', '443']);
function hostSource(entry) {
  const m = HOST_ENTRY.exec(entry);
  if (!m || m[2].indexOf('.') < 0) return null;
  if (m[1] && !/^https?$/i.test(m[1])) return null;
  let host = m[2].toLowerCase().replace(/^\*?\./, '').replace(/\.$/, '');
  if (!host || /^\.|\.$|\.\./.test(host)) return { reason: 'a host name with an empty label: no address has it' };
  if (/[^\x00-\x7f]/.test(host)) {
    const labels = host.split('.').map(asciiLabel);
    if (labels.some((l) => l === null || l === '')) return { reason: 'a host name that cannot be written as the browser writes it' };
    host = labels.join('.');
  }
  const port = m[3] && !DEFAULT_PORTS.has(String(+m[3])) ? String(+m[3]) : null;
  if (port !== null && (+port < 1 || +port > 65535)) return { reason: 'a port no address can have' };
  const name = host.split('*').map(escRe).join('[^/?#@:]*');
  return `^https?://(?:[^/?#@:]*\\.)?${name}${port ? ':' + port : '(?::\\d+)?'}(?:[/?#]|$)`;
}
// Why a pattern of the user's list can match no address, or null.
function neverMatches(entry) {
  if (/\s/.test(entry)) return 'holds white space: no address does';
  if (/^\^[^hH(\[\\.]/.test(entry)) return 'starts at the beginning of the address, which always starts with http:// or https://';
  if (!/[/?#]/.test(entry) && /[^\x00-\x7f]/.test(entry)) return 'letters outside ASCII in a host name: the browser writes them encoded (xn--…)';
  return null;
}
function compileLists() {
  const user = Array.isArray(settings.user) ? settings.user : [];
  const sources = [];
  const res = [];
  const broken = [];               // { entry, reason } for every entry of the user's list not read
  const add = (src) => { res.push(new RegExp(src, 'i')); sources.push(src); };
  // (a shipped pattern that cannot be read is a fault of the extension: it counts in the status)
  let shipped = 0;
  const readCats = [];
  for (const c of builtinCats) {
    if (!c.always && categoryRead(c)) {
      // read: not in force; its patterns only name the category of what is recorded
      const cres = [];
      for (const s of c.patterns) { try { cres.push(new RegExp(s, 'i')); } catch (e) { shipped++; } }
      readCats.push({ key: c.key, res: cres });
      continue;
    }
    for (const s of c.patterns) { try { add(s); } catch (e) { shipped++; } }
  }
  for (const raw of user) {
    const s = typeof raw === 'string' ? raw.trim() : '';
    if (!s) { if (raw !== '') broken.push({ entry: String(raw).slice(0, 200), reason: 'not a text' }); continue; }
    if (s.length >= 2000) { broken.push({ entry: s.slice(0, 200), reason: 'too long' }); continue; }
    const host = hostSource(s);
    if (host && typeof host === 'object') { broken.push({ entry: s.slice(0, 200), reason: host.reason }); continue; }
    try { add(host || s); } catch (e) { broken.push({ entry: s, reason: 'not a pattern that can be read: ' + String(e && e.message || e).slice(0, 160) }); continue; }
    const why = host ? null : neverMatches(s);
    if (why) broken.push({ entry: s.slice(0, 200), reason: why });   // kept in the list all the same
  }
  lists = { sources, res, broken, brokenCount: broken.length + shipped, readCats };
  chrome.storage.local.set({ blocklistProblems: broken }).catch(() => {});
}
// Is a category of the built-in list read? The owner's value for it, else for "*", else shipped.
function categoryRead(c) {
  const rc = settings.readCategories;
  if (Object.prototype.hasOwnProperty.call(rc, c.key) && typeof rc[c.key] === 'boolean') return rc[c.key];
  if (Object.prototype.hasOwnProperty.call(rc, '*') && typeof rc['*'] === 'boolean') return rc['*'];
  return c.read === true;
}
// (Brepper) Without a sinkPort in storage, batches go to Brepper's own port; a value in storage wins.
const DEFAULT_SINK_PORT = 28791;
const held = () => settings.paused || !settings.recall;
function applySettings(cfg) {
  if ('sinkPort' in cfg) settings.sinkPort = cfg.sinkPort === undefined ? DEFAULT_SINK_PORT : validPort(cfg.sinkPort);
  if ('recall' in cfg) settings.recall = cfg.recall === true;
  if ('paused' in cfg) settings.paused = cfg.paused === true;
  if ('testHooks' in cfg) settings.testHooks = cfg.testHooks === true;
  if ('recordTyped' in cfg) settings.recordTyped = cfg.recordTyped !== false;
  if ('readSecretPages' in cfg) settings.readSecretPages = cfg.readSecretPages !== false;
  if ('readCategories' in cfg) {
    const rc = cfg.readCategories;
    settings.readCategories = rc && typeof rc === 'object' && !Array.isArray(rc) ? { ...rc } : {};
  }
  if ('blocklist' in cfg) settings.user = Array.isArray(cfg.blocklist) ? cfg.blocklist : [];
  compileLists();
}

async function start() {
  // only the extension's own pages and this worker may read or change the settings
  for (const area of [chrome.storage.local, chrome.storage.session]) {
    try { await area.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' }); } catch (e) { /* older browser: default */ }
  }
  try {
    const data = await (await fetch(chrome.runtime.getURL('blocklist.json'))).json();
    builtinCats = Object.entries(data.categories || {}).map(([key, c]) => ({
      key, patterns: Array.isArray(c && c.patterns) ? c.patterns : [], read: !!c && c.read === true, always: false,
    }));
  } catch (e) {
    // without the built-in list nothing is read: fail closed, whatever is set
    builtinCats = [{ key: null, patterns: ['^'], read: false, always: true }];
  }
  const cfg = await chrome.storage.local.get(['sinkPort', 'recall', 'paused', 'testHooks', 'recordTyped', 'readSecretPages', 'readCategories', 'blocklist']);
  applySettings({ sinkPort: cfg.sinkPort, recall: cfg.recall, paused: cfg.paused, testHooks: cfg.testHooks, recordTyped: cfg.recordTyped, readSecretPages: cfg.readSecretPages, readCategories: cfg.readCategories, blocklist: cfg.blocklist });
  const s = await chrome.storage.session.get('blockedOrigins').catch(() => ({}));
  for (const [o, t] of Object.entries(s.blockedOrigins || {})) if (t > Date.now()) blockedOrigins.set(o, t);
  await loadTabTyped();
  await loadOutbox();
}
const ready = start();

chrome.storage.onChanged.addListener((ch, area) => {
  if (area !== 'local') return;
  const cfg = {};
  for (const k of ['sinkPort', 'recall', 'paused', 'testHooks', 'recordTyped', 'readSecretPages', 'readCategories', 'blocklist']) if (ch[k]) cfg[k] = ch[k].newValue;
  if (!Object.keys(cfg).length) return;
  ready.then(() => {
    applySettings(cfg);
    if ('testHooks' in cfg && !settings.testHooks) clearStore();
    if ('sinkPort' in cfg) deliver();
    broadcast({ t: 'config', paused: held(), testHooks: settings.testHooks, recordTyped: settings.recordTyped, blocklist: lists.sources, listBroken: lists.brokenCount });
  });
});

async function broadcast(msg) {
  const tabs = await chrome.tabs.query({}).catch(() => []);
  for (const tab of tabs) chrome.tabs.sendMessage(tab.id, msg).catch(() => {});
}

// ------------------------------------------------------------------ deciding
const isHttp = (u) => /^https?:/i.test(u || '');
const noHash = (u) => String(u || '').split('#')[0];
// The forms of an address that are matched against the block list: as written, decoded ("/%6Cogin"
// is "/login"), and for an app that routes by the fragment ("#/inbox", "#!/mail") the route read
// as a path, below the host and below the page's path.
function addrForms(u) {
  const out = [u];
  const add = (x) => { if (x && out.indexOf(x) < 0) out.push(x); };
  try { add(decodeURI(u)); } catch (e) { /* as written */ }
  try { add(decodeURIComponent(u)); } catch (e) { /* as written */ }
  for (const x of out.slice()) {
    const i = x.indexOf('#');
    if (i < 0) continue;
    let f = x.slice(i + 1).replace(/^!/, '');
    if (!f) continue;
    // a bare "#word" is a route only when it names no element of the document: the content
    // script, which sees the document, decides that one
    if (f[0] !== '/') continue;
    const m = /^(https?:\/\/[^/?#]+)([^?#]*)/i.exec(x);
    if (!m) continue;
    add(m[1] + f);
    add(m[1] + m[2].replace(/\/$/, '') + f);
  }
  return out;
}
function blockedUrl(url) {
  let u = String(url || '');
  if (/^blob:/i.test(u)) u = u.slice(5);
  if (!isHttp(u)) return false;
  const fs = addrForms(u);
  return lists.res.some((re) => fs.some((f) => re.test(f)));
}
// (v2.7) The category of the built-in list a recorded block belongs to: of the addresses given in
// order (the block's own, its document's, its ancestors' from the nearest, the tab's page), the
// first that a category being read names, in the forms blockedUrl tests; of the categories that
// name it, the first in the file's order. null: none (an ordinary page). `cache` holds the answer
// per address for one batch.
function categoryOfUrl(url) {
  let u = String(url || '');
  if (/^blob:/i.test(u)) u = u.slice(5);
  if (!isHttp(u)) return null;
  const fs = addrForms(u);
  for (const c of lists.readCats) if (c.res.some((re) => fs.some((f) => re.test(f)))) return c.key;
  return null;
}
function categoryOf(addrs, cache) {
  if (!lists.readCats.length) return null;
  for (const a of addrs) {
    if (!a) continue;
    let k = cache.get(a);
    if (k === undefined) { k = categoryOfUrl(a); cache.set(a, k); }
    if (k) return k;
  }
  return null;
}
function originOf(url) {
  let u = String(url || '');
  if (/^blob:/i.test(u)) u = u.slice(5);
  try { const x = new URL(u); return x.origin === 'null' ? null : x.origin; } catch (e) { return null; }
}

// Origins of blocked pages seen lately: a document without an address of its own that opens as a
// tab of its own, with no opener the browser can name, is blocked when its origin had a blocked page.
const blockedOrigins = new Map();
function noteBlockedOrigin(url) {
  const o = originOf(url);
  if (!o) return;
  blockedOrigins.delete(o);
  blockedOrigins.set(o, Date.now() + BLOCKED_ORIGIN_MS);
  if (blockedOrigins.size > 300) blockedOrigins.delete(blockedOrigins.keys().next().value);
  chrome.storage.session.set({ blockedOrigins: Object.fromEntries(blockedOrigins) }).catch(() => {});
}
chrome.webNavigation.onCommitted.addListener((d) => {
  ready.then(() => { if (blockedUrl(d.url)) noteBlockedOrigin(d.url); });
});

async function frameInfo(tabId, frameId, documentId) {
  try {
    const f = documentId ? await chrome.webNavigation.getFrame({ documentId })
      : await chrome.webNavigation.getFrame({ tabId, frameId });
    return f || null;
  } catch (e) { return null; }
}

// The sender's frame and the document of the tab's page above it ({ me, topDoc, topUrl, parents }),
// or null when the browser cannot name one of them.
async function chainOf(tabId, frameId, documentId) {
  const me = await frameInfo(tabId, frameId, documentId);
  if (!me) return null;
  let topDoc = documentId;
  let topUrl = me.url || '';
  const parents = [];
  for (let p = me, guard = 0; p.parentFrameId >= 0; guard++) {
    if (guard > 32) return null;
    const q = await frameInfo(tabId, p.parentFrameId, p.parentDocumentId);
    if (!q || !q.documentId) return null;
    parents.push(q);
    p = q;
    topDoc = q.documentId;
    topUrl = q.url;
  }
  return { me, topDoc, topUrl, parents };
}

const NO = { read: false };
// May the sender's document be read now? Returns { read, url, topDoc, topUrl }: url is the
// document's current address as the browser knows it (after any pushState), topDoc the document
// of the tab's page.
async function decide(sender) {
  await ready;
  const tab = sender.tab;
  if (sender.id !== chrome.runtime.id || !tab || tab.incognito || !sender.documentId) return NO;
  if (held()) return { read: false, paused: true };
  // ancestors, up to the tab's page; one the browser cannot name blocks
  const c = await chainOf(tab.id, sender.frameId, sender.documentId);
  if (!c) return NO;
  const { me, topDoc, topUrl } = c;
  const url = me.url || sender.url || '';
  if (blockedUrl(url)) { noteBlockedOrigin(url); return NO; }
  if (c.parents.some((q) => blockedUrl(q.url))) return NO;
  if (blockedUrl(tab.url) || blockedUrl(topUrl)) return NO;
  // a card field in any frame keeps the tab's page and every frame of it unread
  if (!settings.readSecretPages && await cardBlocks(tab.id, topDoc, sender.documentId)) return { read: false, card: true };
  // a tab whose memory of typed text overflowed: nothing of it is read in that time (with typed
  // text recorded, v2.7, no tab goes blind: the memory only marks copies, and marking stops)
  const tt = tabTyped.get(tab.id);
  if (!settings.recordTyped && tt && tt.blind && (Date.now() < tt.until || tt.docs.has(topDoc))) return NO;
  // frames follow the tab's page also when it is blocked for a bare fragment ("#inbox"): only the
  // page's own document can tell a route from a place on the page, and it says which
  // (a frame that waited in vain is told when the verdict comes)
  if (me.parentFrameId >= 0 && bareRouteBlocked(tab.url || topUrl)) {
    const v = await routeVerdict(topDoc, tab.url || topUrl);
    if (!v) {
      waitingFrames.set(topDoc, tab.id);
      if (waitingFrames.size > 500) waitingFrames.delete(waitingFrames.keys().next().value);
      return { read: false, later: true };
    }
    if (v.blocked) return NO;
  }
  if (!isHttp(url)) {
    // a document without an address of its own was made by a document of its origin: blocked
    // when a page of that origin in this tab, or in the tab that opened it, is blocked
    const origin = sender.origin && sender.origin !== 'null' ? sender.origin : originOf(url);
    if (origin) {
      const frames = await chrome.webNavigation.getAllFrames({ tabId: tab.id }).catch(() => null) || [];
      if (frames.some((f) => originOf(f.url) === origin && blockedUrl(f.url))) return NO;
    }
    if (me.parentFrameId < 0) {
      if (!origin) return NO;
      if (tab.openerTabId !== undefined) {
        const ot = await chrome.tabs.get(tab.openerTabId).catch(() => null);
        if (ot && blockedUrl(ot.url)) return NO;
        const of = await chrome.webNavigation.getAllFrames({ tabId: tab.openerTabId }).catch(() => null) || [];
        if (of.some((f) => originOf(f.url) === origin && blockedUrl(f.url))) return NO;
      }
      const t = blockedOrigins.get(origin);
      if (t && t > Date.now()) return NO;
    }
  }
  return { read: true, url, topDoc, topUrl: noHash(isHttp(tab.url) ? tab.url : topUrl), parents: c.parents.map((q) => q.url || ''), tabUrl: tab.url || '' };
}

// A bare fragment ("#inbox") of the tab's address that the list blocks when it is read as a route.
function bareRouteBlocked(u) {
  u = String(u || '');
  const i = u.indexOf('#');
  if (i < 0 || !isHttp(u)) return false;
  const f = u.slice(i + 1).replace(/^!/, '');
  if (!f || f[0] === '/' || !/^[a-z][\w.-]*(?:[/?]|$)/i.test(f)) return false;
  const m = /^(https?:\/\/[^/?#]+)([^?#]*)/i.exec(u);
  if (!m) return false;
  const forms = [m[1] + '/' + f, m[1] + m[2].replace(/\/$/, '') + '/' + f];
  return lists.res.some((re) => forms.some((x) => re.test(x)));
}
// What the tab's page said about its bare fragment: { href, blocked } by its documentId. A frame
// waits for it a little; without it the frame is not read.
const routeVerdicts = new Map();
const waitingFrames = new Map();   // topDoc -> tab of frames that waited in vain for its verdict
async function routeVerdict(topDoc, href) {
  for (let i = 0; i < 25; i++) {
    const v = routeVerdicts.get(topDoc);
    if (v && v.href === href) return v;
    await new Promise((r) => setTimeout(r, 100));
  }
  return null;
}

// ------------------------------------------------------------------ what one frame finds counts for the tab
// A card field in any frame keeps the tab's page and every frame of it unread, as long as it is
// there (cardDocs: tab -> { topDoc: the document of its page, docs: the documents that hold one }).
// Every frame says, once its first search for fields is done, whether it holds one, and again when
// one comes or goes; a document not read for its address still looks for card fields. The document
// that holds the field follows its own rule (unread while the field is there). Before a batch is
// passed on, frames of the tab that appeared less than FIRST_LOOK_MS ago and have not said so yet
// are waited for.
const FIRST_LOOK_MS = 1500;
const cardDocs = new Map();
const fieldsKnown = new Set();
const committedAt = new Map();   // documentId -> time the browser committed it
const tabCommitAt = new Map();   // tabId -> time of the last commit of any of its frames
chrome.webNavigation.onCommitted.addListener((d) => {
  const now = Date.now();
  tabCommitAt.set(d.tabId, now);
  if (d.documentId) {
    committedAt.set(d.documentId, now);
    if (committedAt.size > 2000) committedAt.delete(committedAt.keys().next().value);
  }
  if (d.frameId === 0) ready.then(() => newPage(d.tabId, d.documentId));
});
// frameAt: the time the document put a frame in (a frame that comes later is waited for like one
// at load: until its document is there and has said, at most FIRST_LOOK_MS from then).
async function firstLook(tabId, selfDoc, frameAt = 0) {
  for (let i = 0; i < 20; i++) {
    if (Date.now() - Math.max(tabCommitAt.get(tabId) || 0, frameAt) > FIRST_LOOK_MS) return;
    const frames = await chrome.webNavigation.getAllFrames({ tabId }).catch(() => null) || [];
    const now = Date.now();
    const came = !frameAt || frames.some((f) => f.documentId && f.documentId !== selfDoc && (committedAt.get(f.documentId) || 0) >= frameAt - 50);
    if (came && !frames.some((f) => f.documentId && f.documentId !== selfDoc && !fieldsKnown.has(f.documentId)
      && now - (committedAt.get(f.documentId) || 0) < FIRST_LOOK_MS)) return;
    await new Promise((r) => setTimeout(r, 100));
  }
}
async function onFields(msg, sender) {
  await ready;
  const tab = sender.tab;
  const first = !fieldsKnown.has(sender.documentId);
  fieldsKnown.add(sender.documentId);
  if (fieldsKnown.size > 4000) fieldsKnown.delete(fieldsKnown.values().next().value);
  const cd = cardDocs.get(tab.id);
  // (v2.7) documents with a card field read: a card field keeps no frame of the tab unread
  if (msg.card !== true || settings.readSecretPages) {
    if (cd && cd.docs.delete(sender.documentId)) await cardsGone(tab.id, cd);
    return;
  }
  const c = await chainOf(tab.id, sender.frameId, sender.documentId);
  if (!c) return;
  if (cd && cd.topDoc === c.topDoc) cd.docs.add(sender.documentId);
  else cardDocs.set(tab.id, { topDoc: c.topDoc, docs: new Set([sender.documentId]) });
  saveCards();
  // since: from when the field was there (found in the document's first look: since it came;
  // later: since a moment before it was told), so that what frames read since stays unread
  const since = first ? (committedAt.get(sender.documentId) || Date.now()) : Date.now() - 1000;
  chrome.tabs.sendMessage(tab.id, { t: 'deny', since }).catch(() => {});
}
const saveCards = () => chrome.storage.session.set({ cardDocs: Object.fromEntries([...cardDocs].map(([t, x]) => [t, { topDoc: x.topDoc, docs: [...x.docs] }])) }).catch(() => {});
// The documents that held a card field and are gone or say it is gone: once none is left, the
// frames of the tab are told that they may read again.
async function cardsGone(tabId, cd) {
  if (cd.docs.size) return;
  cardDocs.delete(tabId);
  saveCards();
  chrome.tabs.sendMessage(tabId, { t: 'undeny' }).catch(() => {});
}
async function cardBlocks(tabId, topDoc, selfDoc) {
  const cd = cardDocs.get(tabId);
  if (!cd || cd.topDoc !== topDoc) return false;
  if (cd.docs.has(selfDoc)) return false;            // the field's own document follows its own rule
  for (const d of [...cd.docs]) {
    const f = await chrome.webNavigation.getFrame({ tabId, documentId: d }).catch(() => null);
    if (!f) cd.docs.delete(d);
  }
  if (!cd.docs.size) { await cardsGone(tabId, cd); return false; }
  return true;
}

// ------------------------------------------------------------------ typed text of the tab
// What the person typed belongs to the tab. The frame where it was typed sends its keys (typed.js:
// hashes of fixed size, no text); they are kept here, in the browser's memory only (this worker,
// mirrored to session storage, which the browser keeps in memory and never writes to disk), and
// never sent anywhere. Every record of every frame of the tab is judged against them, in the
// documents opened in the tab within TAB_TYPED_MS after the typing (for their whole life), and
// typed parts are cut out of every address the records and their session carry; a record's own
// link that holds typed text is dropped, never shortened. While the tab types, every frame of the
// tab is told, so that it holds what changes until the typing stops. A memory that overflowed (in
// a frame or here) makes the tab blind: no document of it is read within that time.
//
// The memory is kept by the page (the tab's top document) it was typed in:
// - in the page where it was typed, text that appeared or changed after the first key there is
//   judged by the full test (TY.isCopy; text typed into search fields counts only there);
// - what fields held when their script started, and what was typed in the pages before, by the
//   narrower one (TY.isCopyWhole): a short block only as a whole typed value or line.
// Limits. A tab is blind only by its own typed text: when a memory of what the person typed
// overflows, or when it cannot be kept across a stop of this worker. What fields held without the
// person typing (start values) never makes a tab blind: beyond a limit the oldest of it goes.
// - TAB_KEYS: one memory (keys of one kind of one page);
// - ALL_KEYS: all tabs together; beyond it the oldest start values go first, then the tab whose
//   typed text is being added is blind: its own typed memory cannot be kept (its memory is then
//   not needed and is dropped); another tab's memory is never touched by it;
// - MIRROR_TAB: typed keys of one tab kept across a stop of this worker; a tab beyond is blind
//   after a stop; MIRROR_START: start values of all tabs kept across a stop, the newest first.
const TAB_TYPED_MS = 10 * 60 * 1000;
const TAB_KEYS = 1500000;
const ALL_KEYS = 2500000;
const MIRROR_TAB = 200000;
const MIRROR_START = 150000;
const BURST_END_MS = 1000;
const PAGES_KEPT = 16;           // pages of a tab kept apart; older ones are kept together
const tabTyped = new Map();      // tabId -> { pages, older, until, lastKeyAt, docs, blind, dirty, relayAt, relayTimer }
const hasKeys = (d) => !!d && TY.KINDS.some((k) => Array.isArray(d[k]) && d[k].length > 0);
// a page's memories: typed outside and inside search fields, start values of both kinds, and when
// its start values last grew
const newPageMem = () => ({ other: TY.memory(TAB_KEYS), search: TY.memory(TAB_KEYS), start: TY.memory(TAB_KEYS),
  startSearch: TY.memory(TAB_KEYS), first: 0, startAt: 0 });
// (v2.7) never: what was typed into password and card fields of the tab (values and runs of them):
// a record that is a copy of it is dropped and such a part is cut out of every address, whatever
// the settings; it is not emptied when the tab goes blind. Beyond NEVER_KEYS nothing of the tab
// is passed on within the tab's ten minutes.
const NEVER_KEYS = 50000;
function newTabTyped() {
  return { pages: new Map(), older: TY.memory(TAB_KEYS), never: TY.memory(NEVER_KEYS), until: 0, lastKeyAt: 0,
    docs: new Set(), blind: false, dirty: false, relayAt: 0, relayTimer: 0,
    // the start values of all its pages, counted (for the status of the tests)
    get start() { let n = 0; for (const p of this.pages.values()) n += startKeysOf(p); return { size: n, full: false }; } };
}
function pageMem(t, topDoc) {
  let p = t.pages.get(topDoc);
  if (p) return p;
  p = newPageMem();
  t.pages.set(topDoc, p);
  if (t.pages.size > PAGES_KEPT) {
    // (its start values go: they are the oldest of the tab)
    const [oldDoc, old] = t.pages.entries().next().value;
    TY.absorb(t.older, old.other);
    t.pages.delete(oldDoc);
  }
  return p;
}
const startKeysOf = (p) => p.start.size + p.startSearch.size;
const typedKeys = (t) => { let n = t.older.size; for (const p of t.pages.values()) n += p.other.size + p.search.size; return n; };
const memKeys = (t) => { let n = typedKeys(t); for (const p of t.pages.values()) n += startKeysOf(p); return n; };
function dropStart(p) { p.start = TY.memory(TAB_KEYS); p.startSearch = TY.memory(TAB_KEYS); p.startAt = 0; }
function blindTab(t) {
  t.blind = true;
  t.until = Math.max(t.until, Date.now() + TAB_TYPED_MS);
  t.older = TY.memory(TAB_KEYS);
  for (const p of t.pages.values()) { p.other = TY.memory(TAB_KEYS); p.search = TY.memory(TAB_KEYS); dropStart(p); }
  t.dirty = true;
}
function keepUnderLimit(cur) {
  let total = 0;
  for (const t of tabTyped.values()) total += memKeys(t);
  if (total <= ALL_KEYS) return;
  const starts = [];
  for (const t of tabTyped.values()) for (const p of t.pages.values()) if (startKeysOf(p)) starts.push([t, p]);
  starts.sort((a, b) => a[1].startAt - b[1].startAt);
  for (const [t, p] of starts) {
    if (total <= ALL_KEYS) return;
    total -= startKeysOf(p);
    dropStart(p);
    t.dirty = true;
  }
  if (total > ALL_KEYS && cur && !cur.blind) blindTab(cur);
}
function newPage(tabId, documentId) {
  const t = tabTyped.get(tabId);
  if (!t) return;
  if (Date.now() >= t.until && !t.docs.has(documentId)) { tabTyped.delete(tabId); chrome.storage.session.remove('tm:' + tabId).catch(() => {}); return; }
  mirrorSoon();
}
// (Brepper) Keys that came in and are still being put away: a batch sent after them waits for that. (When this
// worker had stood still for a second, both came at once and the batch was judged first.)
const typedComing = new Map();   // tabId -> promise
function takeTyped(msg, sender) {
  const id = sender.tab.id, job = onTyped(msg, sender);
  const all = Promise.allSettled([typedComing.get(id), job]).then(() => { if (typedComing.get(id) === all) typedComing.delete(id); });
  typedComing.set(id, all);
  return job;
}
async function onTyped(msg, sender) {
  await ready;
  const tab = sender.tab;
  if (!sender.documentId) return;
  const c = await chainOf(tab.id, sender.frameId, sender.documentId);
  if (!c) return;
  let t = tabTyped.get(tab.id);
  if (!t) { t = newTabTyped(); tabTyped.set(tab.id, t); }
  const now = Date.now();
  const p = pageMem(t, c.topDoc);
  TY.merge(p.other, msg.other);
  TY.merge(p.search, msg.search);
  if (hasKeys(msg.start) || hasKeys(msg.startSearch)) {
    TY.merge(p.startSearch, msg.startSearch);
    TY.merge(p.start, msg.start);
    p.startAt = now;
    // start values that overflow a memory go (they never make the tab blind)
    if (p.start.full || p.startSearch.full) dropStart(p);
  }
  const first = Math.min(now, Number(msg.first) || 0);
  if (first > 0 && (!p.first || first < p.first)) p.first = first;
  const at = Math.min(now, Number(msg.at) || 0);
  const fresh = at > t.lastKeyAt;
  if (fresh) t.lastKeyAt = at;
  t.until = Math.max(t.until, now + TAB_TYPED_MS);
  t.docs.add(c.topDoc);
  if (t.docs.size > 64) t.docs.delete(t.docs.values().next().value);
  if (msg.never) TY.merge(t.never, msg.never);
  if (msg.full === true || t.older.full || p.other.full || p.search.full) blindTab(t);
  if (fresh && now - at < BURST_END_MS) relayTyping(tab.id, t);
  t.dirty = true;
  keepUnderLimit(t);
  mirrorSoon();
}
function relayTyping(tabId, t) {
  const send = () => { t.relayAt = Date.now(); chrome.tabs.sendMessage(tabId, { t: 'typing', at: t.lastKeyAt }).catch(() => {}); };
  if (Date.now() - t.relayAt >= 150) { send(); return; }
  if (!t.relayTimer) t.relayTimer = setTimeout(() => { t.relayTimer = 0; send(); }, 150);
}
// What the tab typed, as it applies to a document whose tab page is topDoc, or null:
// { own (this page's memory), wide (typed in the pages before: the narrower test), starts (what
// fields held at the start: the narrower test without whole values among other words), bursting }.
// A window or tab opened from another tab (openerId, see tabSource) takes the opener's memory for
// the opener's ten minutes, as a page that follows it (a print preview the page opens with the text).
function typedFor(tabId, topDoc, openerId) {
  const now = Date.now();
  let t = tabTyped.get(tabId) || null;
  if (t) {
    if (now < t.until) {
      if (!t.docs.has(topDoc)) { t.docs.add(topDoc); if (t.docs.size > 64) t.docs.delete(t.docs.values().next().value); t.dirty = true; }
    } else if (!t.docs.has(topDoc)) t = null;
  }
  const o = openerId !== undefined && openerId !== tabId ? tabTyped.get(openerId) : null;
  let opener = o && now < o.until ? o : null;
  // (v2.7) with typed text recorded, a memory that overflowed marks nothing any more
  if (settings.recordTyped) { if (t && t.blind) t = null; if (opener && opener.blind) opener = null; }
  if (!t && !opener) return null;
  const own = t ? t.pages.get(topDoc) || null : null;
  const wide = [];
  const starts = [];
  for (const x of [t, opener]) {
    if (!x) continue;
    if (!TY.empty(x.older)) wide.push(x.older);
    for (const [doc, p] of x.pages) if ((x !== t || doc !== topDoc) && !TY.empty(p.other)) wide.push(p.other);
    for (const p of x.pages.values()) if (!TY.empty(p.start)) starts.push(p.start);
  }
  if (!own && !wide.length && !starts.length) return null;
  return { own, wide, starts, bursting: !!t && now - t.lastKeyAt < BURST_END_MS };
}
// (v2.7) the never memories that hold for a tab (its own, its opener's), or null
function neverFor(tabId, openerId) {
  const out = [];
  for (const id of [tabId, openerId]) {
    const t = id !== undefined ? tabTyped.get(id) : null;
    if (t && t.never.size) out.push(t.never);
  }
  return out.length ? out : null;
}
// (Brepper) what secret fields of a tab held on their way (typed.js: the trail), told with every key, here
// alone and for seconds: what another frame of the tab shows of it is not passed on either
const trails = new Map();        // tabId -> trail
const neverText = (N, text) => { const b = TY.canon(text); return !!b && N.some((m) => m.full || TY.isCopy(m, text, b)); };
const neverPart = (N, v) => N.some((m) => TY.inAddress(m, v, true));
function cutNever(N, addr) {
  if (!N || !addr) return addr;
  let u;
  try { u = new URL(addr); } catch (e) { return addr; }
  let cut = false;
  for (const [k, v] of [...u.searchParams]) if (neverPart(N, v) || neverPart(N, k)) { u.searchParams.delete(k); cut = true; }
  const segs = u.pathname.split('/');
  for (let i = 1; i < segs.length; i++) if (segs[i] && neverPart(N, dec(segs[i]))) { u.pathname = segs.slice(0, i).join('/') + '/'; cut = true; break; }
  if (u.hash.length > 1 && neverPart(N, dec(u.hash.slice(1)))) { u.hash = ''; cut = true; }
  return cut ? u.href : addr;
}
// Is text, standing in its document since ts, a copy of what the tab typed?
function typedText(J, text, ts) {
  const b = TY.canon(text);
  if (!b) return false;
  const o = J.own;
  if (o) {
    if (o.first && !(ts < o.first) && (TY.isCopy(o.other, text, b) || TY.isCopy(o.search, text, b, null, false))) return true;
    if (TY.isCopyWhole(o.startSearch, text, b, null, false)) return true;
  }
  for (const m of J.wide) if (TY.isCopyWhole(m, text, b)) return true;
  // what fields held at the start: without the test for whole values among other words
  for (const m of J.starts) if (TY.isCopyWhole(m, text, b, null, false)) return true;
  return false;
}
// (what a field held at some moment while the person typed counts for typed text, not for start values)
function typedPart(J, v) {
  const o = J.own;
  if (o && (TY.inAddress(o.other, v, true) || TY.inAddress(o.search, v, true) || TY.inAddress(o.startSearch, v))) return true;
  for (const m of J.wide) if (TY.inAddress(m, v, true)) return true;
  for (const m of J.starts) if (TY.inAddress(m, v)) return true;
  return false;
}
const dec = (x) => { try { return decodeURIComponent(x); } catch (e) { return x; } };
// The address with typed parts taken out: a query value or the fragment alone, a path segment
// together with everything after it. load: for the tab's own address, the address its page
// loaded under; while the tab types, a query value, path segment or fragment that changed since
// is cut too.
function cutAddr(J, addr, load) {
  if (!J || !addr) return addr;
  let u;
  try { u = new URL(addr); } catch (e) { return addr; }
  let L = null;
  if (load && J.bursting) { try { L = new URL(load); } catch (e) { L = null; } }
  let cut = false;
  for (const [k, v] of [...u.searchParams]) {
    if ((L && !L.searchParams.getAll(k).includes(v)) || typedPart(J, v) || typedPart(J, k)) { u.searchParams.delete(k); cut = true; }
  }
  const segs = u.pathname.split('/');
  const loadSegs = L ? new Set(L.pathname.split('/')) : null;
  for (let i = 1; i < segs.length; i++) {
    if (segs[i] && ((loadSegs && !loadSegs.has(segs[i])) || typedPart(J, dec(segs[i])))) { u.pathname = segs.slice(0, i).join('/') + '/'; cut = true; break; }
  }
  if (u.hash.length > 1 && ((L && u.hash !== L.hash) || typedPart(J, dec(u.hash.slice(1))))) { u.hash = ''; cut = true; }
  return cut ? u.href : addr;
}
// The keys are mirrored to session storage (in memory only) so that a stop of this worker does
// not lose them: every tab's typed keys up to MIRROR_TAB (a tab beyond counts as blind after a
// stop), and start values up to MIRROR_START over all tabs, the newest first (older ones are lost
// in a stop, which makes no tab blind). Each tab is written apart; a tab whose write fails is
// written as blind. A frame keeps the keys it sent until the mirror holding them is written (the
// answer to its message), and sends them again when there is no answer.
let mirrorTimer = 0;
const mirrored = new Set();
let mirrorWaiters = [];
function mirrorSoon() { if (!mirrorTimer) mirrorTimer = setTimeout(mirrorNow, 1000); }
function mirrorWritten() { return new Promise((resolve) => { mirrorWaiters.push(resolve); mirrorSoon(); }); }
const startKept = new WeakMap();   // page memory -> whether its start values are in the mirror
async function mirrorNow() {
  mirrorTimer = 0;
  const waiters = mirrorWaiters;
  mirrorWaiters = [];
  // start values: the newest pages first
  const pages = [];
  for (const [tabId, t] of tabTyped) for (const p of t.pages.values()) if (startKeysOf(p)) pages.push([tabId, t, p]);
  pages.sort((x, y) => y[2].startAt - x[2].startAt);
  let room = MIRROR_START;
  for (const [, t, p] of pages) {
    const n = startKeysOf(p);
    const keep = n <= room;
    if (keep) room -= n;
    if (startKept.get(p) !== keep) { startKept.set(p, keep); t.dirty = true; }
  }
  const writes = [];
  for (const [tabId, t] of tabTyped) {
    if (!t.dirty && mirrored.has(tabId)) continue;
    t.dirty = false;
    mirrored.add(tabId);
    const fits = typedKeys(t) <= MIRROR_TAB;
    const head = { until: t.until, lastKeyAt: t.lastKeyAt, docs: [...t.docs], never: t.never.size ? TY.save(t.never) : null };
    const list = [];
    if (fits) {
      for (const [doc, p] of t.pages) {
        const keep = startKept.get(p) === true;
        list.push({ doc, first: p.first, startAt: keep ? p.startAt : 0, other: TY.save(p.other), search: TY.save(p.search),
          start: keep ? TY.save(p.start) : null, startSearch: keep ? TY.save(p.startSearch) : null });
      }
    }
    const k = 'tm:' + tabId;
    const o = { ...head, blind: t.blind || !fits, pages: list, older: fits ? TY.save(t.older) : null };
    writes.push(chrome.storage.session.set({ [k]: o }).catch(() => chrome.storage.session.set({ [k]: { ...head, blind: true, pages: [], older: null } }).catch(() => {})));
  }
  for (const tabId of [...mirrored]) if (!tabTyped.has(tabId)) { mirrored.delete(tabId); writes.push(chrome.storage.session.remove('tm:' + tabId).catch(() => {})); }
  await Promise.all(writes);
  for (const w of waiters) w();
}
async function loadTabTyped() {
  const all = await chrome.storage.session.get(null).catch(() => ({}));
  const now = Date.now();
  for (const [k, o] of Object.entries(all)) {
    if (!/^tm:\d+$/.test(k) || !o || typeof o !== 'object') continue;
    const tabId = +k.slice(3);
    const t = newTabTyped();
    t.older = TY.load(o.older, TAB_KEYS);
    if (o.never) t.never = TY.load(o.never, NEVER_KEYS);
    for (const q of Array.isArray(o.pages) ? o.pages.slice(0, PAGES_KEPT) : []) {
      if (!q || typeof q.doc !== 'string') continue;
      const p = newPageMem();
      p.other = TY.load(q.other, TAB_KEYS); p.search = TY.load(q.search, TAB_KEYS);
      p.start = TY.load(q.start, TAB_KEYS); p.startSearch = TY.load(q.startSearch, TAB_KEYS);
      p.first = Number(q.first) || 0;
      p.startAt = Number(q.startAt) || 0;
      startKept.set(p, !!q.start);
      t.pages.set(q.doc, p);
    }
    t.until = Number(o.until) || 0;
    t.lastKeyAt = Number(o.lastKeyAt) || 0;
    t.docs = new Set(Array.isArray(o.docs) ? o.docs.filter((d) => typeof d === 'string') : []);
    t.blind = o.blind === true;
    if (t.until <= now && !t.docs.size) continue;
    tabTyped.set(tabId, t);
    mirrored.add(tabId);
  }
  for (const [tabId, d] of Object.entries(all.cardDocs || {})) {
    if (d && typeof d.topDoc === 'string' && Array.isArray(d.docs)) cardDocs.set(+tabId, { topDoc: d.topDoc, docs: new Set(d.docs.filter((x) => typeof x === 'string')) });
  }
  for (const [tabId, from] of Object.entries(all.tabSource || {})) if (Number.isInteger(from)) tabSource.set(+tabId, from);
}
// Tabs and windows a tab opened: a pop-up, a window the page opens, a link opened in a new tab
// (the browser names the tab it came from). A tab the person opens by itself (a new empty tab, an
// address typed into it) has none, whatever the browser keeps as its opener for the tab strip.
const tabSource = new Map();     // tabId -> the tab it was opened from
chrome.webNavigation.onCreatedNavigationTarget.addListener((d) => {
  if (d.sourceTabId === d.tabId) return;
  ready.then(() => {
    tabSource.set(d.tabId, d.sourceTabId);
    if (tabSource.size > 500) tabSource.delete(tabSource.keys().next().value);
    saveSources();
  });
});
const saveSources = () => chrome.storage.session.set({ tabSource: Object.fromEntries(tabSource) }).catch(() => {});

// ------------------------------------------------------------------ sessions
// One session per tab and page load (the top document). Outside test mode only what the POST needs
// is kept here (address, title, start), no text.
const meta = new Map();          // top documentId -> { sid, url, title, startedAt, tabId }
const keyOf = (documentId) => String(documentId).slice(0, 16);
const loadUrls = new Map();      // documentId -> { url, origin } the browser reported when the document said hello
// (Brepper) A document whose capture was put in again (reading.js) numbers its records apart: an id used
// before would overwrite another text at the receiver. documentId -> what follows the key
const startedAgain = new Map();
function sessionFor(topDoc, tabId, url) {
  let m = meta.get(topDoc);
  if (!m) {
    m = { sid: 's-' + keyOf(topDoc), url: noHash(url), title: '', startedAt: Date.now(), tabId };
    meta.set(topDoc, m);
    if (meta.size > 500) meta.delete(meta.keys().next().value);
  }
  return m;
}
chrome.tabs.onRemoved.addListener((tabId) => {
  trails.delete(tabId);
  for (const [d, m] of meta) if (m.tabId === tabId) meta.delete(d);
  for (const [d, f] of frameStatus) if (f.tabId === tabId) frameStatus.delete(d);
  ready.then(() => {
    if (tabTyped.delete(tabId)) chrome.storage.session.remove('tm:' + tabId).catch(() => {});
    if (cardDocs.delete(tabId)) saveCards();
    if (tabSource.delete(tabId)) saveSources();
    tabCommitAt.delete(tabId);
  });
});

// The records of a batch, checked: ids carry the document's own prefix, texts are capped, links
// are http(s), `at` is an address of the document's own origin (a record whose `at` is blocked is
// dropped; frames take the tab's address), `frame` is the frame's address as the browser reports it.
// (v2.7) `typed` is one of 'copy', 'draft', 'field'; `fieldLabel` (a field's label, at most 120
// characters) only with 'field'. `category` (v2.7): the category of the built-in list the record's
// page belongs to, decided here (categoryOf) from the record's own address (a frame's record: the
// frame's), then `chain` (the document's address, its ancestors' from the nearest, the tab's page).
const TYPED_MARKS = new Set(['copy', 'draft', 'field']);
function cleanRecords(recs, documentId, docUrl, isTop, tabUrl, chain = []) {
  const prefix = keyOf(documentId) + '.';
  const origin = originOf(docUrl);
  const cats = new Map();
  const out = [];
  if (!Array.isArray(recs)) return out;
  for (const r of recs.slice(0, 2000)) {
    if (!r || typeof r.id !== 'string' || !r.id.startsWith(prefix) || r.id.length > 80) continue;
    if (typeof r.text !== 'string' || !r.text || r.text.length > CAP) continue;
    let link = null;
    if (typeof r.link === 'string' && r.link.length <= 4096 && isHttp(r.link)) {
      try { new URL(r.link); link = r.link; } catch (e) { link = null; }
    }
    // a record whose own address is blocked is dropped, never given another address
    if (typeof r.at === 'string' && blockedUrl(r.at)) continue;
    let at = noHash(tabUrl);
    if (isTop && typeof r.at === 'string' && isHttp(r.at) && originOf(r.at) === origin) at = noHash(r.at);
    const typed = TYPED_MARKS.has(r.typed) ? r.typed : null;
    const mark = {};
    if (typed) mark.typed = typed;
    if (typed === 'field' && typeof r.fieldLabel === 'string' && r.fieldLabel) mark.fieldLabel = r.fieldLabel.slice(0, 120);
    const own = typeof r.at === 'string' && isHttp(r.at) && originOf(r.at) === origin ? r.at : at;
    const category = categoryOf([own, ...chain], cats);
    if (category) mark.category = category;
    // (Brepper) the parts of it that are crossed out on the page
    const struck = (Array.isArray(r.struck) ? r.struck : []).filter((x) => typeof x === 'string' && x && x.length <= 200 && r.text.includes(x)).slice(0, 8);
    if (struck.length) mark.struck = struck;
    out.push({
      id: r.id, text: r.text, hash: typeof r.hash === 'string' ? r.hash.slice(0, 32) : '',
      at, link, linkKind: link && KINDS.has(r.linkKind) ? r.linkKind : null,
      seen: r.seen === true, seenAt: typeof r.seenAt === 'number' ? r.seenAt : null,
      loadedAt: typeof r.loadedAt === 'number' ? r.loadedAt : Date.now(),
      ts: typeof r.ts === 'number' ? r.ts : Date.now(),     // when its text appeared (judging only; not passed on)
      order: typeof r.order === 'string' && /^[0-9a-z]{1,400}$/.test(r.order) ? r.order : '',
      frame: isTop ? null : noHash(docUrl),
      ...mark,
    });
  }
  return out;
}

async function onBatch(msg, sender) {
  let d = await decide(sender);
  if (!d.read) return { deny: true };
  // frames that just appeared, or that the document just put in, may hold a card field: their
  // word is waited for a little
  const frameAt = typeof msg.frameAt === 'number' && msg.frameAt <= Date.now() ? msg.frameAt : 0;
  if (Date.now() - Math.max(tabCommitAt.get(sender.tab.id) || 0, frameAt) <= FIRST_LOOK_MS) {
    await firstLook(sender.tab.id, sender.documentId, frameAt);
    d = await decide(sender);
    if (!d.read) return { deny: true };
  }
  const isTop = d.topDoc === sender.documentId;
  if (settings.testHooks) {
    frameStatus.set(sender.documentId, { tabId: sender.tab.id, frameId: sender.frameId, inst: keyOf(sender.documentId),
      url: noHash(d.url), status: msg.status && typeof msg.status === 'object' ? msg.status : null });
  }
  let recs = cleanRecords(msg.recs, sender.documentId, d.url, isTop, d.topUrl, [d.url, ...(d.parents || []), d.tabUrl, d.topUrl]);
  // while the tab types, a batch waits until the keys typed before it came here have arrived (they
  // come at most every 100 ms), and as long as the typing goes on, up to three seconds
  await typedComing.get(sender.tab.id);
  const tt = tabTyped.get(sender.tab.id);
  if (tt && Date.now() - tt.lastKeyAt < BURST_END_MS + 200) {
    const came = Date.now();
    while (Date.now() - came < 3000 && Date.now() - tt.lastKeyAt < BURST_END_MS + 200) await new Promise((r) => setTimeout(r, 100));
    while (Date.now() - came < 250) await new Promise((r) => setTimeout(r, 50));
  }
  // what the tab typed: copies are not passed on, typed parts are cut out of every address
  // (v2.7, typed text recorded: nothing is dropped or cut for it; a record that would be dropped as
  // a copy is passed on marked `typed: 'copy'`. Switched off, records a document marked while it
  // was on are dropped: the switch holds at once for everything not yet passed on.)
  const on = settings.recordTyped;
  if (!on) recs = recs.filter((r) => !r.typed);
  const J = typedFor(sender.tab.id, d.topDoc, tabSource.get(sender.tab.id));
  let title = isTop && typeof msg.title === 'string' ? msg.title.slice(0, 500) : null;
  // (v2.7) what was typed into password and card fields: never passed on, in any mode
  const N = neverFor(sender.tab.id, tabSource.get(sender.tab.id));
  if (N) {
    recs = recs.filter((r) => !neverText(N, r.text));
    if (title !== null && neverText(N, title)) title = null;
    for (const r of recs) {
      r.at = cutNever(N, r.at);
      if (r.frame) r.frame = cutNever(N, r.frame);
      if (r.link && cutNever(N, r.link) !== r.link) { r.link = null; r.linkKind = null; }
    }
  }
  const trail = trails.get(sender.tab.id);
  if (trail) {
    recs = recs.filter((r) => !TY.onTrail(trail, r.text, r.ts));
    if (title !== null && TY.onTrail(trail, title, Date.now())) title = null;
  }
  if (J && on) {
    for (const r of recs) if (!r.typed && typedText(J, r.text, r.ts)) r.typed = 'copy';
  } else if (J) {
    if (title !== null && typedText(J, title, Date.now())) title = null;
    const pageLoad = (meta.get(d.topDoc) || {}).url || (isTop && isHttp(sender.url) ? noHash(sender.url) : null);
    const frameLoad = (loadUrls.get(sender.documentId) || {}).url || null;
    recs = recs.filter((r) => !typedText(J, r.text, r.ts));
    for (const r of recs) {
      r.at = cutAddr(J, r.at, pageLoad);
      if (r.frame) r.frame = cutAddr(J, r.frame, frameLoad);
      if (r.link && cutAddr(J, r.link, null) !== r.link) { r.link = null; r.linkKind = null; }
    }
  }
  if (!recs.length) {
    if (title !== null && meta.has(d.topDoc)) meta.get(d.topDoc).title = title;
    return {};
  }
  // the session's address is the one the page was loaded under (the browser reports it for the
  // top document even after pushState); for a frame that speaks first, the tab's current address
  const s = sessionFor(d.topDoc, sender.tab.id, isTop && isHttp(sender.url) ? sender.url : d.topUrl);
  if (title !== null) s.title = title;
  for (const r of recs) delete r.ts;
  const view = { ...s, url: cutNever(N, J && !on ? cutAddr(J, s.url, null) : s.url) };
  if (N && view.title && neverText(N, view.title)) view.title = null;
  if (settings.testHooks) storeBatch(view, recs);
  post({ session: { sid: s.sid, url: view.url, title: view.title, startedAt: s.startedAt }, blocks: recs });
  return {};
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || typeof msg !== 'object' || sender.id !== chrome.runtime.id || !sender.tab) return false;
  if (msg.t === 'hello') {
    decide(sender).then((d) => {
      if (d.read) {
        loadUrls.set(sender.documentId, { url: sender.url, origin: sender.origin });
        if (loadUrls.size > 1000) loadUrls.delete(loadUrls.keys().next().value);
      }
      // a document that is not read still has a status for the test hooks: not read, no errors
      if (!d.read && settings.testHooks && !frameStatus.has(sender.documentId)) {
        frameStatus.set(sender.documentId, { tabId: sender.tab.id, frameId: sender.frameId, inst: null, url: null,
          status: { read: false, stats: { errors: 0, maxMs: 0, totalMs: 0, tasks: 0 } } });
      }
      reply(d.read ? { read: true, key: keyOf(sender.documentId) + (startedAgain.get(sender.documentId) || ''), testHooks: settings.testHooks, recordTyped: settings.recordTyped, readSecretPages: settings.readSecretPages, blocklist: lists.sources, listBroken: lists.brokenCount }
        : { read: false, paused: !!d.paused, card: !!d.card, later: !!d.later });
    }, () => reply({ read: false }));
    return true;
  }
  if (msg.t === 'batch') {
    onBatch(msg, sender).then(reply, () => reply({}));
    return true;
  }
  if (msg.t === 'typed') {
    // the answer comes when the keys are in the mirror (the frame keeps them until then)
    if (sender.tab.incognito) { reply({ done: true }); return false; }
    takeTyped(msg, sender).then(mirrorWritten).then(() => reply({ done: true }), () => reply({ done: true }));
    return true;
  }
  if (msg.t === 'secret') { trails.set(sender.tab.id, TY.trailOn(trails.get(sender.tab.id) || [], msg.trail)); return false; }
  if (msg.t === 'fields') { onFields(msg, sender).catch(() => {}); return false; }
  if (msg.t === 'route') {
    // only the tab's page speaks for its own address
    if (sender.frameId === 0 && sender.documentId && typeof msg.href === 'string'
        && noHash(msg.href) === noHash(sender.tab.url || '')) {
      routeVerdicts.set(sender.documentId, { href: msg.href, blocked: msg.blocked === true });
      if (routeVerdicts.size > 500) routeVerdicts.delete(routeVerdicts.keys().next().value);
      if (msg.blocked !== true && waitingFrames.delete(sender.documentId)) chrome.tabs.sendMessage(sender.tab.id, { t: 'again' }).catch(() => {});
    }
    return false;
  }
  return false;
});

// ------------------------------------------------------------------ the local collector
// Batches wait in an outbox until the collector took them. The outbox lives in session storage
// (kept in memory by the browser, never written to disk) so a service worker that the browser
// stops does not lose them; it holds at most OUTBOX_CHARS characters, beyond that the oldest
// batches are dropped and counted. A delivered batch is removed at once. Without a port nothing
// is kept.
const outbox = [];               // { k, body }
let outboxChars = 0;
let outboxSeq = 0;
let delivering = false;
let dropped = 0;
async function loadOutbox() {
  const all = await chrome.storage.session.get(null).catch(() => ({}));
  const keys = Object.keys(all).filter((k) => /^ob:\d+$/.test(k)).sort((a, b) => +a.slice(3) - +b.slice(3));
  for (const k of keys) {
    if (typeof all[k] !== 'string') continue;
    outbox.push({ k, body: all[k] });
    outboxChars += all[k].length;
    outboxSeq = Math.max(outboxSeq, +k.slice(3));
  }
  if (outbox.length) deliver();
}
function post(batch) {
  if (!settings.sinkPort || !settings.recall) { dropped++; return; }      // (Brepper) switched off: nothing is kept
  const body = JSON.stringify({ ...batch, ext: EXT_INFO });
  const k = 'ob:' + (++outboxSeq);
  outbox.push({ k, body });
  outboxChars += body.length;
  chrome.storage.session.set({ [k]: body }).catch(() => {});
  while (outboxChars > OUTBOX_CHARS && outbox.length > 1) {
    const o = outbox.shift();
    outboxChars -= o.body.length;
    dropped++;
    chrome.storage.session.remove(o.k).catch(() => {});
  }
  deliver();
}
// (Brepper) Batches go only to a Brepper that has proven who it is: bridge.js sets this while its line is
// proven. (bytes) -> the proof that goes with them.
let prover = null;
async function deliver() {
  if (delivering) return;
  delivering = true;
  let failures = 0;
  try {
    while (outbox.length && settings.sinkPort && prover) {
      const o = outbox[0];
      try {
        const bytes = new TextEncoder().encode(o.body);
        const proof = await prover(bytes);
        const res = await fetch(`http://127.0.0.1:${settings.sinkPort}/ingest`, {
          method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Brepper-Proof': proof }, body: bytes, redirect: 'error',
        });
        // (Brepper) a batch that is refused as such (4xx) would be refused for ever and hold up all behind it
        const refused = res.status >= 400 && res.status < 500 && ![401, 408, 429].includes(res.status);
        if (!res.ok && !refused) throw new Error('status ' + res.status);
        if (outbox[0] === o) { outbox.shift(); outboxChars -= o.body.length; }
        chrome.storage.session.remove(o.k).catch(() => {});
        failures = 0;
      } catch (e) {
        if (++failures > 5) { setTimeout(deliver, 15000); break; }
        await new Promise((r) => setTimeout(r, 300 * failures));
      }
    }
  } finally { delivering = false; }
}

// ------------------------------------------------------------------ test mode
// The bench's hooks. They work only while the setting testHooks is true; otherwise they do
// nothing and no copy of the sessions is kept.
const store = new Map();          // sid -> { sid, tabId, url, title, startedAt, blocks: Map, byKey: Map, alias: Map }
const frameStatus = new Map();    // documentId -> { tabId, frameId, inst, url, status }
function clearStore() { store.clear(); frameStatus.clear(); }

// The same text with the same own link under the same address is one block, also when it arrives
// in two records.
function storeBatch(m, recs) {
  let s = store.get(m.sid);
  if (!s) {
    s = { sid: m.sid, tabId: m.tabId, url: m.url, title: m.title, startedAt: m.startedAt, blocks: new Map(), byKey: new Map(), alias: new Map() };
    store.set(m.sid, s);
  }
  s.title = m.title;
  s.url = m.url;
  for (const r of recs) {
    const key = r.hash + '|' + (r.link || '') + '|' + r.at + '|' + (r.frame || '');
    const id = s.alias.get(r.id) || r.id;
    const have = s.blocks.get(id);
    if (have) {
      const oldKey = have.hash + '|' + (have.link || '') + '|' + have.at + '|' + (have.frame || '');
      if (s.byKey.get(oldKey) === id && oldKey !== key) s.byKey.delete(oldKey);
      Object.assign(have, r, { id, seen: have.seen || r.seen, seenAt: have.seenAt || r.seenAt,
        loadedAt: Math.min(have.loadedAt, r.loadedAt) });
      if (!s.byKey.has(key)) s.byKey.set(key, id);
      continue;
    }
    const other = s.byKey.get(key);
    if (other && s.blocks.has(other)) {
      const o = s.blocks.get(other);
      s.alias.set(r.id, other);
      o.seen = o.seen || r.seen;
      o.seenAt = o.seenAt && r.seenAt ? Math.min(o.seenAt, r.seenAt) : (o.seenAt || r.seenAt);
      continue;
    }
    s.blocks.set(r.id, { ...r });
    s.byKey.set(key, r.id);
  }
}

// Every frame of every tab (a content script answers only in test mode).
async function allFrames() {
  const out = [];
  const tabs = await chrome.tabs.query({}).catch(() => []);
  for (const tab of tabs) {
    const frs = await chrome.webNavigation.getAllFrames({ tabId: tab.id }).catch(() => null) || [];
    for (const f of frs) out.push({ tab, f });
  }
  return out;
}
const toFrame = (tab, f, msg) => chrome.tabs.sendMessage(tab.id, msg, { frameId: f.frameId, documentId: f.documentId }).catch(() => null);

self.mitlesen = {
  sessions() {
    if (!settings.testHooks) return [];
    return [...store.values()].map((s) => ({ sid: s.sid, tabId: s.tabId, url: s.url, title: s.title,
      startedAt: s.startedAt, blocks: [...s.blocks.values()] }));
  },
  frames() {
    if (!settings.testHooks) return [];
    return [...frameStatus.values()].map((f) => ({ ...f }));
  },
  // Asks every frame to finish what it found so far and send all of it, then waits for delivery.
  async drain(timeoutMs = 20000) {
    await ready;
    if (!settings.testHooks) return [];
    const jobs = (await allFrames()).map(async ({ tab, f }) => {
      const known = loadUrls.get(f.documentId) || {};
      const sender = { id: chrome.runtime.id, tab, frameId: f.frameId, documentId: f.documentId, url: known.url || f.url,
        origin: known.origin || originOf(f.url) || undefined };
      for (let i = 0; i < 500; i++) {
        const m = await toFrame(tab, f, { t: 'drain', timeoutMs });
        if (!m || m.t !== 'batch' || m.stopped) return;
        await onBatch(m, sender);
        if (!m.more) return;
      }
    });
    await Promise.all(jobs);
    for (let i = 0; i < 400 && (delivering || (outbox.length && settings.sinkPort && prover)); i++) await new Promise((r) => setTimeout(r, 50));
    return this.frames();
  },
  // element-level scoring: every frame tags its elements with their record ids
  async markRecords() {
    if (!settings.testHooks) return {};
    const out = {};
    await Promise.all((await allFrames()).map(async ({ tab, f }) => {
      const m = await toFrame(tab, f, { t: 'mark' });
      if (m && m.recs) Object.assign(out, m.recs);
    }));
    return out;
  },
  async explain(id) {
    if (!settings.testHooks) return [];
    const res = await Promise.all((await allFrames()).map(({ tab, f }) => toFrame(tab, f, { t: 'explain', id })));
    return res.filter(Boolean);
  },
  outboxEmpty() { return !delivering && outbox.length === 0; },
  outboxStats() { return settings.testHooks ? { batches: outbox.length, chars: outboxChars, dropped } : null; },
  reset() {
    clearStore();
    meta.clear();
    for (const o of outbox) chrome.storage.session.remove(o.k).catch(() => {});
    outbox.length = 0; outboxChars = 0; dropped = 0;
  },
};
