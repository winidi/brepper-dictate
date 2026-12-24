// Notes on pages, reading time and PDF files: what the background adds to them.
//   where the person is    Brepper asks (op `place`) when a thought is spoken or typed
//   the sign               Brepper says with its settings which pages have notes (`notes`: { address: how many },
//                          false: no sign); it is kept in the browser's memory only, and compared here. Which
//                          page is opened is told to nobody.
//   reading time           dwell.js counts, the seconds go the way every text goes (POST /ingest, `read`)
//   PDF files              one that was looked at long enough is named to Brepper, which fetches it (op `pdf`)
// What the extension asks of Brepper goes over the proven line as { want, ask, ... }; Brepper answers with the
// op `answer` { ask, ... }.

const NOTE_WORDS = (n) => ((chrome.i18n.getUILanguage() || '').toLowerCase().startsWith('de')
  ? { name: n === 1 ? 'Deine Notiz zu dieser Seite' : `Deine ${n} Notizen zu dieser Seite`, show: 'Stelle zeigen', none: 'Brepper antwortet gerade nicht.', hide: 'Hier ausblenden' }
  : { name: n === 1 ? 'Your note on this page' : `Your ${n} notes on this page`, show: 'Show the place', none: 'Brepper does not answer just now.', hide: 'Hide it here' });
const PDF_READ_MS = 12000;            // a PDF that was only opened and closed is not read

// ------------------------------------------------------------------ asking Brepper
let askNumber = 0;
const asked = new Map();              // number -> resolve
function askBrepper(want, args = {}, ms = 6000) {
  const ask = ++askNumber;
  return new Promise((resolve) => {
    const t = setTimeout(() => { asked.delete(ask); resolve(null); }, ms);
    asked.set(ask, (m) => { clearTimeout(t); resolve(m); });
    if (!bridge.send({ want, ask, ...args })) { clearTimeout(t); asked.delete(ask); resolve(null); }
  });
}
async function opAnswer(m) { const f = asked.get(m.ask); asked.delete(m.ask); if (f) f(m); return {}; }

