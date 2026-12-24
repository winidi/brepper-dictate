// Whether pages are read, and in which tabs. The capture scripts (typed.js, mitlesen.js, dwell.js) are not in the
// manifest: they are registered with the browser only while Recall is on, so without it no script of ours
// runs in any page. Pages that were open before are read from the moment the person looks at them: the
// scripts are put into a tab when it is in front, never into a hundred tabs at once.

const READER = { id: 'brepper-recall', matches: ['<all_urls>'], js: ['typed.js', 'mitlesen.js', 'dwell.js'], runAt: 'document_idle',
  allFrames: true, matchOriginAsFallback: true, persistAcrossSessions: true };

let readerJob = Promise.resolve();
const readerTurn = (f) => { readerJob = readerJob.then(f, f); return readerJob; };

let registeredAt = 0;
// The browser's list of scripts follows the setting (an update of the extension empties that list).
const fitReader = () => readerTurn(async () => {
  await ready;
  const on = settings.recall;
  const have = (await chrome.scripting.getRegisteredContentScripts({ ids: [READER.id] }).catch(() => [])).length > 0;
  if (on && !have) { await chrome.scripting.registerContentScripts([READER]); registeredAt = Date.now(); }
  if (!on && have) await chrome.scripting.unregisterContentScripts({ ids: [READER.id] }).catch(() => {});
  if (on) for (const t of await chrome.tabs.query({ active: true })) await readTab(t);
});

// Puts the capture into a tab that was open before it, or before the extension was loaded again (the old
// scripts end by themselves then, and new ones start in a world of their own). A frame that has it already
// is left alone.
async function readTab(tab) {
  if (!settings.recall || !tab || tab.id === undefined || tab.discarded || tab.status === 'loading' || !/^https?:/.test(tab.url || '')) return;
  const has = await within(chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, injectImmediately: true,
    func: () => !!globalThis.__mitlesenRunning }).catch(() => null), 4000);
  const frames = (has || []).filter((r) => r.result === false && r.documentId).map((r) => r.documentId);
  if (!frames.length || !settings.recall) return;
  for (const d of frames) startedAgain.set(d, '.' + Date.now().toString(36));
  while (startedAgain.size > 2000) startedAgain.delete(startedAgain.keys().next().value);
  await chrome.scripting.executeScript({ target: { tabId: tab.id, documentIds: frames }, files: READER.js }).catch(() => {});
}

// Recall was switched off: what runs in pages stops for good and lets go of what it held, what waits here
// to be sent is dropped.
function emptyOutbox() {
  for (const o of outbox) chrome.storage.session.remove(o.k).catch(() => {});
  outbox.length = 0; outboxChars = 0;
}
async function stopReading() {
  emptyOutbox();
  for (const m of [meta, loadUrls, routeVerdicts, trails]) m.clear();        // addresses and titles of what was read
  await broadcast({ t: 'stop' });
  const tabs = (await chrome.tabs.query({}).catch(() => [])).filter((t) => !t.discarded && /^https?:/.test(t.url || ''));
  await within(Promise.all(tabs.map((t) => chrome.scripting.executeScript({ target: { tabId: t.id, allFrames: true }, injectImmediately: true,
    func: () => { globalThis.__mitlesenRunning = false; } }).catch(() => {}))), 3000);
  if (!settings.recall) emptyOutbox();        // what was on its way out of a page meanwhile (on again: it is wanted)
}

chrome.storage.onChanged.addListener((ch, area) => {
  if (area !== 'local' || !ch.recall) return;
  const on = ch.recall.newValue === true;
  if (on === (ch.recall.oldValue === true)) return;
  // (background.js hears the same event first and tells the pages to hold)
  // (one after the other: switched on again at once, the new scripts must not be taken for the old ones)
  ready.then(() => { settings.recall = on; if (!on) readerTurn(stopReading); return fitReader(); });
});
chrome.tabs.onActivated.addListener(({ tabId }) => { ready.then(() => { if (settings.recall) chrome.tabs.get(tabId).then(readTab, () => {}); }); });
// a page that was on its way while the scripts were registered got none of them
chrome.tabs.onUpdated.addListener((id, ch, tab) => { if (ch.status === 'complete' && Date.now() - registeredAt < 60000) readTab(tab); });
chrome.windows.onFocusChanged.addListener((id) => {
  if (id === chrome.windows.WINDOW_ID_NONE) return;
  ready.then(() => { if (settings.recall) chrome.tabs.query({ active: true, windowId: id }).then(([t]) => readTab(t), () => {}); });
});
fitReader();
