// The status page: is Brepper there, are pages read? The settings themselves live in Brepper.
const DE = (chrome.i18n.getUILanguage() || navigator.language || '').toLowerCase().startsWith('de');
const say = DE ? {
  on: 'Mit Brepper verbunden', off: 'Brepper ist gerade nicht erreichbar',
  stranger: 'Diese Erweiterung kennt dein Brepper noch nicht',
  strangerHelp: 'Drück in Brepper unter Einstellungen > Recall & Mach es auf „Code kopieren“ und füg den Code hier ein. Das ist einmal nötig.',
  wrong: 'Was hier antwortet, ist nicht dein Brepper, oder es hat inzwischen einen neuen Code',
  wrongHelp: 'Es wird nichts gesendet und nichts ausgeführt. Starte Brepper neu. Hilft das nicht, kopier dort unter Einstellungen > Recall & Mach es den Code und füg ihn hier ein.',
  code: 'Code aus Brepper', go: 'Verbinden', noCode: 'Das ist kein Code von Brepper. Kopier ihn dort noch einmal.', going: 'Verbinde …',
  doIt: 'Auch für ein älteres Brepper („Mach das“ vor Recall). Diese Verbindung prüft nicht, wer fragt: lass sie aus, wenn dein Brepper aktuell ist.',
  reading: 'Recall ist an: Seiten werden mitgelesen', held: 'Recall ist pausiert: es wird nichts gelesen', not: 'Recall ist aus: es wird nichts gelesen',
  waiting: (n) => ` (${n} Päckchen warten auf Brepper)`,
  where: 'Einstellungen (Recall an und aus, Pause, welche Seiten) findest du in Brepper unter Einstellungen.',
  never: 'Alles bleibt auf diesem Computer. Passwörter, Kartennummern und Inkognito-Fenster werden nie gelesen.',
  port: 'Anschluss',
  note: 'Was ist dir zu dieser Seite eingefallen?', keep: 'Notiz behalten', kept: 'Notiert.', lost: 'Das hat nicht geklappt. Läuft Brepper?',
  notes: (n) => (n === 1 ? '1 Notiz zu dieser Seite' : `${n} Notizen zu dieser Seite`),
} : {
  on: 'Connected to Brepper', off: 'Brepper cannot be reached right now',
  stranger: 'This extension does not know your Brepper yet',
  strangerHelp: 'In Brepper, under Settings > Recall & Do it, press "Copy the code" and paste the code here. That is needed once.',
  wrong: 'What answers here is not your Brepper, or it has a new code by now',
  wrongHelp: 'Nothing is sent and nothing is done. Start Brepper again. If that does not help, copy the code there under Settings > Recall & Do it and paste it here.',
  code: 'Code from Brepper', go: 'Connect', noCode: 'That is no code of Brepper\u2019s. Copy it there once more.', going: 'Connecting …',
  doIt: 'Also for an older Brepper ("Do it" before Recall). That line does not check who asks: leave it off when your Brepper is up to date.',
  reading: 'Recall is on: pages are read along', held: 'Recall is paused: nothing is read', not: 'Recall is off: nothing is read',
  waiting: (n) => ` (${n} parcels wait for Brepper)`,
  where: 'The settings (Recall on and off, pause, which pages) are in Brepper, under Settings.',
  never: 'Everything stays on this computer. Passwords, card numbers and incognito windows are never read.',
  port: 'Port',
  note: 'What came to your mind on this page?', keep: 'Keep note', kept: 'Kept.', lost: 'That did not work. Is Brepper running?',
  notes: (n) => (n === 1 ? '1 note on this page' : `${n} notes on this page`),
};
const el = (id) => document.getElementById(id);
document.documentElement.lang = DE ? 'de' : 'en';
el('where').textContent = say.where;
el('never').textContent = say.never;
el('port-name').textContent = say.port;
el('do-it-name').textContent = say.doIt;

function show(s) {
  if (!s) return;
  const odd = s.connected ? '' : s.line === 'stranger' || s.line === 'wrong' ? s.line : '';
  el('line').textContent = s.connected ? say.on : odd ? say[odd] : say.off;
  el('line-dot').className = 'dot' + (s.connected ? ' on' : odd ? ' bad' : '');
  el('help').hidden = !odd;
  el('help').textContent = odd ? say[odd + 'Help'] : '';
  el('code').hidden = !odd;
  if (s.connected) el('code-said').textContent = '';
  el('do-it').checked = s.doIt === true;
  el('read').textContent = (s.recall ? (s.paused ? say.held : say.reading) : say.not) + (s.waiting && !s.connected ? say.waiting(s.waiting) : '');
  el('read-dot').className = 'dot' + (s.recall ? (s.paused ? ' held' : ' on') : '');
  el('version').textContent = `${s.version} (${s.build})`;
  if (document.activeElement !== el('port')) el('port').value = s.port;
  noteField(s.connected && s.recall);
}
// A thought about the page in front, typed: it goes to Brepper with the place on the page (notes.js).
let noteAsked = false;
async function noteField(can) {
  if (noteAsked) { if (!can && !el('note-text').value) el('note').hidden = true; return; }
  if (!can) return;
  noteAsked = true;
  const r = await chrome.runtime.sendMessage({ t: 'note-page?' }).catch(() => null);
  el('note').hidden = !(r && r.can);
  if (r && r.n) el('note-said').textContent = say.notes(r.n);
}
el('note-text').placeholder = say.note; el('note-text').setAttribute('aria-label', say.note);
el('note-save').textContent = say.keep;
el('note-text').addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); el('note').requestSubmit(); } });
el('note').addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = el('note-text').value.trim();
  if (!text) return;
  el('note-save').disabled = true;
  const r = await chrome.runtime.sendMessage({ t: 'note+', text }).catch(() => null);
  el('note-save').disabled = false;
  el('note-said').textContent = r && r.ok ? say.kept : (r && r.error) || say.lost;
  if (r && r.ok) el('note-text').value = '';
});
const ask = () => chrome.runtime.sendMessage({ t: 'state?' }).then(show, () => {});
chrome.runtime.onMessage.addListener((m) => { if (m && m.t === 'state') show(m); });
el('code-text').placeholder = say.code;
el('code-text').setAttribute('aria-label', say.code);
el('code-go').textContent = say.go;
el('code').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const port = await pasteCode(el('code-text').value).catch(() => null);
  el('code-text').value = '';
  el('code-said').textContent = port ? say.going : say.noCode;
  if (!port) return;
  await chrome.storage.local.set({ sinkPort: port });
  chrome.runtime.sendMessage({ t: 'paired' }).catch(() => {});
  ask();
});
el('port').addEventListener('change', () => {
  const n = Number(el('port').value);
  if (Number.isInteger(n) && n >= 1 && n <= 65535) chrome.storage.local.set({ sinkPort: n });
});
el('do-it').addEventListener('change', () => { chrome.storage.local.set({ doIt: el('do-it').checked }); });
ask();
setInterval(ask, 1500);
