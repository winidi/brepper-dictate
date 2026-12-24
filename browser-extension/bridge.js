// The lines to Brepper on this computer, and what it may ask over them.
//   ws://127.0.0.1:<port>/bridge       Brepper's own line (docs/recall-and-pc.md: the contract)
//   ws://127.0.0.1:8767/brepper-do     the line of the extension "Brepper Do it", only where this one took its
//                                      place, or when the person switches it on (options.html)
// Nothing is sent anywhere else.
//
// Any program on this computer, another user's too, can hold that port before Brepper does. So both sides
// prove that they can read a file only this user can read: pair.json, which Brepper puts beside these files.
// (Not loaded from Brepper's folder: the person pasted what stands in it as a code, pair.js.)
// Until Brepper has proven it, nothing it asks is done, not even its settings are taken, and nothing that was
// read is sent.
//
// The browser stops a background that has nothing to do for 30 s; a line that is open keeps it awake (a
// message every 20 s). While Brepper is not there, an attempt every few seconds costs next to nothing, and an
// alarm every 30 s and every change of the tab wake the background for the next ones.

const DO_IT = 'ws://127.0.0.1:8767/brepper-do';
const PING_MS = 20000;
const MEET_MS = 5000;                          // so long a side has to prove who it is
const SLOW = [5000, 15000, 30000, 60000];      // the waits after one that could not

function browserName() {
  const names = ((navigator.userAgentData && navigator.userAgentData.brands) || []).map((b) => b.brand);
  return ['Brave', 'Microsoft Edge', 'Opera', 'Vivaldi', 'Google Chrome'].find((n) => names.includes(n))?.replace(/^(Microsoft|Google) /, '') || 'Chromium';
}

// ------------------------------------------------------------------ who is who
const hex = (bytes) => [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, '0')).join('');
const unhex = (s) => (typeof s === 'string' && /^[0-9a-f]{64}$/.test(s) ? Uint8Array.from(s.match(/../g), (x) => parseInt(x, 16)) : null);
const utf8 = (s) => new TextEncoder().encode(s);
// The secret as a key, read anew for every connection: the file may come later than the extension. null: none.
// With a pasted one beside it, which may be older or newer, they take turns until one of them is right.
let pairTurn = 0;
async function filedKey() {
  try {
    const raw = unhex((await (await fetch(chrome.runtime.getURL('pair.json'), { cache: 'no-store' })).json()).secret);
    return raw && await pairKey(raw);
  } catch (e) { return null; }
}
async function readPair() {
  const keys = (await Promise.all([pastedKey(), filedKey()])).filter(Boolean);
  return keys.length ? keys[pairTurn % keys.length] : null;
}
const prove = async (key, bytes) => hex(await crypto.subtle.sign('HMAC', key, bytes));
// The meeting on one connection: our hello, and what answers Brepper's proof (null: it proved nothing). The port
// is part of both proofs: whoever holds this one cannot pass the meeting on to a Brepper that listens on another.
async function meeting(hello, port) {
  const key = await readPair();
  if (!key) return { hello, answer: null };
  const mine = hex(crypto.getRandomValues(new Uint8Array(32))), turn = pairTurn++;
  return { hello: { ...hello, nonce: mine }, key, async answer(m) {
    const theirs = m && unhex(m.nonce) && m.nonce, proof = m && unhex(m.proof);
    if (!theirs || !proof || !await crypto.subtle.verify('HMAC', key, proof, utf8(`brepper:${port}:${mine}:${theirs}`))) return null;
    pairTurn = turn;                                        // the right one stays
    return prove(key, utf8(`extension:${port}:${mine}:${theirs}`));
  } };
}

