// The page's side of the PC control: clicks, types, scrolls and reads, in the page itself, by the
// numbers page_tree.js gave its controls. Everything is checked again right before it is done: the
// control is still there, still has the words Brepper was told, and can be seen. Passwords, codes and
// card numbers are never typed. A failure is an Error with a sentence; ops.js passes it on. What comes of a
// step is watched by page_rest.js, which is put into the page before this.
(() => {
  'use strict';
  const alive = () => { try { return !!chrome.runtime.id; } catch (e) { return false; } };
  if (globalThis.brepperOps && globalThis.brepperOps.alive()) return;
  // (the timers of a tab nobody sees come once a second at best: there the worker counts, see ops.js, beat)
  const plainly = (ms) => new Promise((r) => setTimeout(r, ms));
  const sleep = (ms) => (document.hidden ? chrome.runtime.sendMessage({ t: 'beat', ms }).catch(() => plainly(ms)) : plainly(ms));
  const t = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const up = (n) => n.assignedSlot || n.parentNode || n.host || null;
  const holds = (a, b) => { for (let n = b; n; n = up(n)) if (n === a) return true; return false; };

  // The control of a number, as long as it is the one Brepper was told: by its words, their numbers and prices
  // too, by what they are on, and one without words by its place, its address and its picture.
  function control(number, name) {
    const T = globalThis.brepperTree;
    let el = T && T.numbers.get(Number(number));
    if (el && !el.isConnected) el = T.again(Number(number));
    if (!el) return { why: 'That is no longer on the page.' };
    if (T.marks.get(Number(number)) !== T.mark(el) || (name && T.letters(name) !== T.letters(T.words(el)))) {
      return { why: `There is something else now${T.words(el) ? `: "${T.words(el)}"` : ''}. Look again.` };
    }
    return { el };
  }
  function deepAt(doc, x, y) {
    let e = doc.elementFromPoint(x, y);
    for (let n = 0; e && n < 20; n++) {
      let s = e.shadowRoot;
      if (!s && e.localName.includes('-')) try { s = chrome.dom.openOrClosedShadowRoot(e); } catch (x_) { s = null; }
      const i = s && s.elementFromPoint ? s.elementFromPoint(x, y) : null;
      if (!i || i === e || !holds(e, i)) break;
      e = i;
    }
    return e;
  }
  const boxAround = (el) => { const T = globalThis.brepperTree, b = T && T.areas && T.areas.get(el); return b && b.isConnected ? b : null; };      // (a field that is a box with a tiny input in it)
  const area = (el) => boxAround(el) || (/^(checkbox|radio)$/.test(el.type) && el.labels && el.labels[0] && el.getBoundingClientRect().width < 4 ? el.labels[0] : el);
  // A point of the control nothing lies over, brought into view when it is not; null: covered everywhere
  // (first where no button or link of its own lies: the middle of a line may be its "Delete")
  const PARTS = 'a[href],button,input,select,textarea,label,summary,[role=button],[role=checkbox],[role=switch],[role=link],[role=menuitem],[onclick],[contenteditable=true]';
  const partOf = (a, e) => { const p = e !== a && e.closest ? e.closest(PARTS) : null; return !!p && p !== a && holds(a, p); };
  function pointOf(el) {
    const a = area(el), w = el.ownerDocument.defaultView, T = globalThis.brepperTree;
    const line = !!(T && T.rows && T.rows.has(el)), parted = el.matches(PARTS) && !line ? false : !!(a.querySelector && a.querySelector(PARTS));
    let on = null;
    for (let again = 0; again < 2; again++) {
      if (parted) {
        const r = a.getBoundingClientRect();
        for (const fx of [0.5, 0.35, 0.65, 0.25, 0.75, 0.15, 0.85, 0.05]) for (const fy of [0.5, 0.25, 0.75, 0.1, 0.9]) {
          const x = r.left + r.width * fx, y = r.top + r.height * fy;
          if (x < 0 || y < 0 || x >= w.innerWidth || y >= w.innerHeight) continue;
          const e = deepAt(el.ownerDocument, x, y);
          if (!e || !holds(a, e)) continue;
          if (!partOf(a, e)) return { x, y, on: e };
          on = on || { x, y, on: a };
        }
        if (on && line) return on;
      }
      const boxes = [...a.getClientRects()].filter((r) => r.width > 1 && r.height > 1);
      for (const r of [a.getBoundingClientRect(), ...boxes]) {
        for (const [fx, fy] of [[0.5, 0.5], [0.2, 0.5], [0.8, 0.5], [0.5, 0.2], [0.5, 0.8], [0.05, 0.5], [0.5, 0.15], [0.5, 0.85], [0.15, 0.5], [0.85, 0.5]]) {
          const x = r.left + r.width * fx, y = r.top + r.height * fy;
          if (x < 0 || y < 0 || x >= w.innerWidth || y >= w.innerHeight) continue;
          const e = deepAt(el.ownerDocument, x, y);
          if (e && (holds(a, e) || holds(e, a) || (el.labels && [...el.labels].some((l) => holds(l, e))))) return { x, y, on: holds(a, e) ? e : a };
        }
      }
      a.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    }
    return null;
  }
  function overIt(el) {
    const r = area(el).getBoundingClientRect(), w = el.ownerDocument.defaultView;
    const e = deepAt(el.ownerDocument, Math.min(Math.max(r.left + r.width / 2, 0), w.innerWidth - 1), Math.min(Math.max(r.top + r.height / 2, 0), w.innerHeight - 1));
    for (let a = e; a; a = up(a)) if (a.nodeType === 1) { const s = t(a.getAttribute('aria-label') || a.innerText); if (s.length > 3) return s.slice(0, 60); }
    return '';
  }

  function mouse(on, type, p, more = {}) {
    const w = on.ownerDocument.defaultView;
    const o = { bubbles: true, cancelable: true, composed: true, view: w, clientX: p.x, clientY: p.y, screenX: p.x + w.screenX, screenY: p.y + w.screenY,
      button: 0, buttons: /down/.test(type) ? 1 : 0, detail: /^(click|mousedown|mouseup)$/.test(type) ? 1 : 0, ...more };
    if (type.startsWith('pointer') || type === 'click') return on.dispatchEvent(new PointerEvent(type, { ...o, pointerId: 1, isPrimary: true, pointerType: 'mouse', pressure: /down/.test(type) ? 0.5 : 0 }));
    return on.dispatchEvent(new MouseEvent(type, o));
  }
  function hover(on, p) {
    mouse(on, 'pointerover', p); mouse(on, 'pointerenter', p, { bubbles: false }); mouse(on, 'mouseover', p); mouse(on, 'mouseenter', p, { bubbles: false });
    mouse(on, 'pointermove', p); mouse(on, 'mousemove', p);
  }
  // The cursor goes there. A page that is not in front takes it without a word to its own code: the field that opens
  // its list when it gets the cursor is told here
  function cursorTo(el) {
    const doc = el.ownerDocument, was = doc.activeElement;
    el.focus({ preventScroll: true });
    if (doc.hasFocus() || doc.activeElement === was || !el.isConnected) return;
    const say = (on, type, to) => on.dispatchEvent(new FocusEvent(type, { bubbles: /in$|out$/.test(type), composed: true, relatedTarget: to, view: doc.defaultView }));
    if (was && was !== doc.body && was.isConnected) { say(was, 'blur', el); say(was, 'focusout', el); }
    say(el, 'focus', was); say(el, 'focusin', was);
  }
  function focusOn(el) {
    for (let a = el; a; a = up(a)) if (a.nodeType === 1 && a.matches('a[href],button,input,select,textarea,summary,[tabindex],[contenteditable]:not([contenteditable=false])')) { cursorTo(a); return; }
  }
  const forNobody = (el) => globalThis.brepperTree.forNobody(el);
  async function reachable(number, name) {
    const c = control(number, name);
    if (c.why || !forNobody(c.el)) return c;
    const p = pointOf(c.el);
    if (p) { hover(p.on, p); await sleep(60); }          // a page may show it by a script
    return forNobody(c.el) ? { why: 'Nobody can see that: it stays see-through with the mouse on it too.' } : control(number, name);
  }
  async function click(number, name) {
    const c = await reachable(number, name);
    if (c.why) return { error: c.why };
    const el = c.el, T = globalThis.brepperTree;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') return { error: 'That is switched off on the page right now.' };
    let p = pointOf(el);
    if (!p) { const o = overIt(el); return { error: o ? `Something lies over it: "${o}".` : 'Something lies over it.' }; }
    const Rest = globalThis.brepperRest;
    if (Rest.lived() < 120) {              // it does not know yet what moves here by itself
      await sleep(120);
      const again = control(number, name);
      if (again.why) return { error: again.why };
      p = pointOf(el) || p;
    }
    Rest.begin(el);
    const said = T.words(el), what = T.kind(el);
    hover(p.on, p);
    if (mouse(p.on, 'pointerdown', p)) { if (mouse(p.on, 'mousedown', p)) focusOn(p.on); } else focusOn(p.on);
    mouse(p.on, 'pointerup', p); mouse(p.on, 'mouseup', p);
    // a link that opens a tab of its own: the browser blocks that for a script's click, ops.js opens it
    const a = p.on.closest ? p.on.closest('a[href]') : null;
    const target = a && /^https?:/.test(a.href) && a.target && !/^_(self|parent|top)$/i.test(a.target) ? a.href : '';
    const go = p.on.isConnected ? mouse(p.on, 'click', p) : (el.click(), true);
    return { how: `clicked ${what} "${said}"`, ...(target && go ? { opens: target } : {}) };
  }

  // ------------------------------------------------------------------ typing
  function luhn(s) {
    const d = s.replace(/[ -]/g, '');
    if (!/^\d{13,19}$/.test(d)) return false;
    let n = 0;
    for (let i = 0; i < d.length; i++) { let x = +d[d.length - 1 - i]; if (i % 2) { x *= 2; if (x > 9) x -= 9; } n += x; }
    return n % 10 === 0;
  }
  const NO_TYPING = 'Passwords, codes and card numbers you type yourself.';
  function editable(el) {                  // the field itself: the control, or the one inside it
    if (/^(input|textarea)$/.test(el.localName) || el.isContentEditable) return el;
    const i = el.querySelector('input:not([type=hidden]),textarea,[contenteditable=true],[contenteditable=""],[contenteditable=plaintext-only]');
    if (i) return i;
    if (el.localName === 'label' && el.control) return el.control;
    let s = el.shadowRoot;
    if (!s && el.localName.includes('-')) try { s = chrome.dom.openOrClosedShadowRoot(el); } catch (e) { s = null; }
    return s ? s.querySelector('input:not([type=hidden]),textarea,[contenteditable=true]') : null;
  }
  const same = (a, b) => t(a.replace(/[\u200b\ufeff\u00a0]/g, ' ')) === t(b.replace(/\u00a0/g, ' '));
  const heldBy = (el) => (el.value !== undefined && !el.isContentEditable ? String(el.value) : (el.innerText || ''));
  function setValue(el, text) {
    const w = el.ownerDocument.defaultView;
    const proto = el.localName === 'textarea' ? w.HTMLTextAreaElement.prototype : w.HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, text);
    el.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, inputType: 'insertText', data: text }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function selectAll(el) {
    if (el.select && !el.isContentEditable) { el.select(); return; }
    const s = el.ownerDocument.defaultView.getSelection(), r = el.ownerDocument.createRange();
    r.selectNodeContents(el); s.removeAllRanges(); s.addRange(r);
  }
  function caretToEnd(el) {
    if (el.setSelectionRange && !el.isContentEditable) { try { el.setSelectionRange(el.value.length, el.value.length); } catch (e) { /* a number field has none */ } return; }
    const s = el.ownerDocument.defaultView.getSelection(), r = el.ownerDocument.createRange();
    r.selectNodeContents(el); r.collapse(false); s.removeAllRanges(); s.addRange(r);
  }
  // An answer to an email often has the emails before it in the same field, or the person's signature. What is written goes
  // before them, and they stay: with the whole field replaced, the one who gets it no longer sees what was written before.
  const CITED = '.gmail_quote,.gmail_quote_container,.gmail_signature,.gmail_attr,#appendonsend,#divRplyFwdMsg,#Signature,.yahoo_quoted,.protonmail_quote,.protonmail_signature_block,.moz-cite-prefix,.moz-signature,[name="quote"],blockquote[type="cite"]';
  const CITES = /^[ \t>]*(?:(?:am|on|le|el|il|op|em|w dniu|den)\b[^\n]{4,200}?\b(?:schrieb|wrote|a écrit|escribió|ha scritto|schreef|escreveu|napisał(?:\(a\))?|skrev)\b[^\n]{0,160}:|-{3,}[ \t]*(?:ursprüngliche|original|weitergeleitet|forwarded)[^\n]*|(?:von|from): [^\n]+\n[ \t]*(?:gesendet|datum|sent|date): )/im;
  function citedFrom(el, text) {
    if (!t(text) || CITES.test(text)) return null;                                      // emptied, or written with all of it
    if (!el.isContentEditable) { const m = el.localName === 'textarea' && CITES.exec(el.value); return m ? m.index : null; }
    const first = [...el.querySelectorAll(CITED)].filter((e) => t(e.innerText));
    if (CITES.test(el.innerText || '')) {
      const says = [...el.querySelectorAll('*')].filter((e) => { const m = CITES.exec(e.innerText || ''); return m && !t(e.innerText.slice(0, m.index)); });
      if (says.length) first.push(says[0]);
    }
    return first.sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_PRECEDING ? 1 : -1))[0] || null;
  }
  function selectBefore(el, node) {
    const s = el.ownerDocument.defaultView.getSelection(), r = el.ownerDocument.createRange();
    const upTo = (n) => { let q = n.previousSibling; while (q && q.nodeType === 3 && !t(q.data)) q = q.previousSibling; return q; };
    let p = upTo(node);                                 // into the line before the quote, not into it: that line is made where there is none
    while (p && (p.localName === 'hr' || p.id === 'appendonsend' && !t(p.innerText))) { node = p; p = upTo(node); }      // (the line drawn over it)
    if (!p && node.parentNode !== el) return selectBefore(el, node.parentNode);
    if (!p) { const d = el.ownerDocument.createElement('div'); d.append(el.ownerDocument.createElement('br')); node.before(d); p = d; }
    r.setStart(el, 0);
    if (p.nodeType === 3) r.setEnd(p, p.data.length); else if (p.localName === 'br') r.setEndBefore(p); else r.setEnd(p, t(p.innerText) ? p.childNodes.length : 0);
    s.removeAllRanges(); s.addRange(r);
  }
  // Some pages put another field in the place of the one that was clicked (a search that is only loaded then):
  // the one that has the caret now, if it may be typed into.
  function inItsPlace() {
    let el = document.activeElement;
    while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
    const f = el && el !== document.body ? editable(el) : null;
    return f && !globalThis.brepperTree.secret(f) && !f.disabled && !f.readOnly ? f : null;
  }
  // What a date or time field takes, and what people say: "9 Uhr", "14.30 Uhr", "24.12.2026".
  const FORMS = { time: '09:30', date: '2026-12-24', 'datetime-local': '2026-12-24T09:30', month: '2026-12', color: '#ff8800' };
  const two = (n) => String(n).padStart(2, '0');
  function asTime(text) {
    const m = /^(?:um |at )?(\d{1,2})(?:\s?[:.h]\s?(\d{2}))?\s*(?:uhr\s*(\d{1,2})?|h|([ap])\.?m\.?)?$/i.exec(text.trim());
    if (!m || +m[1] > 24 || +(m[2] || m[3] || 0) > 59) return '';
    const h = m[4] ? (+m[1] % 12) + (/p/i.test(m[4]) ? 12 : 0) : +m[1] % 24;
    return `${two(h)}:${two(m[2] || m[3] || 0)}`;
  }
  function asDate(text) {
    const m = /^(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4})$/.exec(text.trim());
    return m ? `${m[3]}-${two(m[2])}-${two(m[1])}` : '';
  }
  function asValue(type, text) {
    if (type === 'time') return asTime(text) || text;
    if (type === 'date') return asDate(text) || text;
    if (type !== 'datetime-local') return text;
    const m = /^(\S+?),?(?:T|\s+(?:um\s+|at\s+)?)(\d.*)$/.exec(text.trim());
    const day = m && (asDate(m[1]) || m[1]), time = m && asTime(m[2]);
    return day && time ? `${day}T${time}` : text;
  }
  // ------------------------------------------------------------------ sliders
  // A slider gets a number (or a share, "80 %") and is looked at afterwards: the page may stop at every fifth, or
  // not hear of it at all. One of the browser's own takes the value; one built of boxes takes the arrow keys, else
  // the pointer, as if its knob was drawn there.
  const number = (s) => { const m = /^\s*(-?\d+(?:[.,]\d+)?)\s*(%|prozent|percent)?\s*$/i.exec(s); return m ? { v: parseFloat(m[1].replace(',', '.')), share: !!m[2] } : null; };
  const aria = (el, a) => { const x = parseFloat(el.getAttribute('aria-value' + a)); return Number.isFinite(x) ? x : null; };
  function slider(el) {
    if (el.localName === 'input' && el.type === 'range') return el;
    if (el.getAttribute('role') === 'slider') return el;
    const own = [...el.querySelectorAll('input[type=range],[role=slider]')];
    return own.length === 1 && !/^(input|textarea|select)$/.test(el.localName) && !el.isContentEditable ? own[0] : null;
  }
  async function slide(el, text) {
    const want = number(text);
    if (!want) return { error: 'A slider takes a number.' };
    const own = el.localName === 'input';
    const low = own ? Number(el.min === '' ? 0 : el.min) : aria(el, 'min') ?? 0, high = own ? Number(el.max === '' ? 100 : el.max) : aria(el, 'max') ?? 100;
    const at = () => (own ? Number(el.value) : aria(el, 'now'));
    const to = want.share && !(low === 0 && high === 100) ? low + (high - low) * want.v / 100 : want.v;
    if (to < low || to > high) return { error: `It goes from ${low} to ${high}.` };
    const near = (high - low) / 200 + 1e-9;
    const says = () => { const v = at(); return { how: `the slider stands at ${v}`, holds: String(v), at: v }; };
    const heard = async () => { for (let i = 0; i < 6; i++) { await sleep(40); if (Math.abs(at() - to) <= near) return true; } return false; };
    if (own) {
      const step = el.step === 'any' ? 0 : Number(el.step) || 1;
      el.focus({ preventScroll: true });
      setValue(el, String(to));
      await sleep(120);
      if (el.isConnected && Math.abs(at() - to) <= Math.max(near, step / 2 + 1e-9)) return says();
      return { error: `The slider stands at ${at()}, not at ${to}.` };
    }
    const first = at();
    if (first === null) return { error: 'The slider does not say where it stands.' };
    el.focus({ preventScroll: true });
    const press = async (key, code) => {
      const o = { key, code: key, keyCode: code, which: code, bubbles: true, cancelable: true, composed: true, view: el.ownerDocument.defaultView };
      const was = at();
      el.dispatchEvent(new KeyboardEvent('keydown', o)); el.dispatchEvent(new KeyboardEvent('keyup', o));
      for (let i = 0; i < 4 && at() === was; i++) await sleep(i ? 25 : 0);
      return at() - was;
    };
    const end = performance.now() + 5000;
    if (Math.abs(at() - to) > near) {
      const gain = await press('ArrowRight', 39);          // how far one key goes, and which way
      if (gain) {
        for (let last = 1e18; performance.now() < end && Math.abs(at() - to) > near && Math.abs(at() - to) < last - 1e-9;) {
          last = Math.abs(at() - to);
          const more = (to - at()) * Math.sign(gain) > 0, was = at();
          await press(more ? 'ArrowRight' : 'ArrowLeft', more ? 39 : 37);
          if (Math.abs(at() - to) > last) { await press(more ? 'ArrowLeft' : 'ArrowRight', more ? 37 : 39); break; }
          if (at() === was) break;
        }
      }
    }
    if (Math.abs(at() - to) > near) {                      // the pointer: from the knob to that place on its track
      let track = el;
      for (let a = el; a && a.getBoundingClientRect && track === el; a = up(a)) { const q = a.getBoundingClientRect(); if (Math.max(q.width, q.height) > 3 * Math.max(8, Math.min(q.width, q.height)) && a !== el) track = a; else if (q.width > 700 && a !== el) break; }
      const q = track.getBoundingClientRect(), k = el.getBoundingClientRect(), upright = el.getAttribute('aria-orientation') === 'vertical' || q.height > q.width * 1.5;
      const share = (v) => (v - low) / (high - low || 1);
      const place = (v) => (upright ? { x: q.left + q.width / 2, y: q.bottom - q.height * share(v) } : { x: q.left + q.width * share(v), y: q.top + q.height / 2 });
      const from = { x: k.left + k.width / 2, y: k.top + k.height / 2 };
      const move = (kind, p, on) => { mouse(on, 'pointer' + kind, p, { buttons: kind === 'up' ? 0 : 1 }); mouse(on, 'mouse' + kind, p, { buttons: kind === 'up' ? 0 : 1 }); };
      move('down', from, el);
      for (let i = 1; i <= 6; i++) { const b = place(to); move('move', { x: from.x + (b.x - from.x) * i / 6, y: from.y + (b.y - from.y) * i / 6 }, el); await sleep(16); }
      move('up', place(to), el);
      await heard();
    }
    const off = Math.abs(at() - to);
    if (off <= Math.max(near, (high - low) * 0.06)) return says();
    return { error: `The slider stands at ${at()} and does not go to ${to}.` };
  }

  // ------------------------------------------------------------------ marking words
  // Marks a word or a passage in the text of the page as dragging over it would: in the field that is meant, in the
  // one with the cursor, else wherever it stands. The same words again: the next place.
  const flat = (s) => (s || '').replace(/[\u200b\ufeff]/g, '').replace(/[\s\u00a0]+/g, ' ');
  const EDIT = 'textarea,input[type=text],input:not([type]),[contenteditable=true],[contenteditable=""],[contenteditable=plaintext-only]';
  const alone = (whole, i, n) => !/[\p{L}\p{N}]/u.test(whole[i - 1] || '') && !/[\p{L}\p{N}]/u.test(whole[i + n] || '');
  function placesIn(whole, want) {                // [start, end) of the words in a text whose gaps may be of any width
    const re = new RegExp(want.split(' ').map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('[\\s\\u00a0\\u200b\\ufeff]+'), 'giu');
    const all = [...whole.matchAll(re)].map((m) => [m.index, m.index + m[0].length]);
    const good = all.filter(([a, b]) => alone(whole, a, b - a));
    return good.length ? good : all;
  }
  // The text of an editor or a page as one string, and for a place in it the node and the letter where it is.
  function textOf(el) {
    const nodes = [], doc = el.ownerDocument, w = doc.createTreeWalker(el, 4);
    let whole = '', last = null;
    const block = (n) => { let a = n.parentElement; while (a && a !== el && /^(inline|contents)/.test(getComputedStyle(a).display)) a = a.parentElement; return a; };
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.data || !n.parentElement || /^(script|style|noscript|template)$/.test(n.parentElement.localName) || !n.parentElement.checkVisibility()) continue;
      const b = block(n);
      if (last && b !== last) whole += '\n';               // the end of a line is a gap too
      last = b;
      nodes.push([whole.length, n]); whole += n.data;
    }
    const spot = (at, end) => { let k = nodes.findLastIndex(([from]) => (end ? from < at : from <= at)); if (k < 0) k = 0; const [from, n] = nodes[k]; return [n, Math.min(at - from, n.data.length)]; };
    return { whole, spot };
  }
  // ------------------------------------------------------------------ changing words of a text (pc_text.py)
  // Takes words out of a text, or puts others in their place, and nothing else of it: the passage is marked and typed
  // over, and what stands there then is compared with what has to. Anything else is taken back.
  const plain = (s) => (s || '').replace(/[\u200b\ufeff]/g, '').replace(/\u00a0/g, ' ').replace(/\r\n?/g, '\n').replace(/\n+$/, '');
  const near = (s) => plain(s).replace(/[ \t]+/g, ' ').replace(/ ?\n[ \n]*/g, '\n').trim();
  const whole_ = (el) => (el.value !== undefined && !el.isContentEditable ? String(el.value) : textOf(el).whole);
  function gapToo(v, a, b) {                      // the gap beside words that go, or the line they stood in alone
    const left = /(?:\s+(?:und|oder|sowie|and|or|&)|\s*,)[ \t\u00a0]*$/i.exec(v.slice(0, a)), right = /^[ \t\u00a0]*(?:(?:und|oder|sowie|and|or|&)[ \t\u00a0]+|,[ \t\u00a0]*)/i.exec(v.slice(b));
    if (left && (/^[ \t\u00a0]*(?:$|[\n.;:!?)])/.test(v.slice(b)) || left[0].trim() === ',' && right && !/^[ \t\u00a0]*,/.test(v.slice(b)))) a = left.index;         // no "and" is left at an end
    else if (right && /(?:^|[\n:(])[ \t\u00a0]*$/.test(v.slice(0, a))) b += right[0].length;
    const before = v.slice(0, a), after = v.slice(b), sp = /[ \t\u00a0]/;
    if ((!before || before.endsWith('\n')) && (!after || after[0] === '\n')) return after ? [a, b + 1] : [before ? a - 1 : a, b];
    if (sp.test(before.slice(-1)) && (!after || /[\s,.;:!?)]/.test(after[0]))) return [a - 1, b];
    if (sp.test(after[0] || '') && (!before || /[\n(]$/.test(before))) return [a, b + 1];
    return [a, b];
  }
  async function change(number_, name, old, neu, every) {
    const T = globalThis.brepperTree, want = flat(String(old || '')).trim();
    neu = String(neu || '');
    if (!want) return { error: 'The words to change are missing.' };
    let el = null;
    if (number_) {
      const c = control(number_, name);
      if (c.why) return { error: c.why };
      el = editable(c.el);
    }
    if (!el) {
      let active = document.activeElement;
      while (active && active.shadowRoot && active.shadowRoot.activeElement) active = active.shadowRoot.activeElement;
      const all = [active && active !== document.body && editable(active), ...[...document.querySelectorAll(EDIT)].filter((e) => inSight(e))].filter((e) => e && !T.secret(e));
      el = all.find((e) => placesIn(whole_(e), want).length);
    }
    if (!el) return { error: number_ ? 'Nothing can be written there.' : `"${want.slice(0, 60)}" does not stand in a field here.` };
    if (T.secret(el)) return { error: NO_TYPING };
    if (el.readOnly || el.disabled) return { error: 'Nothing can be written there.' };
    if (el.isContentEditable) while (el.parentElement && el.parentElement.isContentEditable) el = el.parentElement;
    const doc = el.ownerDocument, box = !el.isContentEditable, before = whole_(el), hits = placesIn(before, want);
    if (!hits.length) return { error: `"${want.slice(0, 60)}" does not stand there. Take the words exactly as the text has them.` };
    if (hits.length > 1 && !every) return { error: `"${want.slice(0, 60)}" stands there ${hits.length} times. Give the words around it too, on both sides of the =>, or begin with "all:" to change every one.` };
    // "und Eier => und" takes the eggs out, and what goes along with them: only the rest of the words is the passage
    const had = want.split(/\s+/), has = neu.split(/\s+/).filter(Boolean), same = (x) => x.length === has.length && x.every((w, i) => w === has[i]);
    if (has.length && has.length < had.length && (same(had.slice(0, has.length)) || same(had.slice(-has.length)))) {
      const front = same(had.slice(0, has.length)), cut = new RegExp(front ? `^(?:\\S+\\s+){${has.length}}` : `(?:\\s+\\S+){${has.length}}$`);
      const parts = hits.map(([a, b]) => [a, b, cut.exec(before.slice(a, b))]);
      if (parts.every((p) => p[2])) { hits.forEach((h, i) => { const [a, b, m] = parts[i]; hits[i] = front ? [a + m[0].length, b] : [a, a + m.index]; }); neu = ''; }
    }
    let after = before;
    const spans = hits.map(([a, b]) => (neu ? [a, b] : gapToo(before, a, b)));
    for (const [a, b] of [...spans].reverse()) after = after.slice(0, a) + neu + after.slice(b);
    const right = async () => { for (const ms of [20, 60, 150, 300]) { await sleep(ms); if (el.isConnected && near(whole_(el)) === near(after)) return true; } return false; };
    const backTo = async () => {
      for (let i = 0; i < 12 && near(whole_(el)) !== near(before); i++) { try { if (!doc.execCommand('undo')) break; } catch (e) { break; } await sleep(40); }
      if (box && el.value !== before) { setValue(el, before); await sleep(40); }
      return near(whole_(el)) === near(before);
    };
    el.scrollIntoView({ block: 'nearest', behavior: 'instant' }); el.focus({ preventScroll: true });
    await sleep(40);
    for (let i = spans.length - 1; i >= 0; i--) {             // from the end: the places before stay where they are
      const [a, b] = spans[i];
      if (box) { try { el.setSelectionRange(a, b); } catch (e) { break; } } else {     // a date, a number: written anew as a whole below
        const { spot } = textOf(el), [n, o] = spot(a, false), [m, q] = spot(b, true);
        doc.defaultView.getSelection().setBaseAndExtent(n, o, m, q);
        await sleep(60);                                      // (editors take it over in a later turn)
      }
      const was = whole_(el), type_ = neu ? 'insertText' : 'deleteContentBackward';
      let ok = false;
      // an editor that keeps its text itself is asked first; it stops the event and draws the text
      if (!box && !neu.includes('\n')) ok = !el.dispatchEvent(new InputEvent('beforeinput', { inputType: type_, data: neu || null, bubbles: true, cancelable: true, composed: true }));
      if (ok) for (let k = 0; k < 10 && whole_(el) === was; k++) await sleep(16);
      if (whole_(el) === was) try { neu ? doc.execCommand('insertText', false, neu) : doc.execCommand('delete'); } catch (e) { /* compared below */ }
      await sleep(16);
    }
    let done = await right();
    if (!done && box && await backTo()) { setValue(el, after); done = await right(); }
    if (box && done) el.dispatchEvent(new Event('change', { bubbles: true }));
    if (done) {
      const at = Math.max(0, spans[0][0] - 60);
      return { how: `changed; the text reads "${t(whole_(el).slice(at, spans[0][0] + neu.length + 60))}" there now` };
    }
    return { error: await backTo() ? 'The page took it in another way, so it was taken back; the text is what it was before.'
      : 'The text changed in another way and could not be put back. Stop now and tell the person to press Ctrl+Z in there.' };
  }
  // how the marked words look: bold letters are no words on the page, and nobody would know that it worked
  function marked() {
    const s = getSelection();
    if (!s.rangeCount || s.isCollapsed) return {};
    const r = s.getRangeAt(0), out = [];
    let nodes = [], w = document.createTreeWalker(r.commonAncestorContainer, 4);
    if (r.commonAncestorContainer.nodeType === 3) nodes = [r.commonAncestorContainer];
    else for (let n = w.nextNode(); n && nodes.length < 60; n = w.nextNode()) if (r.intersectsNode(n) && t(n.data) && !(n === r.endContainer && r.endOffset === 0) && !(n === r.startContainer && r.startOffset === n.data.length)) nodes.push(n);
    if (!nodes.length) return {};
    const all = (f) => nodes.every((n) => { for (let a = n.parentElement; a; a = a.parentElement) { if (f(getComputedStyle(a))) return true; if (!/inline/.test(getComputedStyle(a).display)) return false; } return false; });
    if (nodes.every((n) => Number(getComputedStyle(n.parentElement).fontWeight) >= 600)) out.push('bold');
    if (nodes.every((n) => getComputedStyle(n.parentElement).fontStyle === 'italic')) out.push('italic');
    if (all((c) => /underline/.test(c.textDecorationLine))) out.push('underlined');
    if (all((c) => /line-through/.test(c.textDecorationLine))) out.push('crossed out');
    return { look: out.join(', ') || 'plain' };
  }
  // all a field holds, for one that looks whether it took what was typed
  function heldText(number_, name) {
    const c = control(number_, name);
    const el = c.why ? null : editable(c.el);
    return !el || globalThis.brepperTree.secret(el) ? {} : { text: plain(whole_(el)) };
  }
  async function mark(number_, name, text) {
    const T = globalThis.brepperTree, want = flat(String(text || '')).trim();
    if (!want) return { error: 'The words to mark are missing.' };
    let el = null;
    if (number_) {
      const c = control(number_, name);
      if (c.why) return { error: c.why };
      el = editable(c.el) || c.el;
      if (T.secret(el)) return { error: NO_TYPING };
    }
    const has_ = (e) => !!e && placesIn(whole_(e), want).length > 0;       // (its lines are gaps too: a passage goes over several of them)
    let active = document.activeElement;
    while (active && active.shadowRoot && active.shadowRoot.activeElement) active = active.shadowRoot.activeElement;
    const where = [el, active && active !== document.body && editable(active), ...[...document.querySelectorAll(EDIT)].filter((e) => inSight(e) && !T.secret(e)), document.body];
    el = where.find(has_);
    const each = want.split(' ');
    if (!el && each.length > 1 && where.some((e) => e && ((v) => each.every((w) => placesIn(v, w).length))(whole_(e))))
      return { error: `"${want.slice(0, 60)}" does not stand there in one piece. Only one place can be marked at a time: mark the first, do with it what is to be done, then the next.` };
    if (!el) return { error: `"${want.slice(0, 60)}" does not stand there.` };
    const told = (i, n) => ({ how: `marked "${want.slice(0, 80)}"${n > 1 ? ` (place ${i + 1} of ${n}; mark it again for the next one)` : ''}` });
    if (el.value !== undefined && !el.isContentEditable) {
      const all = placesIn(String(el.value), want), had = all.findIndex(([a, b]) => el.selectionStart === a && el.selectionEnd === b), i = (had + 1) % all.length;
      el.scrollIntoView({ block: 'nearest', behavior: 'instant' }); el.focus({ preventScroll: true });
      el.setSelectionRange(all[i][0], all[i][1]);
      return el.selectionStart === all[i][0] && el.selectionEnd === all[i][1] ? told(i, all.length) : { error: 'The words could not be marked.' };
    }
    const { whole, spot } = textOf(el), doc = el.ownerDocument;
    const all = placesIn(whole, want);
    if (!all.length) return { error: `"${want.slice(0, 60)}" does not stand there.` };
    const s = doc.defaultView.getSelection();
    const now = s.rangeCount ? s.getRangeAt(0) : null;
    const had = now ? all.findIndex(([a, b]) => { const [n, o] = spot(a, false), [m, q] = spot(b, true); return now.startContainer === n && now.startOffset === o && now.endContainer === m && now.endOffset === q; }) : -1;
    const i = (had + 1) % all.length, [n, o] = spot(all[i][0], false), [m, q] = spot(all[i][1], true);
    n.parentElement.scrollIntoView({ block: 'nearest', behavior: 'instant' });
    const host = n.parentElement.closest('[contenteditable]:not([contenteditable=false])');
    if (host && host.isContentEditable) {
      let top = host;
      while (top.parentElement && top.parentElement.isContentEditable) top = top.parentElement;
      top.focus({ preventScroll: true });
      await sleep(40);
    }
    s.setBaseAndExtent(n, o, m, q);
    await sleep(80);                                       // editors take it over in a later turn, some put their own back
    return flat(s.toString()).trim().toLowerCase() === want.toLowerCase() ? told(i, all.length) : { error: 'The words could not be marked.' };
  }

  // ------------------------------------------------------------------ where something is dropped
  // The place words stand for as the end of a drag, in the page's units: a column by its heading, a folder, a box to
  // drop files in. A heading stands for all of the part of the page under it that does not hold what is dragged.
  function dropAt(words, number_) {
    const T = globalThis.brepperTree, src = number_ ? T.numbers.get(Number(number_)) : null, want = flat(words).trim().toLowerCase();
    const hits = [];
    for (const e of document.querySelectorAll('body *')) {
      if (e.children.length > 6 || /^(script|style|option|template)$/.test(e.localName) || (src && holds(src, e))) continue;
      const own = flat(t(e.innerText) || e.getAttribute('aria-label') || '').trim().toLowerCase();
      if (!own.includes(want) || own.length > want.length + 40 || !inSight(e)) continue;
      hits.push([own === want ? 0 : own.replace(/[\s\d()·•:-]+/g, ' ').trim() === want ? 1 : 2, own.length, e]);
    }
    hits.sort((a, b) => a[0] - b[0] || a[1] - b[1] || (holds(a[2], b[2]) ? 1 : -1));
    if (!hits.length) return { error: `"${words}" is not on the page.` };
    const el = hits[0][2];
    let box = el;
    for (let a = up(el); a && a.getBoundingClientRect && a !== document.body && a !== document.documentElement; a = up(a)) {
      const r = a.getBoundingClientRect();
      if (src && holds(a, src) && src !== a) break;
      // one part of several of the same make (the columns of a board) is what its heading stands for
      if (box !== el && box.parentElement && [...box.parentElement.children].some((c) => c !== box && c.tagName === box.tagName && c.className === box.className && c.children.length)) break;
      if (r.width * r.height > innerWidth * innerHeight * 0.7) break;
      box = a;
    }
    if (src && holds(box, src)) return { there: true };
    const r = box.getBoundingClientRect(), h = el.getBoundingClientRect();
    if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) box.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    const b = box.getBoundingClientRect();
    const kids = [...box.querySelectorAll('*')].map((e) => e.getBoundingClientRect()).filter((q) => q.height > 8 && q.height < b.height * 0.7);
    const low = kids.length ? Math.max(...kids.map((q) => q.bottom)) : h.bottom;
    const free = b.bottom - low > 16 ? Math.min(low + 24, (low + b.bottom) / 2) : b.height > h.height * 2.2 ? Math.max(h.bottom + 10, b.bottom - Math.min(24, b.height * 0.2)) : b.top + b.height / 2;
    return { x: Math.round(b.left + b.width / 2), y: Math.round(Math.min(Math.max(free, 4), innerHeight - 6)), w: Math.round(b.width), h: Math.round(b.height), top: Math.round(b.top), left: Math.round(b.left), words: t(el.innerText || el.getAttribute('aria-label')).slice(0, 80) };
  }

  async function type(number, name, text, submit, add) {
    text = String(text === undefined || text === null ? '' : text);
    const c = await reachable(number, name);
    if (c.why) return { error: c.why };
    const T = globalThis.brepperTree;
    const knob = slider(c.el);
    if (knob) return knob.getAttribute('aria-disabled') === 'true' || knob.disabled ? { error: 'That is switched off on the page right now.' } : slide(knob, text);
    let el = editable(c.el);
    if (!el) return { error: 'Nothing can be typed there.' };
    if (T.secret(el) || T.secret(c.el) || luhn(text)) return { error: NO_TYPING };
    if (el.disabled || el.readOnly) return { error: 'Nothing can be typed there right now.' };
    if (el.type === 'checkbox' || el.type === 'radio' || el.type === 'file' || /^(submit|button|reset|image)$/.test(el.type)) return { error: 'Nothing can be typed there.' };
    const p = pointOf(el);
    if (!p) { const o = overIt(el); return { error: o ? `Something lies over it: "${o}".` : 'Something lies over it.' }; }
    const Rest = globalThis.brepperRest;
    const calm = () => Rest.wait({ react: 32, quiet: 40, most: 320, patience: 320 });
    Rest.begin(el);
    hover(p.on, p);
    if (mouse(p.on, 'pointerdown', p) && mouse(p.on, 'mousedown', p)) cursorTo(el);
    mouse(p.on, 'pointerup', p); mouse(p.on, 'mouseup', p); mouse(p.on, 'click', p);
    await calm();
    for (let i = 0; i < 8 && !el.isConnected; i++) { const f = inItsPlace(); if (f) el = f; else await sleep(60); }
    if (!el.isConnected) return { error: 'That is no longer on the page.' };
    el.focus({ preventScroll: true });
    const doc = el.ownerDocument;
    const had = heldBy(el), cited = add ? null : citedFrom(el, text), rest = typeof cited === 'number' ? '\n\n' + el.value.slice(cited) : '';
    const want = add && had ? had + text : text + rest;
    if (!el.isContentEditable) {
      const typed = /^(text|search|email|url|tel|password|number|)$/.test(el.type) || el.localName === 'textarea';
      if (typed) {
        // as typed by hand (the page gets real input events, Ctrl+Z works), else set
        if (add) caretToEnd(el); else if (rest) el.setSelectionRange(0, cited); else selectAll(el);
        let ok = false;
        try { ok = text ? doc.execCommand('insertText', false, rest ? text + '\n\n' : text) : doc.execCommand('delete'); } catch (e) { ok = false; }
        await sleep(16);
        if (!ok || (!same(el.value, want) && !el.value)) setValue(el, want);
        else el.dispatchEvent(new Event('change', { bubbles: true }));
      } else setValue(el, asValue(el.type, want));      // dates, times, colours, sliders: only as their value
      await calm();
      if (!el.isConnected) {               // replaced while it was typed into: the text went along, or is typed once more
        await sleep(250);
        const f = inItsPlace();
        if (!f || f.isContentEditable) return { error: 'The page did not take the text.' };
        el = f;
        if (!same(el.value, want)) { selectAll(el); try { doc.execCommand('insertText', false, want); } catch (e) { setValue(el, want); } await sleep(80); }
      }
      if (text && !el.value) return { error: `The field does not take "${text.slice(0, 40)}".${FORMS[el.type] ? ` It takes this form: ${FORMS[el.type]}` : ''}` };
    } else {
      if (add || !t(had)) caretToEnd(el); else if (cited) selectBefore(el, cited); else selectAll(el);
      await sleep(60);                     // (editors take the selection over in a later turn)
      const before = heldBy(el);
      const arrived = () => { const h = heldBy(el); return text ? h !== before && t(h).includes(t(text.split('\n').filter((x) => t(x)).pop() || text).slice(-40)) : !t(h); };
      const lines = text.includes('\n');
      // Each way says whether something was done. An editor that keeps its text itself is asked first (it
      // stops the event and draws the text): text put in past it would be lost at its next drawing.
      const ways = [
        () => !lines && !el.dispatchEvent(new InputEvent('beforeinput', { inputType: text ? 'insertText' : 'deleteContentBackward', data: text || null, bubbles: true, cancelable: true, composed: true })),
        () => !lines && (text ? doc.execCommand('insertText', false, text) : doc.execCommand('delete')),
        () => {                            // several lines, and editors that only take a paste
          const d = new DataTransfer();
          d.setData('text/plain', text);
          return !el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: d, bubbles: true, cancelable: true, composed: true }));
        },
        () => text.split('\n').every((x, i) => (i ? doc.execCommand('insertParagraph') || doc.execCommand('insertLineBreak') : true) && (!x || doc.execCommand('insertText', false, x))),
      ];
      let done = false;
      for (const w of ways) {
        let did = false;
        try { did = w(); } catch (e) { /* the next way */ }
        if (!did && heldBy(el) === before) continue;
        for (let i = 0; i < 25 && !done; i++) { await sleep(16); done = arrived(); }
        if (done) break;
        if (heldBy(el) !== before) { done = true; break; }        // something came: a second way would double it
      }
      if (!done) return { error: 'The page did not take the text.' };
    }
    let how = `typed into "${T.words(c.el) || 'the field'}"`;
    const holds = el.isConnected ? heldBy(el).slice(0, 2000) : '';
    if (submit) how += enter(el) ? ' and sent' : ' and pressed Enter';
    // its suggestions come a while after the last letter
    const lists = !submit && !!text && (el.getAttribute('role') === 'combobox' || !!el.getAttribute('aria-autocomplete') || el.getAttribute('aria-haspopup') === 'listbox');
    return { how, holds, ...(lists ? { lists } : {}) };
  }
  // Enter, as the page hears it; when nothing took it, the field's form is sent as a browser would
  function enter(el) {
    const o = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true, view: el.ownerDocument.defaultView };
    const go = el.dispatchEvent(new KeyboardEvent('keydown', o));
    const go2 = go && el.dispatchEvent(new KeyboardEvent('keypress', { ...o, charCode: 13 }));
    el.dispatchEvent(new KeyboardEvent('keyup', o));
    if (go && go2 && el.localName === 'input' && el.form && el.isConnected) {
      const b = [...el.form.elements].find((x) => (x.localName === 'button' || x.localName === 'input') && /^(submit|image)$/.test(x.type) && !x.disabled);
      try { el.form.requestSubmit(b || undefined); } catch (e) { return false; }
      return true;
    }
    return false;
  }

  // ------------------------------------------------------------------ scrolling and reading
  const scrollable = (e, d) => e.scrollHeight > e.clientHeight + 8 && /(auto|scroll|overlay)/.test(getComputedStyle(e).overflowY)
    && (d === 0 || (d > 0 ? e.scrollTop + e.clientHeight < e.scrollHeight - 2 : e.scrollTop > 2));
  function boxToScroll(d) {
    const s = document.scrollingElement || document.documentElement;
    const pageCan = s.scrollHeight > innerHeight + 8 && (d === 0 || (d > 0 ? s.scrollTop + innerHeight < s.scrollHeight - 2 : s.scrollTop > 2));
    // an open dialog scrolls first; then the page itself; then the largest box in view
    let best = null, size = 0, top = null;
    for (const [fx, fy] of [[0.5, 0.5], [0.3, 0.5], [0.7, 0.5], [0.5, 0.25], [0.5, 0.8], [0.12, 0.5], [0.88, 0.5]]) {
      for (let e = deepAt(document, innerWidth * fx, innerHeight * fy); e; e = up(e)) {
        if (e.nodeType !== 1 || e === s || e === document.body || !scrollable(e, d)) continue;
        let modal = false;
        try { modal = !!e.closest('dialog[open],[aria-modal=true]'); } catch (x) { modal = false; }
        const a = e.clientWidth * e.clientHeight;
        if (modal && !top) top = e;
        if (a > size) { size = a; best = e; }
      }
    }
    return top || (pageCan ? s : best || s);
  }
  // What can be read in the part that is in view, to tell whether scrolling led to anything: the headings
  // there, else the first and the last line. (The text of a page is the whole of it, wherever one is.)
  function sight(box, s) {
    const f = box === s ? { top: 0, bottom: innerHeight } : box.getBoundingClientRect();
    const here = (e) => { const r = e.getBoundingClientRect(); return r.height > 1 && r.width > 1 && r.top >= f.top - 4 && r.top < f.bottom - 8; };
    const words = (x) => String(x || '').replace(/\s+/g, ' ').trim().slice(0, 70);
    const heads = [...document.querySelectorAll('h1,h2,h3,h4,[role=heading]')].slice(0, 2000).filter((h) => words(h.textContent) && here(h));
    if (heads.length) return heads.slice(0, 4).map((h) => words(h.textContent));
    const w = document.createTreeWalker(box === s ? document.body : box, NodeFilter.SHOW_TEXT);
    let first = '', last = '', left = 20000;
    for (let n = w.nextNode(); n && left > 0; n = w.nextNode(), left -= 1) {
      const e = n.parentElement;
      if (!/\S{2}/.test(n.data) || !e || NO_TEXT.has(e.localName) || e.closest('header,nav,[role=banner],[role=navigation]') || !here(e)) continue;
      last = words(n.data);
      first = first || last;
    }
    return first === last ? [first].filter(Boolean) : [first, last];
  }
  // to: down, up, top, bottom, or "=1200" for that very place.
  async function scroll(to, pages) {
    const d = to === 'up' || to === 'top' ? -1 : 1;
    const e = boxToScroll(d);
    const s = document.scrollingElement || document.documentElement;
    const h = e === s ? innerHeight : e.clientHeight;
    const was = e.scrollTop;
    const y = /^=\d+$/.test(to) ? Number(to.slice(1)) : to === 'top' ? 0 : to === 'bottom' ? e.scrollHeight : e.scrollTop + d * h * 0.85 * Math.min(50, Math.max(0.1, Number(pages) || 1));
    globalThis.brepperRest.begin(null);
    e.scrollTo({ top: y, behavior: 'instant' });
    if (document.hidden) (e === s ? document : e).dispatchEvent(new Event('scroll', { bubbles: e === s }));       // (the browser only tells it with the next picture, and there is none)
    await globalThis.brepperRest.wait({ react: 80, quiet: 48, most: 400, patience: 1200 });      // (a list that only draws the rows in view)
    return { y: Math.round(e.scrollTop), below: Math.max(0, Math.round(e.scrollHeight - e.scrollTop - h)), was: Math.round(was), high: Math.round(h),
      moved: Math.abs(e.scrollTop - was) > 1, sight: sight(e, s) };
  }

  const NO_TEXT = new Set(['script', 'style', 'noscript', 'template', 'textarea', 'select', 'datalist', 'head', 'object', 'audio', 'video', 'canvas', 'svg']);
  const inView = (n) => { const r = n.getBoundingClientRect(), w = n.ownerDocument.defaultView; return r.bottom > 0 && r.top < w.innerHeight; };
  // The text of an element as it is read: shadow roots where they stand, frames of the same origin, a
  // new line per box, nothing that is hidden.
  function readable(root, max) {
    const out = [];
    let size = 0;
    const add = (s) => { out.push(s); size += s.length; };
    const walk = (n) => {
      if (size > max) return;
      if (n.nodeType === 3) { if (/\S/.test(n.data)) add(n.data.replace(/\s+/g, ' ')); else if (n.data) add(' '); return; }
      if (n.nodeType === 11 || n.nodeType === 9) { for (const c of n.childNodes) walk(c); return; }
      if (n.nodeType !== 1 || NO_TEXT.has(n.localName)) return;
      const w = n.ownerDocument.defaultView;
      const s = w ? w.getComputedStyle(n) : null;
      if (!s || s.display === 'none' || (s.visibility !== 'visible' && !n.children.length)) return;
      if (n.localName === 'br') { add('\n'); return; }
      if (s.opacity === '0' && inView(n)) return;           // (further down it often only fades in once one is there)
      if (n.localName === 'iframe') { let d = null; try { d = n.contentDocument; } catch (e) { d = null; } if (d && d.body) { add('\n'); walk(d.body); add('\n'); } return; }
      const block = !/^(inline|contents|ruby)/.test(s.display);
      if (block) add('\n');
      const row = n.localName === 'tr' || s.display === 'table-row' ? out.length : -1;
      if (n.localName === 'td' || n.localName === 'th') add(' | ');
      if (n.localName === 'li') add('- ');
      let sh = n.shadowRoot;
      if (!sh && n.localName.includes('-')) try { sh = chrome.dom.openOrClosedShadowRoot(n); } catch (e) { sh = null; }
      if (sh) walk(sh);
      else if (n.localName === 'slot') for (const c of n.assignedNodes().length ? n.assignedNodes() : n.childNodes) walk(c);
      else for (const c of n.childNodes) walk(c);
      if (row >= 0) {                                       // a row of a table is one line: what stands beside a name belongs to it
        const line = out.slice(row).join('').replace(/\s+/g, ' ');
        if (line.length <= 400) out.splice(row, out.length - row, line);      // (a page laid out as a table stays as it is)
      }
      if (block) add('\n');
    };
    walk(root);
    return out.join('').replace(/[ \t\u00a0]+/g, ' ').replace(/ ?\n ?/g, '\n').replace(/\n{3,}/g, '\n\n').replace(/^(\s*\|\s*)+$/gm, '').trim();
  }
  function text(max) {
    max = Math.min(400000, Math.max(200, Number(max) || 20000));
    let s = document.body ? readable(document.body, max * 3) : '';
    if (s.length > max) {
      // too long: the page's main part, when it has one worth the name
      const m = [...document.querySelectorAll('main,[role=main],article')].map((e) => [e, (e.textContent || '').length]).sort((a, b) => b[1] - a[1])[0];
      const x = m && m[1] > 400 ? readable(m[0], max * 1.2) : '';
      if (x.length > Math.min(600, max / 4)) s = x;
    }
    return { url: location.href, title: document.title, text: s.length > max ? s.slice(0, max - 1) + '…' : s };
  }

  // The option of that name, else the only one that has the words in it (exact: not even that one). When several
  // could be meant, or none, the answer names them.
  function choose(number, want, name, exact) {
    const c = control(number, name), el = c.el;
    if (el && forNobody(el)) return 'nobody can see that';
    if (!el) return c.why;
    if (el.tagName !== 'SELECT') return 'not a dropdown';
    const low = (s) => t(s).toLowerCase();
    want = low(String(want));
    const opts = [...el.options], just = opts.filter((x) => low(x.text) === want);
    const near = want ? opts.filter((x) => low(x.text).includes(want)) : [];
    const o = just[0] || (near.length === 1 && !exact ? near[0] : null);
    if (!o) {
      const list = (near.length ? near : opts).map((x) => t(x.text)).filter(Boolean);
      return `no such option; ${near.length ? 'near it are' : 'there are'}: ` + list.slice(0, 40).join(' | ').slice(0, 600) + (list.length > 40 ? ` … (${list.length} in all)` : '');
    }
    globalThis.brepperRest.begin(el);
    el.focus(); el.value = o.value;
    if (el.selectedOptions[0] !== o) el.selectedIndex = o.index;
    el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true }));
    return 'chose ' + o.text.trim();
  }
  // Whom would what is written here reach? What the page shows of it, for the question before something is sent and
  // for the comparison with the task (pc_receiver.py): the field "To" with the names in it, what the message field is
  // called, the first line over the messages in the same part of the page, and the entry of a list that is marked.
  const TO = /^\W*(?:an|to|empfänger\w*|recipients?|à|para|aan|komu|till?|destinat\w+)\s*(?:[:(*–-].*|(?:recipients?|empfänger|field|feld)\b.*)?$/i;
  const WRITE = 'textarea,[contenteditable=true],[contenteditable=""],[contenteditable=plaintext-only],input[type=text],input:not([type]),[role=textbox]';
  const inSight = (e) => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2 && e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) ? r : null; };
  const called = (e) => t(e.getAttribute('aria-label')) || t(e.getAttribute('placeholder') || e.getAttribute('aria-placeholder') || e.getAttribute('data-placeholder')) || globalThis.brepperTree.words(e);
  function messageField(el) {
    const own = el && editable(el);
    if (own && !TO.test(called(own))) return own;
    for (let a = el || document.activeElement; a; a = up(a)) {
      if (!a.querySelectorAll) continue;
      const all = [...a.querySelectorAll(WRITE)].filter((e) => { const r = inSight(e); return r && r.width > 60 && e.type !== 'search' && !TO.test(called(e)) && !globalThis.brepperTree.secret(e); });
      if (all.length) return all.sort((x, y) => { const p = x.getBoundingClientRect(), q = y.getBoundingClientRect(); return q.width * q.height - p.width * p.height; })[0];
    }
    return null;
  }
  // the names in a "To": its value, and the small boxes beside it
  function addressed(e) {
    const own = heldBy(e).trim();
    let box = e;
    for (let a = up(e), n = 0; a && a.getBoundingClientRect && n < 6; a = up(a), n++) { const r = a.getBoundingClientRect(); if (r.height > 160 || (a.querySelectorAll && a.querySelectorAll('textarea,[contenteditable=true]').length > (e.localName === 'textarea' ? 1 : 0))) break; box = a; }
    const label = called(e);
    const chips = box === e ? '' : t(box.innerText).replace(label, '').replace(/^\W*(?:an|to|empfänger|recipients?|von|from)\b\s*:?/i, '').replace(/\b(?:b?cc)\b/gi, '').trim();
    return t([own, chips].filter(Boolean).join(', '));
  }
  function whom(number) {
    const T = globalThis.brepperTree, el = number ? T.numbers.get(Number(number)) : null;
    const f = messageField(el), out = { to: [], field: '', head: [], rows: [] };
    const from = f || el;
    if (!from) return out;
    // "To": in the form, the dialog or the nearest box around the field that has one
    for (let a = up(from), n = 0; a && n < 25 && !out.to.length; a = up(a), n++) {
      if (a.nodeType !== 1) continue;
      for (const e of a.querySelectorAll('input:not([type=hidden]),textarea,[contenteditable=true],[role=combobox],[role=textbox]')) {
        if (e === f || !TO.test(called(e)) || !inSight(up(e) && up(e).getBoundingClientRect ? up(e) : e)) continue;
        const names = addressed(e);
        if (names) out.to.push(names.slice(0, 300));
      }
      if (a.matches('form,dialog,[role=dialog],main,[role=main]') || a.getBoundingClientRect().width > from.getBoundingClientRect().width * 2.2) {
        if (!out.to.length) { const m = /^\s*(?:an|to|empfänger|recipients?)\s*:\s*(\S.*)$/im.exec((a.innerText || '').slice(0, 1500)); if (m) out.to.push(t(m[1]).slice(0, 300)); }
        break;
      }
    }
    if (f) out.field = called(f).slice(0, 120);
    // the part of the page the field is in: the largest box around it that is not much wider than the field
    const r = from.getBoundingClientRect();
    let part = null;
    for (let a = up(from); a && a !== document.body && a !== document.documentElement; a = up(a)) {
      if (!a.getBoundingClientRect) continue;
      const b = a.getBoundingClientRect();
      if (b.left < r.left - Math.max(140, r.width * 0.3) || b.right > r.right + Math.max(260, r.width * 0.4)) break;
      part = a;
    }
    if (part) {
      const lines = [];
      const w = document.createTreeWalker(part, 4);
      for (let n = w.nextNode(), i = 0; n && i < 4000; n = w.nextNode(), i++) {
        const p = n.parentElement;
        if (!t(n.data) || !p || holds(from, p) || !inSight(p)) continue;
        const range = document.createRange(); range.selectNodeContents(n);
        const b = range.getBoundingClientRect();
        if (b.width < 2 || b.bottom > r.top + 4 || b.bottom < 0) continue;
        const button = p.closest('button,[role=button],[role=tab],[role=menuitem]');
        lines.push({ y: b.top + b.height / 2, h: b.height, x: b.left, s: t(n.data), soft: !!button });
      }
      lines.sort((a, b) => a.y - b.y || a.x - b.x);
      while (lines.length && !out.head.length) {
        const top = lines[0], band = lines.filter((l) => Math.abs(l.y - top.y) <= Math.max(top.h * 0.7, 10));
        const firm = band.filter((l) => !l.soft);
        if (firm.length) out.head.push(firm.sort((a, b) => a.x - b.x).map((l) => l.s).join(' · ').slice(0, 200));
        else if (band.some((l) => l.s.split(' ').length > 1)) out.head.push(band.find((l) => l.s.split(' ').length > 1).s.slice(0, 200));
        lines.splice(0, lines.length, ...lines.filter((l) => !band.includes(l)));
      }
    }
    for (const e of document.querySelectorAll('[aria-selected=true],[aria-current]:not([aria-current=false]),.active,.selected,.current,.is-active,.is-selected')) {
      if (part && holds(part, e) || !inSight(e) || !e.parentElement || e.parentElement.children.length < 2 || e.matches('[role=tab],nav *,button,option')) continue;
      out.rows.push(t(e.innerText).slice(0, 120));
    }
    return out;
  }

  const has = (number) => { const T = globalThis.brepperTree; const el = T && T.numbers.get(Number(number)); return !!el && (el.isConnected || !!T.again(Number(number))); };
  globalThis.brepperOps = { alive, has, click, type, scroll, text, choose, whom, mark, marked, change, holds: heldText, dropAt };
})();
