// Typed text: the memory of what the person typed and the tests that tell a copy of it. Loaded by
// mitlesen.js (every frame, the extension's own world) and by background.js (the memory of the
// tab), so that both judge in the same way.
//
// The memory holds no text: only keys of fixed size (53-bit hashes) of the pieces the tests
// compare, in five sets:
// - runs:   every run of 20 characters of every typed state ("holds a run of 20 typed
//           characters": it counts where it begins at the start of a word of the block)
// - wruns:  those runs that begin at the start of a word of the typed text (they count wherever
//           they stand in the block)
// - pieces: every typed state of 4 to 39 characters ("a typed state makes up at least half of it";
//           "an address part equal to what a field held at some moment")
// - parts:  every run of whole words of a typed line, 3 to 19 characters, and every piece of 3 to
//           19 characters of a typed state that ends where a word of it ends, wherever it begins
//           (inside a word too; the end of the text counts once the typing pauses): "a part of
//           typed text". A piece that ends inside a word is a part only while the person types,
//           and what is drawn then is held and judged when the typing pauses.
// - values: the whole value of a field, every line of it and every item of it (split at commas,
//           semicolons, tabs and line breaks), 4 to 39 characters ("holds a typed value as words
//           of its own"; for blocks only values typed outside search fields)
// All compared without case, white space, punctuation, markup signs, characters without a shape
// (soft hyphen, zero-width space and joiners) and the shape of quotation marks (canonical form
// below). A word is a run of characters the canonical form keeps.
var mitlesenTyped = (() => {
  'use strict';
  const RUN = 20;
  const SHORT = 2 * RUN - 1;          // longest state or value compared as a whole
  const PART = RUN - 1;               // longest block compared as a part of a typed line
  const SEP = /[\s\p{P}\p{S}]+/u;
  const SEP_G = /[\s\p{P}\p{S}]+/gu;
  const FORMAT = /\p{Cf}/gu;
  const prep = (s) => String(s || '').normalize('NFKC').replace(FORMAT, '').toLowerCase();
  const canon = (s) => prep(s).replace(SEP_G, '');
  // the words of a text in canonical form: canon(s) === words(s).join('')
  const words = (s) => prep(s).split(SEP).filter(Boolean);
  // the canonical form of s and where in it a word of s begins (st[i] = 1): a run shared by chance
  // across a word boundary ("the multilingual" in "true multilingual") is no copy, so a run counts
  // only where it begins at the start of a word of the typed text or of the block
  function canonStarts(s) {
    const ws = words(s);
    const c = ws.join('');
    const st = new Uint8Array(c.length);
    let p = 0;
    for (const w of ws) { st[p] = 1; p += w.length; }
    return { c, st, ws };
  }

  // cyrb53 over s[from, to)
  function key(s, from = 0, to = s.length) {
    let h1 = 0xdeadbeef ^ (to - from), h2 = 0x41c6ce57 ^ (to - from);
    for (let i = from; i < to; i++) {
      const ch = s.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return 4294967296 * (2097151 & h2) + (h1 >>> 0);
  }

  const KINDS = ['runs', 'wruns', 'pieces', 'parts', 'values'];
  // max: keys the memory may hold; beyond it the memory is full (and says so), never pushed out
  function memory(max) {
    return { runs: new Set(), wruns: new Set(), pieces: new Set(), parts: new Set(), values: new Set(), size: 0, max, full: false };
  }
  const delta = () => ({ runs: [], wruns: [], pieces: [], parts: [], values: [], n: 0 });
  function put(m, kind, k, out) {
    const S = m[kind];
    if (S.has(k)) return;
    if (m.size >= m.max) { m.full = true; return; }
    S.add(k);
    m.size++;
    if (out) { out[kind].push(k); out.n++; }
  }
  // a state of a typed line, canonical c with its word starts st (see canonStarts); from: where it
  // differs from the state before
  function addState(m, c, st, from, out) {
    if (c.length >= 4 && c.length <= SHORT) put(m, 'pieces', key(c), out);
    for (let i = Math.max(0, from - RUN + 1); i + RUN <= c.length; i++) {
      const k = key(c, i, i + RUN);
      put(m, 'runs', k, out);
      if (st[i]) put(m, 'wruns', k, out);
    }
  }
  // every piece of 3 to PART characters of the canonical state c (st: where its words begin) that
  // ends where a word ends, at an end between a - 1 and b + PART - 1 (around what typing changed);
  // the end of c counts only with atEnd (the typing paused there). Typing at the end of a text
  // adds PART - 2 keys per word.
  function addEnds(m, c, st, a, b, out, atEnd) {
    const last = Math.min(c.length - 1, b + PART - 1);
    for (let e = Math.max(2, a - 1); e <= last; e++) {
      if (e === c.length - 1 ? !atEnd : !st[e + 1]) continue;
      for (let len = 3; len <= PART && e - len + 1 >= 0; len++) put(m, 'parts', key(c, e - len + 1, e + 1), out);
    }
  }
  // every run of whole words of 3 to 19 characters among the words ws
  function addParts(m, ws, out) {
    for (let i = 0; i < ws.length; i++) {
      let s = '';
      for (let j = i; j < ws.length; j++) {
        s += ws[j];
        if (s.length > PART) break;
        if (s.length >= 3) put(m, 'parts', key(s), out);
      }
    }
  }
  function addValue(m, text, out) {
    const c = canon(text);
    if (c.length >= 4 && c.length <= SHORT) put(m, 'values', key(c), out);
  }
  // the items of a typed value (tags, recipients, symptoms typed into one field): values of their own
  const ITEM_SEP = /[,;\t\n\uff0c\uff1b]+/;
  function addItems(m, text, out) {
    const s = String(text || '');
    if (!ITEM_SEP.test(s)) return;
    const items = s.split(ITEM_SEP);
    for (let i = 0; i < items.length && i < 2000; i++) addValue(m, items[i], out);
  }
  // keys sent between the frames and the background (validated by the receiver)
  function merge(m, d) {
    for (const kind of KINDS) {
      const a = d && d[kind];
      if (!Array.isArray(a)) continue;
      for (const k of a) if (Number.isSafeInteger(k) && k >= 0) put(m, kind, k, null);
    }
  }
  const empty = (m) => m.size === 0;

  // Is text (or its canonical form b, words ws) a copy of what memory m holds? useValues: also a
  // text that holds a typed value as words of its own.
  function holdsValue(m, text, ws) {
    const w = ws || words(text);
    for (let i = 0; i < w.length; i++) {
      let s = '';
      for (let j = i; j < w.length; j++) {
        s += w[j];
        if (s.length > SHORT) break;
        if (s.length >= 4 && m.values.has(key(s))) return true;
      }
    }
    return false;
  }
  // a run of RUN typed characters in the canonical block b (bst: where a word of the block begins):
  // one that begins at the start of a word of the typed text, wherever it stands in b, or any run
  // that begins at the start of a word of the block
  function holdsRun(m, b, bst) {
    if (!m.runs.size) return false;
    for (let i = 0; i + RUN <= b.length; i++) {
      const k = key(b, i, i + RUN);
      if (m.wruns.has(k) || (bst[i] && m.runs.has(k))) return true;
    }
    return false;
  }
  const startsOf = (text, b) => { const cs = canonStarts(text); return cs.c === b ? cs.st : canonStarts(b).st; };
  function isCopy(m, text, b = canon(text), ws = null, useValues = true) {
    if (!b || m.size === 0) return false;
    if (b.length >= RUN) {
      if (holdsRun(m, b, startsOf(text, b))) return true;
    } else if (b.length >= 3 && m.parts.size && m.parts.has(key(b))) return true;
    if (b.length <= SHORT && m.pieces.size) {
      const min = Math.max(4, Math.ceil(b.length / 2));
      for (let len = b.length; len >= min; len--) {
        for (let i = 0; i + len <= b.length; i++) if (m.pieces.has(key(b, i, i + len))) return true;
      }
    }
    return useValues && m.values.size > 0 && holdsValue(m, text, ws);
  }
  // The copy test where the part test does not hold (what a field held at the start, the documents
  // that follow the one typed in): a short block (fewer than RUN characters) is a copy only when it
  // is a whole typed value or a whole line of one; a long one as before (a run of RUN typed
  // characters, a typed state that makes up half of it); and, with useValues, a block that holds
  // a typed value as words of its own.
  function isCopyWhole(m, text, b = canon(text), ws = null, useValues = true) {
    if (!b || m.size === 0) return false;
    if (b.length < RUN) {
      if (b.length >= 4 && m.values.size && m.values.has(key(b))) return true;
    } else {
      if (holdsRun(m, b, startsOf(text, b))) return true;
      if (b.length <= SHORT && m.pieces.size) {
        const min = Math.ceil(b.length / 2);
        for (let len = b.length; len >= min; len--) {
          for (let i = 0; i + len <= b.length; i++) if (m.pieces.has(key(b, i, i + len))) return true;
        }
      }
    }
    return useValues && m.values.size > 0 && holdsValue(m, text, ws);
  }
  // Puts every key of memory a into memory m.
  function absorb(m, a) { for (const kind of KINDS) for (const k of a[kind]) put(m, kind, k, null); if (a.full) m.full = true; }
  // A part of an address (decoded) is typed text when it holds a whole typed value (or an item of
  // one) of four or more characters or a run of 20 typed characters, or, with states, when it is
  // what a field held at some moment while the person typed (four or more characters); a part
  // merely contained in something longer the person typed is not.
  function inAddress(m, part, states) {
    if (!part || m.size === 0) return false;
    const b = canon(part);
    if (b.length < 4) return false;
    if (states && b.length <= SHORT && m.pieces.has(key(b))) return true;
    return (b.length >= RUN && holdsRun(m, b, startsOf(part, b))) || (m.values.size > 0 && holdsValue(m, part, null));
  }

  // (Brepper) The trail of a secret field: every state it held on its way, as [time, length, key]. A text shows
  // one when words of its own are it: up to TRAIL_MS after it was typed, one of fewer than four characters (a
  // word like any other) only shortly after.
  const TRAIL_MS = 10000;
  const TRAIL_SHORT_MS = 2500;
  const trailOf = (v, at) => { const c = canon(v); return c && c.length <= 100 ? [[at, c.length, key(c)]] : []; };
  function trailOn(list, more) {
    const ok = (Array.isArray(more) ? more : []).filter((x) => Array.isArray(x) && x.length === 3 && x.every((n) => Number.isSafeInteger(n) && n >= 0));
    return [...list, ...ok.slice(0, 20)].slice(-300);
  }
  function onTrail(list, text, ts) {
    if (!list.length || ts - list[list.length - 1][0] >= TRAIL_MS) return false;
    const near = new Map();
    let longest = 0;
    for (const [at, n, k] of list) if (ts >= at - 50 && ts - at < (n < 4 ? TRAIL_SHORT_MS : TRAIL_MS)) { near.set(n + ' ' + k, true); longest = Math.max(longest, n); }
    const ws = near.size ? words(text) : [];
    for (let i = 0; i < ws.length; i++) {
      let s = '';
      for (let j = i; j < ws.length && (s += ws[j]).length <= longest; j++) if (near.has(s.length + ' ' + key(s))) return true;
    }
    return false;
  }

  // Keys written compactly (for the browser's session memory of the background).
  const pack = (S) => [...S].map((k) => k.toString(36)).join(',');
  const unpack = (s) => (typeof s === 'string' && s ? s.split(',').map((x) => parseInt(x, 36)).filter((k) => Number.isSafeInteger(k) && k >= 0) : []);
  function save(m) { const o = {}; for (const kind of KINDS) o[kind] = pack(m[kind]); o.full = m.full; return o; }
  function load(o, max) {
    const m = memory(max);
    if (!o || typeof o !== 'object') return m;
    for (const kind of KINDS) for (const k of unpack(o[kind])) put(m, kind, k, null);
    if (o.full) m.full = true;
    return m;
  }

  return { RUN, SHORT, PART, KINDS, canon, words, canonStarts, key, memory, delta, addState, addEnds, addParts, addValue, addItems, merge, empty, isCopy, isCopyWhole, absorb, inAddress, trailOf, trailOn, onTrail, save, load };
})();