// A line that is opened again whenever it breaks. waits: ms before each further attempt (the last one repeats);
// without them only nudges (alarm, tab events) try again. meet: both sides prove who they are first; until then
// the line counts as closed. opened(key), closed(): when it can be used, and no longer.
function line({ url, hello, handle, opened = () => {}, closed = () => {}, waits = [], meet = null, wanted = () => true }) {
  let ws = null, up = false, ping = 0, timer = 0, tries = 0, bad = 0, notBefore = 0, state = 'away';
  const open = () => up;
  const raw = (s, o) => { try { s.send(JSON.stringify(o)); return true; } catch (e) { return false; } };
  const send = (o) => up && !!ws && ws.readyState === 1 && raw(ws, o);
  function connect() {
    if (!wanted() || (ws && ws.readyState <= 1)) return;
    clearTimeout(timer);
    notBefore = Date.now() + 1000;
    const to = url();
    let s;
    try { s = new WebSocket(to); } catch (e) { return; }
    ws = s;
    let met = !meet, met2 = null, asked = false, was = false, late = 0;
    const use = (key) => {
      if (ws !== s) return;
      clearTimeout(late);
      met = up = true; tries = bad = 0; state = 'on';
      clearInterval(ping);
      ping = setInterval(() => send({ ping: 1 }), PING_MS);
      opened(key);
    };
    s.onopen = async () => {
      was = true;
      if (!meet) { raw(s, hello()); use(); return; }
      late = setTimeout(() => s.close(), MEET_MS);
      met2 = await meet(hello(), Number(new URL(to).port) || 80);
      if (ws !== s) { s.close(); return; }
      state = met2.answer ? 'wrong' : 'stranger';           // until the opposite is proven
      raw(s, met2.hello);
    };
    s.onmessage = async (ev) => {
      let req;
      try { req = JSON.parse(ev.data); } catch (e) { return; }
      if (!req || typeof req !== 'object') return;
      if (!met) {
        // the only thing heard before: Brepper's proof, once
        if (asked) return;
        asked = true;
        const proof = met2 && met2.answer ? await met2.answer(req).catch(() => null) : null;
        if (!proof || ws !== s) { s.close(); return; }
        raw(s, { proof });
        use(met2.key);
        return;
      }
      if (req.id === undefined) return;
      let out;
      try { out = await handle(req); } catch (e) { out = { error: String((e && e.message) || e).slice(0, 300) }; }
      if (ws === s) send({ id: req.id, ...out });
    };
    s.onclose = () => {
      clearTimeout(late);
      if (ws !== s) return;
      const used = up;
      ws = null; up = false;
      clearInterval(ping);
      if (used || !was) state = 'away';
      const wait = was && !used ? SLOW[Math.min(bad++, SLOW.length - 1)] : waits.length ? waits[Math.min(tries++, waits.length - 1)] : 0;
      if (was && !used) notBefore = Date.now() + wait;
      if (wait && waits.length) timer = setTimeout(connect, wait);
      if (used) closed();
    };
    s.onerror = () => {};
  }
  function stop() {
    clearTimeout(timer); clearInterval(ping);
    const s = ws, used = up;
    ws = null; up = false; state = 'away'; bad = tries = notBefore = 0;
    if (s) { s.onclose = null; s.close(); }
    if (used) closed();
  }
  return { open, send, connect, stop, state: () => state, again() { stop(); connect(); },
    nudge() {
      if (ws || !wanted()) return;
      if (Date.now() > notBefore) connect();
      // the folder was completed meanwhile: at once
      else if (state === 'stranger' && meet) readPair().then((k) => { if (k && !ws) connect(); });
    } };
}

// ------------------------------------------------------------------ what Brepper may ask
async function opSettings(a) {
  const bools = (o) => Object.fromEntries(Object.entries(o && typeof o === 'object' && !Array.isArray(o) ? o : {}).filter(([, v]) => typeof v === 'boolean'));
  // the names of the capture code; without "recall: true" nothing is read
  const s = { recall: a.recall === true };
  if (a.paused !== undefined) s.paused = a.paused === true;
  if (a.typed !== undefined) s.recordTyped = a.typed !== false;
  if (a.secretPages !== undefined) s.readSecretPages = a.secretPages !== false;
  if (a.categories !== undefined) s.readCategories = bools(a.categories);
  if (a.blocklist !== undefined) s.blocklist = (Array.isArray(a.blocklist) ? a.blocklist : []).filter((x) => typeof x === 'string').slice(0, 5000);
  await chrome.storage.local.set(s);
  sayState();
  return {};
}

// Brepper has newer files of this extension in the folder it was loaded from. At most once per build: should
// the new files not run, Brepper may ask as often as it likes, nothing goes round in circles.
async function opUpdate({ build }) {
  let disk = null;
  try {
    disk = String((await (await fetch(chrome.runtime.getURL('build.json'), { cache: 'no-store' })).json()).build);
    await (await fetch(chrome.runtime.getURL('manifest.json'), { cache: 'no-store' })).json();
  } catch (e) { return { how: 'not ready' }; }                       // half copied: a manifest that cannot be read would end the extension
  const want = build === undefined || build === null || build === '' ? disk : String(build);
  if (want === BUILD) return { how: 'up to date' };
  if (disk !== want) return { how: 'other files', build: disk };      // loaded from another folder than Brepper's
  const { updateTold } = await chrome.storage.local.get('updateTold');
  if ((await chrome.storage.session.get('reloadWaits')).reloadWaits) return { how: 'reloading' };
  if (updateTold === want) return { how: 'tried already' };
  await chrome.storage.local.set({ updateTold: want });
  await chrome.storage.session.set({ reloadWaits: true });
  setTimeout(reloadWhenSafe, 300);
  return { how: 'reloading' };
}
// A reload empties the session memory, which holds two things that must not be lost: text not delivered yet
// (it is delivered first; Brepper is there, it just asked), and the keys by which a password typed a moment
// ago is recognised when a page shows it again (kept ten minutes: then the reload waits for them).
let reloadTimer = 0;
async function reloadWhenSafe() {
  await ready;
  clearTimeout(reloadTimer);
  const now = Date.now();
  if (outbox.length) deliver();
  const secrets = settings.recall && [...tabTyped.values()].some((t) => t.until > now && (t.never.size > 0 || !settings.recordTyped));
  if (secrets || outbox.length || delivering) { reloadTimer = setTimeout(reloadWhenSafe, secrets ? 15000 : 500); return; }
  chrome.runtime.reload();
}
chrome.storage.session.get('reloadWaits').then((r) => { if (r.reloadWaits) reloadWhenSafe(); }, () => {});

