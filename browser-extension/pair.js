// "Connect by code": the person copies a code in Brepper's settings and pastes it into this extension's own window.
// It is the same secret that pair.json holds for an extension loaded from Brepper's folder, so the meeting
// (bridge.js) stays as it is: both sides prove that they know it, nobody says it.
// It is kept as a key that cannot be read out again, in the extension's own database: no page gets to it, no
// content script does, and neither does this window once it is stored.
const PAIR_CODE = /^\s*brepper[:\s-]*(\d{1,5})[:\s-]*((?:[0-9a-f]\s*){64})$/i;
const pairStore = (mode, work) => new Promise((ok, no) => {
  const r = indexedDB.open('pair', 1);
  r.onupgradeneeded = () => r.result.createObjectStore('keys');
  r.onerror = () => no(r.error);
  r.onsuccess = () => {
    const t = r.result.transaction('keys', mode), q = work(t.objectStore('keys'));
    t.oncomplete = () => { r.result.close(); ok(q && q.result); };
    t.onerror = t.onabort = () => { r.result.close(); no(t.error); };
  };
});
const pairKey = (bytes) => crypto.subtle.importKey('raw', bytes, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign', 'verify']);
const pastedKey = () => pairStore('readonly', (s) => s.get('brepper')).then((k) => k || null, () => null);
// The port the code names, null when it is no code of Brepper's.
async function pasteCode(text) {
  const m = PAIR_CODE.exec(String(text || '')), port = m ? Number(m[1]) : 0;
  if (!port || port > 65535) return null;
  const key = await pairKey(Uint8Array.from(m[2].replace(/\s/g, '').match(/../g), (x) => parseInt(x, 16)));
  await pairStore('readwrite', (s) => s.put(key, 'brepper'));
  return port;
}