// ------------------------------------------------------------------ in the page
async function notePage(tabId, name, args = [], ms = 3000) {
  const ask = () => inFrame(tabId, 0, (n, a) => (globalThis.brepperNotes && globalThis.brepperNotes.alive() ? { r: globalThis.brepperNotes[n](...a) } : { missing: true }), [name, args], ms);
  let r = await ask();
  if (r && r.missing) {
    if (name === 'hide') return null;
    if (await fileInFrame(tabId, 0, 'note_page.js') === undefined) return null;
    r = await ask();
  }
  return r && !r.missing ? r.r : null;
}
// Where the person is in the browser. `closed`: a page that is never read (or none of the web): no word of it, and
// no address. `front`: this browser has the window in front.
async function opPlace() {
  await ready;
  const tab = await frontTab();
  if (!tab) return { closed: true, front: false };
  const w = await chrome.windows.get(tab.windowId).catch(() => null);
  const front = !!(w && w.focused);
  const url = tab.url || '';
  if (tab.incognito || !isHttp(url) || blockedUrl(url)) return { closed: true, front, title: '' };
  const at = await notePage(tab.id, 'place') || {};
  const page = /[#&]page=(\d{1,5})\b/.exec(url);
  return { front, tab: tab.id, url, title: tab.title || '', quote: at.quote || '', marked: at.marked === true, lines: at.lines || [], heading: at.heading || '',
    second: at.second === undefined ? null : at.second, pdfPage: page && /\.pdf\b/i.test(url) ? Number(page[1]) : null };
}

// ------------------------------------------------------------------ the sign
let signs = new Map();                // pageKey -> how many notes
const signed = new Map();             // tabId -> the page (its key) whose sign it shows
const hidden = new Set();             // pages whose sign the person hid, until the browser is closed
const signsReady = chrome.storage.session.get(['noteSigns', 'noteHidden']).then((r) => {
  signs = new Map(Object.entries(r.noteSigns || {})); for (const k of r.noteHidden || []) hidden.add(k);
}, () => {});
async function takeSigns(notes) {
  await signsReady;
  const now = new Map();
  if (notes && typeof notes === 'object') {
    for (const [url, n] of Object.entries(notes).slice(0, 5000)) {
      const k = pageKey(url);
      if (k && Number.isInteger(n) && n > 0) now.set(k, (now.get(k) || 0) + n);
    }
  }
  const same = now.size === signs.size && [...now].every(([k, n]) => signs.get(k) === n);
  if (same) return;
  signs = now;
  await chrome.storage.session.set({ noteSigns: Object.fromEntries(now) }).catch(() => {});
  for (const t of await chrome.tabs.query({}).catch(() => [])) if (t.active || signed.has(t.id)) fitSign(t);
}
async function fitSign(tab) {
  await signsReady;
  if (!tab || tab.id === undefined || tab.status === 'loading' || tab.discarded) return;
  const k = pageKey(tab.url || ''), n = k && !hidden.has(k) ? signs.get(k) || 0 : 0;
  if (n) {
    if (await notePage(tab.id, 'show', [n, NOTE_WORDS(n)])) signed.set(tab.id, k);
  } else if (signed.delete(tab.id)) await notePage(tab.id, 'hide');
}
chrome.tabs.onUpdated.addListener((id, ch, tab) => { if (ch.status === 'complete' || (ch.url && tab.status === 'complete')) { if (ch.status === 'complete') readPdfs.delete(id); if (signs.size || signed.size) fitSign(tab); else signsReady.then(() => { if (signs.size) fitSign(tab); }); } });
chrome.tabs.onActivated.addListener(({ tabId }) => { signsReady.then(() => { if (signs.size || signed.has(tabId)) chrome.tabs.get(tabId).then(fitSign, () => {}); }); });
chrome.tabs.onRemoved.addListener((id) => { signed.delete(id); readPdfs.delete(id); });

// ------------------------------------------------------------------ reading time, PDF files
const readPdfs = new Map();           // tabId -> { url, ms, done }: a PDF in front, how long, whether Brepper has it
async function onDwell(msg, sender) {
  if (sender.frameId !== 0) return;
  const d = await decide(sender);
  const ms = Math.min(120000, Math.max(0, Math.round(Number(msg.ms)) || 0));
  if (!d.read || !ms || typeof msg.at !== 'string' || !isHttp(msg.at) || originOf(msg.at) !== originOf(d.url) || blockedUrl(msg.at)) return;
  // the address as the texts of the page have it (background.js onBatch)
  const N = neverFor(sender.tab.id, tabSource.get(sender.tab.id));
  const J = settings.recordTyped ? null : typedFor(sender.tab.id, d.topDoc, tabSource.get(sender.tab.id));
  const cut = (u) => cutNever(N, J ? cutAddr(J, u, (meta.get(d.topDoc) || {}).url || null) : u);
  const s = sessionFor(d.topDoc, sender.tab.id, isHttp(sender.url) ? sender.url : d.topUrl);
  if (msg.pdf === true) {
    const url = noHash(sender.tab.url || d.url), p = readPdfs.get(sender.tab.id);
    const now = p && p.url === url ? p : { url, ms: 0, done: false };
    now.ms += ms;
    readPdfs.set(sender.tab.id, now);
    if (!now.done && now.ms >= PDF_READ_MS) {
      now.done = true;                 // (one that cannot be read would not be read a minute later either)
      const r = await askBrepper('pdf', { url, sid: s.sid, title: String(msg.title || sender.tab.title || '').slice(0, 300), startedAt: s.startedAt }, 60000);
      if (!r || r.again) now.done = false;
    }
  }
  post({ session: { sid: s.sid, url: cut(s.url), title: '', startedAt: s.startedAt }, blocks: [], read: [{ at: cut(noHash(msg.at)), ms }] });
}

// ------------------------------------------------------------------ what pages (note_page.js, dwell.js) and the small window say
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || typeof msg !== 'object' || sender.id !== chrome.runtime.id) return false;
  const answer = (p) => { p.then((r) => reply(r || {}), () => reply({})); return true; };
  if (sender.tab && !String(sender.url || '').startsWith(chrome.runtime.getURL(''))) {
    if (msg.t === 'dwell') { onDwell(msg, sender).catch(() => {}); return false; }
    // a page hears of the notes on itself alone: its address is what the browser says, not what it says
    if (msg.t === 'notes?') return answer(askBrepper('notes', { url: sender.tab.url || '' }));
    if (msg.t === 'note-show') { askBrepper('show', { note: Number(msg.note), url: sender.tab.url || '' }); return false; }
    if (msg.t === 'notes-off') {
      const k = pageKey(sender.tab.url || '');
      if (k) { hidden.add(k); signed.delete(sender.tab.id); chrome.storage.session.set({ noteHidden: [...hidden].slice(-500) }).catch(() => {}); }
      return false;
    }
    return false;
  }
  if (msg.t === 'note+' && typeof msg.text === 'string') return answer(opPlace().then((place) => askBrepper('add', { text: msg.text.slice(0, 20000), place })));
  if (msg.t === 'note-page?') return answer(ready.then(async () => { const t = await frontTab(); return { can: !!t && isHttp(t.url) && !blockedUrl(t.url), n: (t && signs.get(pageKey(t.url || ''))) || 0 }; }));
  return false;
});

// ------------------------------------------------------------------ what Brepper may ask (bridge.js)
Object.assign(OPS, { place: opPlace, answer: opAnswer,
  settings: async (a) => { const r = await opSettings(a); if (a.notes !== undefined) takeSigns(a.notes).catch(() => {}); return r; } });