const OPS = {
  settings: opSettings, update: opUpdate, show: opShow, open: opOpen, tabs: opTabs, activate: opActivate, close: opClose,
  reload: opReload, back: opBack, forward: opForward, scroll: opScroll, rest: opRest, text: opText, pdf: opPdf, click: opClick, type: opType,
  hold: opHold, let_go: opLetGo, held: opHeld,
  whom: opWhom, holds: opHolds, mark: opMark, marked: opMarked, change: opChange, drop: opDrop, tree: doIt, choose: doIt, find: doIt, where: doIt, pointer: doIt, pointer_reset: doIt,
};
async function handleOp(req) {
  if (!Object.prototype.hasOwnProperty.call(OPS, req.op)) return { error: 'unknown request' };
  return OPS[req.op](req);
}

// ------------------------------------------------------------------ the two lines
const bridge = line({
  url: () => `ws://127.0.0.1:${settings.sinkPort || DEFAULT_SINK_PORT}/bridge`,
  hello: () => ({ hello: 'brepper', version: EXT_INFO.version, build: BUILD, browser: browserName() }),
  handle: handleOp,
  meet: meeting,
  waits: [1000, 1500, 2500, 5000],
  opened: (key) => {
    prover = (bytes) => prove(key, bytes);
    sayState();
    ready.then(deliver);                                   // what was read while Brepper was away
    chrome.windows.getLastFocused().then((w) => { if (w && w.focused) bridge.send({ focus: true }); }, () => {});
  },
  closed: () => { prover = null; sayState(); },
});

// The old line has no proof of who is there, so it is closed unless there is a Brepper that knows no other.
let doItOn = false;
const doItLine = line({
  url: () => DO_IT,
  hello: () => ({ hello: 'brepper-do', version: chrome.runtime.getManifest().version }),
  handle: doIt,
  wanted: () => doItOn,
});
chrome.runtime.onInstalled.addListener((d) => {
  // loaded over "Brepper Do it" 0.1.0 (same id, so it takes its place): the Brepper it belonged to goes on as before
  if (d.reason === 'update' && /^0\./.test(d.previousVersion || '')) chrome.storage.local.get('doIt').then((r) => { if (r.doIt === undefined) chrome.storage.local.set({ doIt: true }); });
});
function fitDoIt(on) { if (on === doItOn) return; doItOn = on; if (on) doItLine.connect(); else doItLine.stop(); sayState(); }
chrome.storage.local.get('doIt').then((r) => fitDoIt(r.doIt === true), () => {});
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.doIt) fitDoIt(ch.doIt.newValue === true); });

function nudge() { ready.then(() => { bridge.nudge(); doItLine.nudge(); }); }

chrome.runtime.onStartup.addListener(nudge);
chrome.runtime.onInstalled.addListener(nudge);
chrome.tabs.onActivated.addListener(nudge);
chrome.windows.onFocusChanged.addListener((id) => {
  nudge();
  if (id !== chrome.windows.WINDOW_ID_NONE) bridge.send({ focus: true });
});
chrome.alarms.onAlarm.addListener((a) => { if (a.name === 'brepper') nudge(); });
chrome.alarms.get('brepper').then((a) => { if (!a) chrome.alarms.create('brepper', { periodInMinutes: 0.5 }); });
chrome.storage.onChanged.addListener((ch, area) => { if (area === 'local' && ch.sinkPort) ready.then(() => setTimeout(() => bridge.again(), 50)); });
ready.then(() => bridge.connect());

// ------------------------------------------------------------------ the status page (options.html)
const stateNow = () => ({ connected: bridge.open(), line: bridge.state(), doIt: doItOn, recall: settings.recall, paused: settings.paused, port: settings.sinkPort || DEFAULT_SINK_PORT,
  waiting: outbox.length, version: EXT_INFO.version, build: BUILD, typed: settings.recordTyped });
function sayState() { chrome.runtime.sendMessage({ t: 'state', ...stateNow() }).catch(() => {}); }
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.t === 'paired' && sender.id === chrome.runtime.id && String(sender.url || '').startsWith(chrome.runtime.getURL(''))) {
    pairTurn = 0;                                             // the pasted key first, at once
    ready.then(() => bridge.again());
    return false;
  }
  if (!msg || msg.t !== 'state?' || sender.id !== chrome.runtime.id || !String(sender.url || '').startsWith(chrome.runtime.getURL(''))) return false;
  nudge();
  ready.then(() => reply(stateNow()));
  return true;
});
