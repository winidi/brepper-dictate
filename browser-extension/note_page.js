// Notes, the side in the page (put in by notes.js when it is needed, never before): where the person is on
// the page, and the small sign on a page that has notes. The sign lies in a closed shadow root made from the
// extension's own world: the page's scripts see that an empty element was added, nothing of what is in it.
(() => {
  const alive = () => { try { return !!chrome.runtime.id; } catch (e) { return false; } };
  if (globalThis.brepperNotes && globalThis.brepperNotes.alive()) return;
  if (globalThis.brepperNotes) globalThis.brepperNotes.hide();
  const line = (s) => String(s || '').replace(/\s+/g, ' ').trim();

  // ---------------------------------------------------------------- where the person is
  const ASIDE = 'nav,header,footer,aside,dialog,[role=navigation],[role=banner],[role=contentinfo],[role=complementary],[role=dialog],[aria-hidden=true]';
  const blockOf = (el) => { for (let e = el; e && e !== document.body && e !== document.documentElement; e = e.parentElement) { const d = getComputedStyle(e).display; if (!d.startsWith('inline') && d !== 'contents') return e; } return null; };
  // the words around a point, when a block is too long to be a place
  function wordsAt(x, y, whole) {
    const r = document.caretRangeFromPoint && document.caretRangeFromPoint(x, y);
    const n = r && r.startContainer;
    if (!n || n.nodeType !== 3) return whole.slice(0, 400);
    const near = Math.max(0, r.startOffset - 150), from = Math.max(near && n.data.indexOf(' ', near) + 1, 0);
    return line(n.data.slice(from, from + 400)) || whole.slice(0, 400);
  }
  function place() {
    const out = { quote: '', marked: false, lines: [], heading: '', second: null };
    const sel = getSelection(), own = document.activeElement;
    const picked = sel && !sel.isCollapsed && !(own && (own.isContentEditable || /^(input|textarea)$/i.test(own.localName))) ? line(sel.toString()) : '';
    const rows = new Map();          // block -> { text, top, bottom, x, y }
    for (let i = 1; i < 24; i++) {
      const y = innerHeight * i / 24;
      for (const part of [0.5, 0.3, 0.7]) {
        const x = innerWidth * part, el = document.elementFromPoint(x, y), b = el && blockOf(el);
        if (!b || rows.has(b) || b.closest(ASIDE) || b.isContentEditable) continue;
        const text = line(b.innerText);
        if (text.length < 3 || text.length > 60000) continue;
        const r = b.getBoundingClientRect();
        rows.set(b, { b, text: text.length > 600 ? wordsAt(x, y, text) : text, long: text.length > 600, top: r.top, bottom: r.bottom, y });
      }
    }
    // a box that only holds the others says nothing by itself
    const all = [...rows.values()].filter((r) => !(r.long && [...rows.keys()].some((b) => b !== r.b && r.b.contains(b)))).sort((a, b) => a.top - b.top || a.y - b.y);
    const mid = innerHeight * 0.42, off = (r) => (r.long ? Math.abs(r.y - mid) : r.top <= mid && r.bottom >= mid ? 0 : Math.min(Math.abs(r.top - mid), Math.abs(r.bottom - mid)));
    const says = all.filter((r) => r.text.length >= 40);
    const at = (says.length ? says : all).slice().sort((a, b) => off(a) - off(b))[0];
    out.quote = picked ? picked.slice(0, 2000) : at ? at.text : '';
    out.marked = !!picked;
    let top = at ? at.top : mid;
    if (picked) { const r = sel.getRangeAt(0).getBoundingClientRect(); if (r.height) top = r.top; }
    out.lines = all.map((r) => r.text).filter((t, i, a) => t !== out.quote && a.indexOf(t) === i).slice(0, 10);
    for (const h of document.querySelectorAll('h1,h2,h3,h4')) {
      const r = h.getBoundingClientRect();
      if (r.height && r.top <= top + 4 && !h.closest(ASIDE)) out.heading = line(h.innerText).slice(0, 300) || out.heading;
    }
    let most = innerWidth * innerHeight * 0.1;
    for (const v of document.querySelectorAll('video')) {
      const area = v.clientWidth * v.clientHeight;
      if (area > most && v.duration > 0 && v.currentTime > 0) { most = area; out.second = Math.floor(v.currentTime); }
    }
    return out;
  }

  // ---------------------------------------------------------------- the sign
  const LOOK = `:host{all:initial!important}
    @media print{.all{display:none}}
    .all{position:fixed;right:0;top:34%;z-index:2147483646;font:13px/1.45 system-ui,"Segoe UI",sans-serif;color:#27272a;display:flex;align-items:flex-start;justify-content:flex-end;pointer-events:none}
    button{font:inherit;color:inherit;background:none;border:0;padding:0;margin:0;cursor:pointer;text-align:left}
    button:focus-visible{outline:2px solid #ca8a04;outline-offset:1px}
    .sign{pointer-events:auto;min-width:20px;height:30px;padding:0 5px;border-radius:7px 0 0 7px;background:#fef3c7;border:1px solid #e7cf8a;border-right:0;color:#713f12;font-weight:600;font-size:12px;text-align:center;opacity:.72;box-shadow:0 1px 3px #0002}
    .sign:hover,.sign:focus-visible,.open .sign{opacity:1}
    .list{pointer-events:auto;box-sizing:border-box;width:min(300px,80vw);max-height:56vh;overflow:auto;background:#fffdf5;border:1px solid #e7cf8a;border-radius:10px 0 0 10px;box-shadow:0 6px 22px #0003;padding:6px 0}
    .note{display:block;width:100%;box-sizing:border-box;padding:7px 14px;white-space:pre-wrap;overflow-wrap:anywhere}
    .note:hover{background:#fef3c7}
    .when{display:block;color:#78716c;font-size:11.5px;margin-top:2px}
    .foot{display:flex;justify-content:flex-end;border-top:1px solid #f0e4bd;margin-top:4px;padding:6px 14px 2px;color:#78716c;font-size:12px}
    .foot button:hover{text-decoration:underline}
    .say{padding:7px 14px;color:#78716c}
    @media (prefers-color-scheme:dark){.all{color:#e7e5e4}.sign{background:#4a3b12;border-color:#6b561d;color:#fde68a}.list{background:#292524;border-color:#57482a}.note:hover{background:#3b3222}.when,.foot,.say{color:#a8a29e}.foot{border-color:#443a26}}`;
  let host = null, box = null, words = {}, open = false;
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
  // only the person's own hand counts, never a click the page makes
  const press = (b, f) => { b.type = 'button'; b.addEventListener('click', (ev) => { ev.stopPropagation(); if (ev.isTrusted) f(); }); return b; };
  function shut() { open = false; if (box) { box.classList.remove('open'); box.querySelector('.list')?.remove(); } }
  async function toggle() {
    if (open) { shut(); return; }
    open = true;
    box.classList.add('open');
    const list = el('div', 'list');
    list.setAttribute('role', 'dialog'); list.setAttribute('aria-label', words.name);
    box.prepend(list);
    const r = await chrome.runtime.sendMessage({ t: 'notes?' }).catch(() => null);
    if (!open || !list.isConnected) return;
    for (const n of (r && r.notes) || []) {
      const b = press(el('button', 'note', n.text), () => { shut(); chrome.runtime.sendMessage({ t: 'note-show', note: n.id }).catch(() => {}); });
      b.title = words.show;
      b.append(el('span', 'when', n.when));
      list.append(b);
    }
    if (!list.childElementCount) list.append(el('div', 'say', words.none));
    const foot = el('div', 'foot');
    foot.append(press(el('button', '', words.hide), () => { hide(); chrome.runtime.sendMessage({ t: 'notes-off' }).catch(() => {}); }));
    list.append(foot);
  }
  function show(n, say) {
    words = say;
    if (!host || !host.isConnected) {
      host = document.createElement('div');
      const root = host.attachShadow({ mode: 'closed' });
      const css = new CSSStyleSheet(); css.replaceSync(LOOK); root.adoptedStyleSheets = [css];
      box = el('div', 'all');
      box.append(press(el('button', 'sign'), toggle));
      box.addEventListener('keydown', (e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); shut(); box.querySelector('.sign').focus(); } });
      root.append(box);
      document.documentElement.append(host);          // beside the body: no text of the page (mitlesen.js reads none there)
    }
    const s = box.querySelector('.sign');
    s.textContent = String(n);
    s.title = say.name; s.setAttribute('aria-label', say.name);
    return true;
  }
  function hide() { shut(); if (host) host.remove(); host = box = null; return true; }
  addEventListener('pointerdown', (e) => { if (open && host && e.target !== host) shut(); }, { capture: true, passive: true });
  globalThis.brepperNotes = { alive, place, show, hide, look: () => ({ shown: !!(host && host.isConnected), open }) };
})();
