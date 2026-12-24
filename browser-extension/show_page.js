// The page's side of "show me the place": finds a passage in this document, brings it into the part of
// the window that can really be seen, marks it, and says honestly what came of it. show.js (the
// background) puts this script into the frames of a tab when Brepper asks, and calls it step by step:
// a page that navigates in between loses nothing but the step.
//
// The page's DOM is not written to: the mark is a CSS highlight (CSS.highlights; its colours come
// from a style sheet the browser adds for the extension), the pulse a web animation. Only what is folded
// away is opened the way a person opens it: a <details>, a "read more".
//
// How a passage is found. Both sides are compared without case, white space, punctuation and signs
// ("canonical", the same form typed.js uses), so that quotes, dashes, line breaks and the elements
// a passage is spread over do not matter. The canonical text of every text node is kept while its text
// stays the same: looking again after a change of the page costs a walk over the nodes and one search in
// one string (a page of 5 MB: well below 100 ms). Three ways, in this order:
//   1. the whole quote, one piece;
//   2. the whole quote with other text nodes in between (hidden words, a nested box);
//   3. the stretch of the page that shares the most words with it, in order ("close").
(() => {
  'use strict';
  const alive = () => { try { return !!chrome.runtime.id; } catch (e) { return false; } };
  const old = globalThis.brepperShow;
  if (old) {
    if (old.alive()) return;
    try { old.clear(); } catch (e) { /* of an extension that is gone */ }
  }

  const STAY_MS = 20000;            // the mark stays this long (counted while the page is in view)
  const WAIT_BLOCKED_MS = 180000;   // behind a dialog: this long the page is watched until the way is free
  const SEEN_SHARE = 0.5;           // of the points looked at on the passage, this many must be in view
  const CLOSE_MIN = 0.6;            // share of the quote's words (weighted) the nearest passage must hold
  const NAME = 'brepper-spot';
  const LEVELS = 5;                 // steps of the pulse and the fading: brepper-spot-0 (full) … -4 (faint)

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  // two frames drawn, or a moment in a tab that draws none
  const drawn = () => Promise.race([new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))), sleep(150)]);

  // ------------------------------------------------------------------ text in canonical form
  const canon = (s) => (/[^\x00-\x7f]/.test(s)
    ? s.normalize('NFKC').toLowerCase().replace(/[\s\p{P}\p{S}\p{C}]+/gu, '')
    : s.toLowerCase().replace(/[^a-z0-9]+/g, ''));
  // words, in the same form (joined they are the canonical text); a script without spaces: its characters
  const WORD = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}]|[^\s\p{P}\p{S}\p{C}\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Thai}]+/gu;
  const wordsOf = (s) => s.normalize('NFKC').toLowerCase().match(WORD) || [];

  const SKIP = new Set(['script', 'style', 'noscript', 'template', 'textarea', 'select', 'datalist', 'title', 'desc',
    'metadata', 'head', 'iframe', 'object', 'audio', 'video', 'canvas']);
  const kept = new WeakMap();       // text node -> [its text, canonical]
  function canonNode(n) {
    const d = n.data;
    const k = kept.get(n);
    if (k && k[0] === d) return k[1];
    const c = canon(d);
    kept.set(n, [d, c]);
    return c;
  }
  const shadowOf = (el, deep) => {
    if (el.shadowRoot) return el.shadowRoot;
    if (!deep && el.localName.indexOf('-') < 0) return null;
    try { return chrome.dom.openOrClosedShadowRoot(el); } catch (e) { return null; }
  };
  let roots = [];                   // the shadow roots of the last walk (watched for changes)

  // Every text node that holds letters or digits, in document order (a shadow root's text before the
  // light text of its host), and all of it as one string.
  function readPage(deep) {
    const nodes = [], starts = [], parts = [];
    let pos = 0;
    roots = [];
    const walk = (root) => {
      const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
      let n = w.nextNode();
      while (n) {
        if (n.nodeType === 3) {
          const c = canonNode(n);
          if (c) { nodes.push(n); starts.push(pos); parts.push(c); pos += c.length; }
          n = w.nextNode();
          continue;
        }
        if (SKIP.has(n.localName)) {
          let m = w.nextSibling();
          while (!m && w.parentNode()) m = w.nextSibling();
          n = m;
          continue;
        }
        const s = shadowOf(n, deep);
        if (s) { roots.push(s); walk(s); }
        n = w.nextNode();
      }
    };
    if (document.documentElement) walk(document.documentElement);
    return { nodes, starts, parts, text: parts.join('') };
  }
  // the index of the node that holds position p of the page's canonical text
  function nodeAt(page, p) {
    let lo = 0, hi = page.starts.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (page.starts[m] <= p) lo = m; else hi = m - 1; }
    return lo;
  }
  // The place in a text node's own text: before its canonical character k (after: behind character k - 1).
  function offsetAt(node, k, after) {
    const d = node.data;
    const want = after ? k : k + 1;
    let lo = 0, hi = d.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (canon(d.slice(0, m)).length >= want) hi = m; else lo = m + 1; }
    return after ? lo : Math.max(0, lo - 1);
  }
  function rangeOf(page, from, to) {          // canonical positions, to exclusive
    const a = nodeAt(page, from), b = nodeAt(page, to - 1);
    const r = document.createRange();
    r.setStart(page.nodes[a], offsetAt(page.nodes[a], from - page.starts[a], false));
    r.setEnd(page.nodes[b], offsetAt(page.nodes[b], to - page.starts[b], true));
    return r;
  }
  function wordEdge(page, p, end) {           // does a word begin (end: end) at canonical position p?
    const i = nodeAt(page, end ? p - 1 : p);
    const n = page.nodes[i], k = p - page.starts[i];
    if (end ? k === page.parts[i].length : k === 0) return true;
    const at = offsetAt(n, k, end);
    return end ? !/[\p{L}\p{N}]/u.test(n.data[at] || ' ') : !/[\p{L}\p{N}]/u.test(n.data[at - 1] || ' ');
  }

  // ------------------------------------------------------------------ the three ways
  function everywhere(text, q, cap) {
    const out = [];
    for (let p = text.indexOf(q); p >= 0 && out.length < cap; p = text.indexOf(q, p + 1)) out.push(p);
    return out;
  }
  // 1. in one piece
  function whole(page, q) {
    let ps = everywhere(page.text, q, 400);
    // a short quote ("Mehr") counts only as words of its own
    if (q.length <= 24) ps = ps.filter((p) => wordEdge(page, p, false) && wordEdge(page, p + q.length, true));
    return ps.map((p) => ({ from: p, to: p + q.length, spans: [[p, p + q.length]] }));
  }
  // 2. with other text nodes in between: from every node the quote can begin in, node by node; one
  //    that does not go on with the quote is passed over
  function pieced(page, q) {
    const out = [];
    const head = q.slice(0, 8);
    const allow = Math.max(400, q.length);
    let tries = 0;
    for (let i = 0; i < page.nodes.length && out.length < 40 && tries < 400; i++) {
      const c = page.parts[i];
      let k = 0;
      if (!(c[0] === q[0] && (q.startsWith(c) || c.startsWith(q)))) {
        k = c.indexOf(head);
        while (k >= 0 && !q.startsWith(c.slice(k))) k = c.indexOf(head, k + 1);
        if (k < 0) continue;
      }
      tries++;
      let j = Math.min(c.length - k, q.length), over = 0, jumps = 0;
      const spans = [[page.starts[i] + k, page.starts[i] + k + j]];
      for (let m = i + 1; j < q.length && m < page.nodes.length && over <= allow && jumps < 80; m++) {
        const d = page.parts[m], s = page.starts[m];
        const fits = q.startsWith(d, j) ? d.length : d.startsWith(q.slice(j)) ? q.length - j : 0;
        if (!fits) { over += d.length; jumps++; continue; }
        const last = spans[spans.length - 1];
        if (last[1] === s) last[1] = s + fits; else spans.push([s, s + fits]);
        j += fits;
      }
      if (j >= q.length) out.push({ from: spans[0][0], to: spans[spans.length - 1][1], spans, over });
    }
    out.sort((a, b) => a.over - b.over);
    return out;
  }
  // 3. the nearest: the window of the page that holds the most of the quote's words, then how much of
  //    the quote stands there in its order
  function nearest(page, quote) {
    const Q = wordsOf(quote).slice(0, 400);
    if (!Q.length) return null;
    const need = new Map();
    for (const w of Q) need.set(w, (need.get(w) || 0) + 1);
    const hits = [];                // [word position on the page, node, canonical offset in it, word]
    const often = new Map();
    let at = 0;
    for (let i = 0; i < page.nodes.length; i++) {
      let k = 0;
      for (const w of wordsOf(page.nodes[i].data)) {
        if (need.has(w)) { hits.push([at, i, k, w]); often.set(w, (often.get(w) || 0) + 1); }
        k += w.length; at++;
      }
    }
    if (!hits.length) return null;
    const weight = new Map();
    let total = 0;
    for (const [w, n] of need) {
      const v = (/^\d+$/.test(w) ? 0.4 : w.length <= 2 ? 0.3 : w.length <= 3 ? 0.5 : 1) / (1 + 0.3 * Math.log(1 + (often.get(w) || 0)));
      weight.set(w, v);
      total += v * n;
    }
    const wide = Math.ceil(Q.length * 1.6) + 6;
    const have = new Map();
    let sum = 0, best = null;
    for (let r = 0, l = 0; r < hits.length; r++) {
      const w = hits[r][3], n = (have.get(w) || 0) + 1;
      have.set(w, n);
      if (n <= need.get(w)) sum += weight.get(w);
      const drop = () => {
        const x = hits[l++][3], m = have.get(x) - 1;
        have.set(x, m);
        if (m < need.get(x)) sum -= weight.get(x);
      };
      while (hits[r][0] - hits[l][0] > wide) drop();
      while (l < r && have.get(hits[l][3]) > need.get(hits[l][3])) drop();     // the tightest window
      const span = hits[r][0] - hits[l][0];
      if (!best || sum > best.sum + 1e-9 || (sum > best.sum - 1e-9 && span < best.span)) best = { sum, span, l, r };
    }
    const W = hits.slice(best.l, best.r + 1);
    // the longest common sequence of words, by weight
    const row = new Float64Array(W.length + 1), took = [];
    for (let i = 0; i < Q.length; i++) {
      let diag = 0;
      const t = new Uint8Array(W.length + 1);
      for (let j = 1; j <= W.length; j++) {
        const up = row[j];
        if (W[j - 1][3] === Q[i] && diag + weight.get(Q[i]) >= up && diag + weight.get(Q[i]) >= row[j - 1]) { row[j] = diag + weight.get(Q[i]); t[j] = 1; }
        else if (row[j - 1] > up) { row[j] = row[j - 1]; t[j] = 2; }
        diag = up;
      }
      took.push(t);
    }
    const share = total ? row[W.length] / total : 0;
    const used = [];
    for (let i = Q.length - 1, j = W.length; i >= 0 && j > 0;) {
      const t = took[i][j];
      if (t === 1) { used.push(W[j - 1]); i--; j--; } else if (t === 2) j--; else i--;
    }
    used.reverse();
    if (!used.length) return null;
    const long = used.filter((h) => h[3].length >= 4).length;
    const letters = used.reduce((n, h) => n + h[3].length, 0);
    // few words prove little: a short quote needs nearly all of them
    const min = Q.length >= 8 ? CLOSE_MIN : 0.8;
    if (share < min || long < 2 || letters < 10) return { share, no: true };
    const a = used[0], b = used[used.length - 1];
    const from = page.starts[a[1]] + a[2], to = page.starts[b[1]] + b[2] + b[3].length;
    return { from, to, spans: [[from, to]], share };
  }

  // ------------------------------------------------------------------ which of several places
  const parentOf = (n) => n.assignedSlot || n.parentNode || n.host || null;     // up the tree as it is drawn
  const elementOf = (n) => (n.nodeType === 1 ? n : n.parentElement || (n.parentNode && n.parentNode.host) || null);
  function holds(a, b) { for (let n = b; n; n = parentOf(n)) if (n === a) return true; return false; }
  const laidOut = (node) => {
    const el = elementOf(node);
    return !!el && el.isConnected && el.checkVisibility({ visibilityProperty: true });
  };
  const SIDE = 'nav,header,footer,aside,[role=navigation],[role=banner],[role=contentinfo],[role=complementary]';
  function choose(page, found, req) {
    if (!found.length) return null;
    const near = [];
    for (const l of (req.lines || []).slice(0, 24)) {
      const c = canon(String(l));
      if (c.length >= 8 && !req.q.includes(c)) near.push(...everywhere(page.text, c.slice(0, 200), 60).map((p) => [p, c]));
    }
    let target = null;
    const id = decodeURIComponentSafe(location.hash.slice(1));
    if (id) target = document.getElementById(id);
    let best = null, shown = 0;
    for (const f of found) {
      const node = page.nodes[nodeAt(page, f.from)];
      const el = elementOf(node);
      f.laid = laidOut(node);
      if (f.laid) shown++;
      const lines = new Map();
      for (const [p, c] of near) { const d = Math.abs(p - f.from); if (d < 6000 && !(lines.get(c) <= d)) lines.set(c, d); }
      f.lines = lines.size;
      let s = f.laid ? 100 : 0;
      for (const d of lines.values()) s += 6 + 6 * (1 - d / 6000);
      if (el && el.closest(SIDE)) s -= 12;
      if (el && el.closest('main,article,[role=main],[role=article]')) s += 6;
      if (target && target.contains(node)) s += 30;
      // the quote is a whole line of the page, not a part of a longer one
      if (f.from === page.starts[nodeAt(page, f.from)] && f.to === page.starts[nodeAt(page, f.to - 1)] + page.parts[nodeAt(page, f.to - 1)].length) s += 8;
      f.score = s;
      if (!best || s > best.score) best = f;
    }
    best.of = shown || found.length;
    return best;
  }
  function decodeURIComponentSafe(s) { try { return decodeURIComponent(s); } catch (e) { return s; } }

  // ------------------------------------------------------------------ looking
  let changedAt = performance.now();
  let watcher = null;
  const watched = new WeakSet();
  function watch() {
    if (!watcher) watcher = new MutationObserver(() => { changedAt = performance.now(); });
    for (const r of [document, ...roots]) {
      if (watched.has(r)) continue;
      watched.add(r);
      watcher.observe(r, { childList: true, characterData: true, subtree: true });
    }
  }
  let spot = null;                  // { ranges, how, share, text }: what the last look found

  // The pieces of a quote cut with "…" (a snippet), each of them searched on its own.
  const piecesOf = (quote) => quote.split(/\s*(?:\u2026|\.\.\.)\s*/).map((x) => x.trim()).filter((x) => canon(x).length >= 8);

  // The canonical text knows no signs: "12,50" and "1.250" are the same in it, and so are 300 and -300. What
  // stands before each digit: j (a digit), a point or a comma between two, a minus, or something else.
  function digits(s) {
    const out = [];
    let had = -1;
    s = s.normalize('NFKC');
    for (const { index: i } of s.matchAll(/\d/g)) {
      const gap = had < 0 ? ' ' : s.slice(had + 1, i);
      out.push(!gap ? 'j' : /^[.,]$/.test(gap) ? gap : !/[-\u2212\u2013]/.test(s[i - 1] || '') ? '+' : /^$|[\s(]/.test(s[i - 2] || '') ? '-' : '?');
      had = i;
    }
    return out;
  }
  // false: a number of the quote is another one here. (Where only the spaces differ, or one side has a gap
  // between two digits, nothing is said: the page's text and the quote are not cut alike.)
  function sameNumbers(quote, text) {
    const a = digits(quote), b = digits(text), tells = (x, y) => /[j.,]/.test(x) === /[j.,]/.test(y) && x !== '?' && y !== '?';
    return a.length !== b.length || a.every((x, i) => x === b[i] || !tells(x, b[i]));
  }
  const inPlace = (page, f) => f.spans.map(([a, b]) => rangeOf(page, a, b).toString()).join(' ');

  // req: { quote, lines, close (also look for the nearest passage), deep (closed shadow roots anywhere) }
  function look(req) {
    const t0 = performance.now();
    const page = readPage(!!req.deep);
    watch();
    const q = canon(req.quote);
    const r = { ...req, q };
    let how = null, f = null, share = 1;
    if (q) {
      const right = (fs) => { const own = /\d/.test(q) ? fs.slice(0, 60).filter((x) => sameNumbers(req.quote, inPlace(page, x))) : fs; return own.length ? own : fs; };
      f = choose(page, right(whole(page, q)), r);
      if ((!f || !f.laid) && q.length >= 6) {
        const g = choose(page, right(pieced(page, q)), r);
        if (g && (!f || g.laid)) f = g;
      }
      if (f) how = 'exact';
      const ps = piecesOf(req.quote);
      if (!f && ps.length > 1) {
        // a snippet with "…": its pieces, one after the other and not far apart
        const spans = [];
        let from = -1;
        for (const p of ps) {
          const c = canon(p);
          const x = page.text.indexOf(c, from < 0 ? 0 : from);
          if (x < 0 || (from >= 0 && x - from > 20000)) { spans.length = 0; break; }
          spans.push([x, x + c.length]);
          from = x + c.length;
        }
        if (spans.length) { f = choose(page, [{ from: spans[0][0], to: from, spans }], r); how = 'exact'; }
      }
      if (f && !sameNumbers(req.quote, inPlace(page, f))) how = 'close';
      // several places hold a few common words, and nothing tells which one was meant
      if (f && how === 'exact' && q.length < 12 && f.of > 1 && !f.lines) how = 'close';
    } else {
      // no letter, no digit (a sign, an emoji): compared as it is written
      const want = req.quote.trim();
      const n = want && [...document.querySelectorAll('body *')].flatMap((e) => [...e.childNodes]).find((x) => x.nodeType === 3 && x.data.includes(want) && laidOut(x));
      if (n) {
        const rg = document.createRange();
        rg.setStart(n, n.data.indexOf(want)); rg.setEnd(n, n.data.indexOf(want) + want.length);
        spot = { ranges: [rg], how: 'exact', share: 1, laid: true };
        return answer(req, page, t0);
      }
    }
    if (!f && req.close) {
      const c = nearest(page, req.quote);
      if (c && !c.no) { f = choose(page, [c], r); how = 'close'; share = c.share; }
      else {
        // the passage is gone, but the other lines of its item stand there: that is where it stood
        const at = [];
        for (const l of (req.lines || []).slice(0, 24)) {
          const x = canon(String(l));
          if (x.length >= 24) { const p = page.text.indexOf(x); if (p >= 0) at.push({ from: p, to: p + x.length, spans: [[p, p + x.length]] }); }
        }
        const g = choose(page, at, r);
        if (g) { f = g; how = 'close'; share = 0; }
        else share = c ? c.share : 0;
      }
    }
    if (!f) { spot = null; return answer(req, page, t0, share); }
    // a last word cut in half by "close" or by a snippet: whole words are marked
    spot = { ranges: f.spans.map(([a, b]) => rangeOf(page, a, b)), how, share, laid: f.laid, of: f.of, lines: f.lines };
    return answer(req, page, t0);
  }
  function answer(req, page, t0, share) {
    return {
      how: spot ? spot.how : null, share: spot ? spot.share : share === undefined ? 0 : share, laid: !!spot && spot.laid,
      of: spot ? spot.of : 0, lines: spot ? spot.lines || 0 : 0,
      ready: document.readyState, quiet: Math.round(performance.now() - changedAt), chars: page.text.length,
      more: !!(req.close && mainBox()), url: location.href,
      ms: Math.round(performance.now() - t0),
    };
  }

  // ------------------------------------------------------------------ what lies over it
  const rgba = (c) => { const m = /rgba?\(([^)]+)\)/.exec(c); if (!m) return c && c !== 'transparent' && c !== 'none' ? 1 : 0; const p = m[1].split(/[\s,/]+/).filter(Boolean); return p.length > 3 ? (p[3].endsWith('%') ? parseFloat(p[3]) / 100 : parseFloat(p[3])) : 1; };
  const PICTURE = new Set(['img', 'video', 'canvas', 'iframe', 'embed', 'object', 'picture']);
  const modal = (e) => { try { return e.matches(':modal'); } catch (x) { return false; } };
  const onTop = (e) => { try { return e.matches(':modal,:popover-open'); } catch (x) { return modal(e); } };
  // how much of what lies below element e hides at (x, y): 0 nothing … 1 all
  function hides(e, x, y) {
    let s;
    if (modal(e)) {
      const b = e.getBoundingClientRect();
      if (x < b.left || x > b.right || y < b.top || y > b.bottom) {          // its backdrop
        s = getComputedStyle(e, '::backdrop');
        return /blur/.test(s.backdropFilter || '') ? 1 : rgba(s.backgroundColor);
      }
    }
    s = getComputedStyle(e);
    let v = PICTURE.has(e.localName) ? 1 : rgba(s.backgroundColor);
    if (s.backgroundImage !== 'none') v = Math.max(v, /url\(/.test(s.backgroundImage) ? 1 : 0.6);
    if (/blur/.test(s.backdropFilter || '')) v = Math.max(v, 0.8);
    for (let a = e, n = 0; a && n < 12 && v; a = parentOf(a), n++) if (a.nodeType === 1) v *= Number(a === e ? s.opacity : getComputedStyle(a).opacity);
    return v;
  }
  // The elements at a point, the topmost first, through shadow roots.
  function stackAt(x, y, root = document, depth = 0) {
    const out = [];
    for (const e of root.elementsFromPoint(x, y)) {
      const s = depth < 8 ? shadowOf(e, false) : null;
      if (s && s !== root && s.elementsFromPoint) for (const i of stackAt(x, y, s, depth + 1)) if (i !== e && holds(e, i) && !out.includes(i)) out.push(i);
      if (!out.includes(e)) out.push(e);
    }
    return out;
  }
  // The box around element e that stays where it is while the page scrolls (a head line, a banner, a
  // dialog) and does not hold the passage; null: e belongs to what scrolls.
  function floating(e, node) {
    for (let a = e; a && a !== document.body && a !== document.documentElement; a = parentOf(a)) {
      if (a.nodeType !== 1) continue;
      if (node && holds(a, node)) return null;
      if (onTop(a)) return a;
      const p = getComputedStyle(a).position;
      if (p === 'fixed') return a;
      if (p === 'sticky') {
        const s = getComputedStyle(a), b = a.getBoundingClientRect();
        if ((s.top !== 'auto' && b.top <= parseFloat(s.top) + 1) || (s.bottom !== 'auto' && b.bottom >= innerHeight - parseFloat(s.bottom) - 1)) return a;
      }
    }
    return null;
  }
  // What covers the point: { el, over: it floats } or null. free: only what floats counts (the point is
  // not the passage's own: what scrolls there now scrolls away).
  function coverAt(x, y, node, free) {
    let through = 1;
    for (const e of stackAt(x, y)) {
      if (node && (holds(e, node) || holds(elementOf(node), e))) return null;
      const f = floating(e, node);
      if (!f && free) return null;
      if (!f && e.localName === 'html') return null;
      through *= 1 - Math.min(1, hides(e, x, y));
      if (through < 0.35) return { el: f || e, over: !!f };
    }
    return null;
  }

  // ------------------------------------------------------------------ into view
  // The lines of the passage as they stand now (the first ones: enough to judge by).
  function linesOf(ranges, max = 12) {
    const out = [];
    for (const r of ranges) {
      for (const b of r.getClientRects()) {
        if (b.width < 2 || b.height < 2) continue;
        out.push(b);
        if (out.length >= 200) break;
      }
      if (out.length >= 200) break;
    }
    // rects of whole boxes a range holds come beside those of its lines: the lines are the small ones
    const h = out.map((b) => b.height).sort((a, b) => a - b)[Math.floor(out.length / 4)] || 0;
    return out.filter((b) => b.height <= h * 2.5 + 4).sort((a, b) => a.top - b.top || a.left - b.left).slice(0, max);
  }
  const union = (rs) => rs.reduce((a, b) => ({ left: Math.min(a.left, b.left), top: Math.min(a.top, b.top), right: Math.max(a.right, b.right), bottom: Math.max(a.bottom, b.bottom) }),
    { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity });
  const scrolls = (s) => /(auto|scroll|hidden|overlay)/.test(s.overflowY);
  // the boxes around the passage that scroll or cut (not the page itself), the innermost first
  function boxesAround(node) {
    const out = [];
    for (let a = elementOf(node); a; a = parentOf(a)) {
      if (a.nodeType !== 1 || a === document.documentElement || a === document.scrollingElement) continue;
      const s = getComputedStyle(a);
      if (s.overflowY === 'visible' && s.overflowX === 'visible') { if (s.position === 'fixed') break; continue; }
      if (a === document.body && getComputedStyle(document.documentElement).overflowY === 'visible') continue;   // the window scrolls for it
      if (s.display === 'inline' || s.display === 'contents') continue;
      out.push({ el: a, moves: scrolls(s) && a.scrollHeight > a.clientHeight + 1, cuts: true, fixed: s.overflowY === 'hidden' || s.overflowY === 'clip' });
      if (s.position === 'fixed') break;
    }
    return out;
  }
  // the part of the window in which the passage can be seen at all
  function portOf(node) {
    const p = { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
    for (const { el } of boxesAround(node)) {
      const b = el.getBoundingClientRect(), s = getComputedStyle(el);
      if (s.overflowX !== 'visible') { p.left = Math.max(p.left, b.left); p.right = Math.min(p.right, b.right); }
      if (s.overflowY !== 'visible') { p.top = Math.max(p.top, b.top); p.bottom = Math.min(p.bottom, b.bottom); }
    }
    return p;
  }
  // The highest stretch of the port, at the passage's columns, over which nothing floats.
  function freeStretch(node, port, left, right) {
    const w = Math.max(2, right - left);
    const xs = [0.15, 0.5, 0.85].map((f) => Math.min(Math.max(left + w * f, port.left + 1), port.right - 1, innerWidth - 1));
    const step = Math.max(6, (port.bottom - port.top) / 70);
    let best = null, run = null;
    for (let y = port.top + 1; y < port.bottom; y += step) {
      const free = !xs.some((x) => coverAt(x, y, node, true));
      if (free) { if (!run) run = { top: y, bottom: y }; run.bottom = Math.min(y + step, port.bottom); if (!best || run.bottom - run.top > best.bottom - best.top) best = run; }
      else run = null;
    }
    return best;
  }
  const jump = (el, dy) => {
    const had = el.scrollTop;
    el.scrollTo({ top: had + dy, left: el.scrollLeft, behavior: 'instant' });
    return el.scrollTop - had;
  };
  function moveBy(node, dy) {             // the passage moves up by dy: inner boxes first, then the page
    let rest = dy;
    for (const b of boxesAround(node)) if (b.moves && Math.abs(rest) > 1) rest -= jump(b.el, rest);
    if (Math.abs(rest) > 1 && document.scrollingElement) rest -= jump(document.scrollingElement, rest);
    return dy - rest;
  }
  const startNode = (s) => s.ranges[0].startContainer;
  // The page took the text out or drew it again: a Range then shrinks to the point where its text was.
  const lost = (s) => !startNode(s).isConnected || s.ranges.every((r) => r.collapsed);
  // Scrolls the passage to the middle of what can be seen of its box; stretch: of the part nothing floats
  // over (that costs a few hundred looks at what lies where: only when the plain middle did not do).
  function center(s, first, stretch) {
    const node = startNode(s), el = elementOf(node);
    if (!el) return null;
    if (first) {
      // brings it near, sideways too, and makes the browser lay out what it had put off
      let b = linesOf(s.ranges, 3);
      if (!b.length || b[0].top < 0 || b[0].bottom > innerHeight || b[0].right < 0 || b[0].left > innerWidth || boxesAround(node).length) el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' });
    }
    let band = null;
    for (let i = 0; i < 3; i++) {
      const ls = linesOf(s.ranges, 40);
      if (!ls.length) return null;
      const u = union(ls);
      const port = portOf(node);
      if (port.bottom - port.top < 8) return null;
      band = (stretch && freeStretch(node, port, u.left, u.right)) || port;
      const room = band.bottom - band.top, high = u.bottom - u.top;
      // the middle of the free stretch; a passage higher than that begins at its upper edge
      const want = high < room * 0.85 ? band.top + (room - high) / 2 : band.top + Math.min(24, room * 0.08);
      if (Math.abs(u.top - want) < 4 || Math.abs(moveBy(node, u.top - want)) < 2) break;
    }
    return band;
  }
  // How much of the passage's first lines can really be seen: { share, cover }
  function seen(s) {
    const node = startNode(s), el = elementOf(node);
    if (!el || lost(s)) return { share: 0, gone: true };
    const ls = linesOf(s.ranges, 6);
    if (!ls.length || !el.checkVisibility({ visibilityProperty: true })) return { share: 0, hidden: true };
    let faint = 1, blurred = false;
    for (let a = el; a; a = parentOf(a)) if (a.nodeType === 1) { const c = getComputedStyle(a); faint *= Number(c.opacity); if (/blur\((?!0)/.test(c.filter)) blurred = true; }
    const port = portOf(node);
    let ok = 0, all = 0, cover = null, out = 0;
    for (const b of ls) {
      for (const f of [0.1, 0.5, 0.9]) {
        const x = b.left + b.width * f, y = b.top + b.height / 2;
        all++;
        if (x < port.left || x > port.right || y < port.top || y > port.bottom || x >= innerWidth || y >= innerHeight) { out++; continue; }
        const c = coverAt(x, y, node, false);
        if (c) cover = !cover || c.over ? c : cover; else ok++;
      }
    }
    return { share: faint < 0.3 || blurred ? 0 : ok / all, faint: faint < 0.3, blurred, cover, out: out / all };
  }

  // What lets the mouse through, or is cut out by its shape, is not found at a point. Looked at once, before the
  // last word is said, on the passage's first text: { cover } a plain area over it, { hidden } nothing is there.
  function behind(s) {
    const node = startNode(s), el = elementOf(node), r = document.createRange();
    r.selectNodeContents(node);
    r.setStart(node, s.ranges[0].startOffset);
    if (s.ranges[0].endContainer === node) r.setEnd(node, s.ranges[0].endOffset);
    let shape = null, good = 0, all = 0, cover = null;
    for (let a = el; a && !shape; a = parentOf(a)) if (a.nodeType === 1) { const c = getComputedStyle(a); if (c.clipPath !== 'none' || c.clip !== 'auto') shape = a; }
    const sheet = new CSSStyleSheet(), port = portOf(node);
    sheet.replaceSync('*{pointer-events:auto !important}');
    document.adoptedStyleSheets.push(sheet);
    try {
      for (const b of linesOf([r], 3)) for (const f of [0.1, 0.5, 0.9]) {
        const x = b.left + b.width * f, y = b.top + b.height / 2;
        if (x < port.left || x > port.right || y < port.top || y > port.bottom || x >= innerWidth || y >= innerHeight) continue;
        all++;
        const at = stackAt(x, y);
        if (shape && !at.some((e) => holds(shape, e))) continue;
        let through = 1, top = null;
        for (const e of at) {
          if (holds(e, node) || holds(el, e)) break;
          let v = PICTURE.has(e.localName) ? 0 : rgba(getComputedStyle(e).backgroundColor);        // (a drawing over the page may be empty)
          for (let a = e; a && v; a = parentOf(a)) if (a.nodeType === 1) v *= Number(getComputedStyle(a).opacity);
          through *= 1 - v;
          if (through < 0.35) { top = e; break; }
        }
        if (top) cover = top; else good++;
      }
    } finally { const i = document.adoptedStyleSheets.indexOf(sheet); if (i >= 0) document.adoptedStyleSheets.splice(i, 1); }
    return !all || good / all >= SEEN_SHARE ? null : cover ? { cover } : { hidden: true };
  }

  // ------------------------------------------------------------------ what is folded away
  const MORE = /^\W*(?:(?:show|read|see|view|load|display|continue)\s+(?:more|full|all|the rest|reading)|more|expand|(?:mehr|alles|ganzen?|vollst\S*)(?:\s+\S+){0,2}|weiter\s*lesen|weiterlesen|ausklappen|aufklappen|\S*\s*(?:mehr|alles|vollst\S*)\s+(?:an|ein)?(?:zeigen|lesen|sehen|blenden)|einblenden|lire la suite|voir plus|afficher plus|leer m\S+|ver m\S+|mostrar m\S+|leggi tutto|mostra altro|lees (?:meer|verder))\W*$/i;
  const NOT = /kauf|bestell|bezahl|abonn|abmeld|anmeld|registr|lösch|entfern|send|absend|teilen|buy|order|pay|subscribe|sign|log|delete|remove|send|share|post|submit|accept|akzept|zustimm/i;
  const labelOf = (e) => (e.getAttribute('aria-label') || e.innerText || e.value || '').replace(/\s+/g, ' ').trim();
  // Something that only unfolds: a button or a link that stays on the page, no form, no risky word
  function harmless(e) {
    if (!e || !e.isConnected || NOT.test(labelOf(e))) return false;
    const a = e.closest('a[href]');
    if (a) { const h = a.getAttribute('href') || ''; if (!(h === '' || h.startsWith('#') || /^javascript:/i.test(h))) return false; }
    if ((e.localName === 'button' || e.localName === 'input') && e.form && e.type === 'submit') return false;
    return !e.disabled;
  }
  const scopeOf = (el) => { const r = el.getRootNode(); return r.querySelectorAll ? r : document; };
  function openersOf(box) {
    const out = [];
    const scope = scopeOf(box);
    if (box.id) {
      const id = CSS.escape(box.id);
      out.push(...scope.querySelectorAll(`[aria-controls~="${id}"],[href="#${id}"],[data-target="#${id}"],[data-bs-target="#${id}"]`));
      for (const l of scope.querySelectorAll(`label[for]`)) { const c = scope.getElementById ? scope.getElementById(l.htmlFor) : null; if (c && !c.checked && /^(checkbox|radio)$/.test(c.type) && c.nextElementSibling && holds(c.parentNode, box) && c.compareDocumentPosition(box) & 4) out.push(l); }
    }
    const by = box.getAttribute('aria-labelledby');
    if (by) for (const id of by.split(/\s+/)) { const l = scope.getElementById ? scope.getElementById(id) : null; if (l) out.push(l.closest('button,[role=tab],[role=button]') || l); }
    for (let p = box.previousElementSibling, n = 0; p && n < 2; p = p.previousElementSibling, n++) {
      const b = p.matches('button,[role=button],[aria-expanded=false],label') ? p : p.querySelector('[aria-expanded=false],button,[role=button],label');
      if (b) out.push(b);
    }
    return out;
  }
  async function press(e) {
    e.click();
    for (let i = 0; i < 8; i++) { await sleep(60); if (spot && laidOut(startNode(spot)) && linesOf(spot.ranges, 1).length) break; }
  }
  // Opens what the passage is folded into, as a person would. True when it is laid out then.
  async function unfold(s) {
    const node = startNode(s);
    const ready = () => laidOut(node) && linesOf(s.ranges, 1).length > 0;
    for (let a = elementOf(node); a; a = parentOf(a)) {
      if (a.nodeType !== 1) continue;
      if (a.localName === 'details' && !a.open) a.open = true;
      if (a.getAttribute('hidden') === 'until-found') {       // what the browser's own search does
        a.dispatchEvent(new Event('beforematch', { bubbles: true }));
        a.removeAttribute('hidden');
      }
    }
    await drawn();
    let clicks = 0;
    for (let a = elementOf(node); a && !ready() && clicks < 4; a = parentOf(a)) {
      if (a.nodeType !== 1 || a === document.body) continue;
      // (a box that is open itself: what is folded away lies further in, and has been tried)
      if (a.checkVisibility({ visibilityProperty: true }) && a.getBoundingClientRect().height > 40) break;
      const p = parentOf(a);
      if (p && p.nodeType === 1 && !p.checkVisibility({ visibilityProperty: true })) continue;     // the outermost hidden box counts
      for (const o of openersOf(a)) {
        if (!harmless(o) || !o.checkVisibility()) continue;
        clicks++;
        await press(o);
        if (ready() || clicks >= 4) break;
      }
    }
    return ready();
  }
  // The passage is laid out, but cut off by a box that is too low ("read more"): opened if there is
  // a button for it near.
  async function uncut(s) {
    const node = startNode(s);
    for (let i = 0; i < 2; i++) {
      const ls = linesOf(s.ranges, 3);
      if (!ls.length) return;
      const box = boxesAround(node).find((b) => b.fixed && b.el.scrollHeight > b.el.clientHeight + 4
        && (() => { const r = b.el.getBoundingClientRect(); return ls[0].bottom > r.bottom + 2 || ls[0].top < r.top - 2; })());
      if (!box) return;
      let done = false;
      for (let up = box.el, n = 0; up && n < 4 && !done; up = parentOf(up), n++) {
        if (up.nodeType !== 1 || up === document.body) break;
        for (const b of [...up.querySelectorAll('button,[role=button],a,summary,label,[aria-expanded=false],span,div')].slice(0, 400)) {
          const t = labelOf(b);
          if (!t || t.length > 40 || !(MORE.test(t) || (b.getAttribute('aria-expanded') === 'false' && holds(up, b) && n < 2))) continue;
          if (!harmless(b) || !b.checkVisibility()) continue;
          if (/^(span|div)$/.test(b.localName) && getComputedStyle(b).cursor !== 'pointer') continue;
          b.click();
          await sleep(350);
          done = true;
          break;
        }
      }
      if (!done) return;                  // scrolled inside the box then (center)
    }
  }

  // ------------------------------------------------------------------ the mark
  let mark = null;                  // { ranges, level, timer, … }
  const marks = [];
  const level = (h, n) => {
    for (let i = 0; i < LEVELS; i++) if (i !== n) CSS.highlights.delete(NAME + '-' + i);
    if (h && n >= 0) CSS.highlights.set(NAME + '-' + n, h);
  };
  const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  async function pulse(m) {
    // the box of the passage gets an outline that comes in from outside, the mark itself beats
    const el = blockOf(startNode(m));
    if (el && !calm()) {
      const u = union(linesOf(m.ranges, 40)), b = el.getBoundingClientRect();
      if (b.height < innerHeight * 0.9 && b.height < (u.bottom - u.top) * 3 + 60) {
        try {
          m.beat = el.animate([
            { outline: '3px solid rgba(255,170,0,0)', outlineOffset: '26px' },
            { outline: '3px solid rgba(255,170,0,.95)', outlineOffset: '6px', offset: 0.45 },
            { outline: '3px solid rgba(255,170,0,0)', outlineOffset: '3px' }], { duration: 850, iterations: 3, easing: 'ease-out' });
        } catch (e) { /* the mark alone */ }
      }
    }
    if (!calm()) for (const n of [3, 2, 1, 0, 1, 2, 3, 2, 1, 0, 1, 2, 3, 2, 1, 0]) { if (mark !== m || m.fading) return; level(m.h, n); await sleep(n === 0 || n === 3 ? 180 : 60); }
    if (mark === m && !m.fading) level(m.h, 0);
  }
  function blockOf(node) {
    for (let a = elementOf(node); a; a = parentOf(a)) if (a.nodeType === 1 && !/^(inline|contents)/.test(getComputedStyle(a).display)) return a;
    return null;
  }
  // Text painted by a background clipped to it shows no mark: the background is taken off meanwhile
  // (by an animation without movement, so the page's own styles stay as they are).
  function plainText(m) {
    for (let a = elementOf(startNode(m)), n = 0; a && n < 4; a = parentOf(a), n++) {
      if (a.nodeType !== 1 || !/text/.test(getComputedStyle(a).webkitBackgroundClip || '')) continue;
      const k = { backgroundImage: 'none', backgroundColor: 'transparent', webkitBackgroundClip: 'border-box', backgroundClip: 'border-box', webkitTextFillColor: 'currentcolor' };
      try { m.off.push(a.animate([k, k], { duration: 1, fill: 'both' })); } catch (e) { /* the outline alone */ }
    }
  }
  function setMark(s) {
    clear();
    const h = new Highlight(...s.ranges);
    h.priority = 1000000;
    mark = { ranges: s.ranges, h, how: s.how, left: STAY_MS, moved: false, req: s.req, until: Date.now() + WAIT_BLOCKED_MS, off: [], placed: performance.now() };
    plainText(mark);
    level(h, 0);
    for (const [t, f] of [['wheel', onMove], ['touchmove', onMove], ['keydown', onKey], ['pointerdown', onPress]]) {
      addEventListener(t, f, { capture: true, passive: true });
      marks.push([t, f]);
    }
    return mark;
  }
  function clear() {
    if (mark) { clearInterval(mark.timer); for (const a of [mark.beat, ...mark.off]) if (a) try { a.cancel(); } catch (e) { /* over */ } }
    mark = null;
    try { level(null, -1); } catch (e) { /* no highlights here */ }
    for (const [t, f] of marks.splice(0)) removeEventListener(t, f, { capture: true });
  }
  const onMove = (e) => { if (e.isTrusted && mark) mark.moved = mark.wheel = true; };
  const onKey = (e) => { if (!e.isTrusted || !mark) return; if (e.key === 'Escape') fade(); else mark.moved = mark.wheel = true; };
  // a click anywhere takes the mark away, but one on what lies over the page (a cookie notice) or on
  // the passage itself does not
  function onPress(e) {
    if (!e.isTrusted || !mark) return;
    const t = e.composedPath()[0];
    const at = linesOf(mark.ranges, 200).some((b) => e.clientX >= b.left - 4 && e.clientX <= b.right + 4 && e.clientY >= b.top - 4 && e.clientY <= b.bottom + 4);
    mark.moved = true;
    if (mark.waiting || at || (t && t.nodeType === 1 && floating(t, startNode(mark)))) return;
    fade();
  }
  async function fade() {
    const m = mark;
    if (!m || m.fading) return;
    m.fading = true;
    for (let n = 1; n < LEVELS; n++) { if (mark !== m) return; level(m.h, n); await sleep(130); }
    if (mark === m) clear();
  }
  // While the mark is there: pages that put pictures in above it, draw their list again or show a banner
  // late must not lose it. Until the person moves the page themselves, it is brought back into view.
  function refind(m) {
    const had = spot;
    look({ ...m.req, close: m.how === 'close' });
    if (!spot) { spot = had; return false; }
    m.ranges = spot.ranges;
    m.h.clear();
    for (const r of spot.ranges) m.h.add(r);
    if (!m.moved) center(spot, true, true);
    return true;
  }
  // The mark can be seen, but the page is young: cookie notices come a second or two after the text, apps draw
  // a second time. What is told in the end is looked at once more when the page has come to rest (the person
  // sees the mark all the while). null: nothing to add.
  async function hold(ms) {
    const m = mark, t0 = performance.now();
    if (!m || m.waiting) return {};
    const last = () => {
      const b = m.moved || lost(m) ? null : behind(m);
      if (!b) return {};
      m.waiting = true;
      return b.cover ? { how: 'blocked', why: 'dialog', over: say(b.cover) } : { how: 'close', why: 'hidden' };
    };
    if (m.placed > 6000) return last();
    let v = null, tried = -1000;
    for (;;) {
      if (mark !== m) return {};                          // the person clicked it away
      if (document.hidden) return {};
      const now = performance.now(), end = now - t0 > ms;
      if (lost(m)) {
        v = { share: 0, gone: true };
        if (now - tried > 250) { tried = now; refind(m); }
      } else {
        v = seen({ ranges: m.ranges });
        const calm = document.readyState === 'complete' && now > 2300 && now - m.placed > 900 && now - changedAt > 300;
        if (calm && v.share >= SEEN_SHARE) return last();
        if (v.share < SEEN_SHARE && !m.moved) center({ ranges: m.ranges, how: m.how }, true, true);
        if (calm && now - m.placed > 1500 && v.share < SEEN_SHARE) break;
      }
      if (end) break;
      await sleep(120);
    }
    if (v.share >= SEEN_SHARE || m.moved) return last();
    m.waiting = true;                                       // shown by itself when it can be seen again
    if (v.gone) return { how: 'gone' };
    const over = v.blurred || (v.cover && (v.cover.over || !v.out));
    return over ? { how: 'blocked', why: v.blurred ? 'blurred' : 'dialog', over: v.cover ? say(v.cover.el) : '' } : { how: 'close', why: 'hidden' };
  }
  function stay(m, blocked) {
    m.waiting = blocked;
    const top = () => union(linesOf(m.ranges, 3)).top;
    m.top = top();
    let n = 0, covered = 0;
    const until = performance.now();
    m.timer = setInterval(() => {
      if (mark !== m) return;
      if (!alive()) { clear(); return; }
      n++;
      const s = { ranges: m.ranges, how: m.how };
      if (lost(s)) {                                        // drawn again: looked for once a second, for its time
        if (m.waiting ? Date.now() > m.until : (m.left -= 500) <= 0) clear(); else if (n % 2 === 0) refind(m);
        return;
      }
      if (m.waiting) {
        if (Date.now() > m.until) { fade(); return; }
        if (document.hidden) return;
        // (the person scrolls the page under the notice: it is not pulled back)
        if (m.wheel && Math.abs(top() - m.top) > 40) m.free = true;
        m.wheel = false;
        if (!m.free) { center(s, false, true); m.top = top(); }
        if (seen(s).share < SEEN_SHARE) return;
        m.waiting = false; m.moved = false;
        pulse(m);
        return;
      }
      if (document.hidden) return;
      // (a page that clears its own marks, of a search in it, clears this one too)
      if (!m.fading && !Array.from({ length: LEVELS }, (_, i) => CSS.highlights.has(NAME + '-' + i)).includes(true)) level(m.h, 0);
      const now = m.moved ? null : seen(s);
      // a notice that came late, over everything: the mark's time stands still, and it pulses again afterwards
      if (now && now.share < SEEN_SHARE && (now.blurred || (now.cover && now.cover.over))) {
        if (++covered >= 2) { m.waiting = true; m.until = Date.now() + WAIT_BLOCKED_MS; }
        return;
      }
      covered = 0;
      m.left -= 500;
      if (m.left <= 0) { fade(); return; }
      if (now && performance.now() - until < 6000) {
        const u = union(linesOf(m.ranges, 6));
        if (u.top > innerHeight * 0.85 || u.bottom < innerHeight * 0.12 || now.share < SEEN_SHARE) center(s, true, true);
      }
    }, 500);
  }

  // ------------------------------------------------------------------ the steps show.js calls
  const textOf = (s) => s.ranges.map((r) => r.toString()).join(' … ').replace(/\s+/g, ' ').trim().slice(0, 600);
  const say = (e) => (e ? (e.getAttribute('aria-label') || e.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 80) : '');

  // Brings the found passage into view and marks it. { how, text, why, over (what covers it), rect }
  async function place(req) {
    if (!spot || lost(spot)) { look(req); if (!spot) return { how: null }; }
    let s = spot;
    s.req = { quote: req.quote, lines: req.lines };
    const before = [scrollX, scrollY];
    let why = '';
    if (!laidOut(startNode(s)) || !linesOf(s.ranges, 1).length) {
      if (!(await unfold(s))) {
        // folded away for good: the nearest thing around it that can be seen is marked instead
        const near = standIn(startNode(s));
        if (!near) return { how: null, why: 'hidden', text: textOf(s) };
        s = { ranges: [near], how: 'close', share: s.share, req: s.req };
        why = 'hidden';
      }
    } else await uncut(s);
    let v = { share: 0 };
    const again = () => { look(req); if (spot) s = { ...spot, req: s.req }; return !!spot; };
    for (let round = 0; round < 7; round++) {
      center(s, round === 0 || round === 3, round > 0);
      await drawn();
      // (a list drew its rows again while it was scrolled)
      if (lost(s)) { if (!again()) { await sleep(150); if (!again()) return { how: null }; } continue; }
      v = seen(s);
      if (v.share >= SEEN_SHARE) break;
      // text that fades in when it is scrolled to, a head line that slides in: a moment more
      await sleep(v.faint || round > 1 ? 220 : 60);
    }
    spot = s;
    let m = setMark(s);
    if (v.share >= SEEN_SHARE) {
      pulse(m);
      await sleep(200);                                     // what the scrolling set off (a banner, a late picture)
      if (lost(s) && again()) { spot = s; m = setMark(s); pulse(m); }
      v = seen(s);
      if (v.share < SEEN_SHARE) { center(s, true, true); await drawn(); v = seen(s); }
    }
    const ok = v.share >= SEEN_SHARE;
    const over = !ok && (v.blurred || (v.cover && v.cover.over) || (v.cover && !v.out));
    stay(m, !ok);
    const u = union(linesOf(s.ranges, 12));
    const out = { text: textOf(s), rect: { left: u.left, top: u.top, right: u.right, bottom: u.bottom }, share: v.share, moved: before[1] !== scrollY, share_words: s.share };
    if (ok) return { ...out, how: s.how, why };
    if (over) return { ...out, how: 'blocked', why: v.blurred ? 'blurred' : 'dialog', over: v.cover ? say(v.cover.el) : '' };
    return { ...out, how: 'close', why: 'hidden' };
  }
  // For a passage that cannot be laid out: a Range over the nearest text around it that is.
  function standIn(node) {
    for (let a = elementOf(node), n = 0; a && n < 12; a = parentOf(a), n++) {
      if (a.nodeType !== 1 || !a.checkVisibility({ visibilityProperty: true }) || a === document.body) continue;
      const w = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
      let best = null;
      for (let t = w.nextNode(), i = 0; t && i < 3000; t = w.nextNode(), i++) {
        if (!canonNode(t) || SKIP.has(t.parentElement.localName) || !laidOut(t)) continue;
        if (t.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING || !best) best = t; else break;
      }
      if (best) { const r = document.createRange(); r.selectNodeContents(best); if (linesOf([r], 1).length) return r; }
    }
    return null;
  }

  // The frame that holds the passage, seen from its parent: the place in it goes to the middle.
  function framesIn(root, out = []) {
    for (const f of root.querySelectorAll('*')) {
      if (f.localName === 'iframe' || f.localName === 'frame') out.push(f);
      else if (f.shadowRoot || f.localName.includes('-')) { const r = shadowOf(f); if (r) framesIn(r, out); }
    }
    return out;
  }
  async function placeFrame(src, index, rect) {
    const fs = framesIn(document);
    const at = (f) => { try { return f.contentDocument ? f.contentDocument.URL : f.src; } catch (e) { return f.src; } };
    const f = fs.find((x) => at(x) === src) || fs.find((x) => x.src.split('#')[0] === src.split('#')[0]) || fs[index];
    if (!f) return { share: 0, out: true };
    const mid = Math.min(rect.top, 1e6) + Math.min(rect.bottom - rect.top, innerHeight * 0.8) / 2;
    let v = 0, out = false;
    for (let i = 0; i < 4; i++) {
      if (!i) f.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'instant' });
      const b = f.getBoundingClientRect(), port = portOf(f);
      const band = freeStretch(f, port, b.left + rect.left, Math.min(b.right, b.left + rect.right)) || port;
      moveBy(f, b.top + f.clientTop + mid - (band.top + band.bottom) / 2);
      await drawn();
      const c = f.getBoundingClientRect(), x = c.left + (rect.left + rect.right) / 2, y = c.top + f.clientTop + Math.min(rect.top + 8, rect.bottom);
      const p = portOf(f);
      const over = x < p.left || x > p.right || y < p.top || y > p.bottom ? { out: true } : coverAt(x, y, f, false);
      if (!over) { v = 1; break; }
      out = !!over.out;
      await sleep(120);
    }
    const c = f.getBoundingClientRect();
    return { share: v, out, rect: { left: c.left + rect.left, right: c.left + rect.right, top: c.top + rect.top, bottom: c.top + rect.bottom } };
  }

  // Looking further down: lists that only hold the rows in view, feeds that load while one scrolls.
  let box = null, personMoves = false;
  function mainBox() {
    const s = document.scrollingElement || document.documentElement;
    if (s.scrollHeight > innerHeight * 1.15 && getComputedStyle(document.documentElement).overflowY !== 'hidden') return s;
    let best = null, size = 0;
    for (const [fx, fy] of [[0.5, 0.5], [0.3, 0.5], [0.7, 0.5], [0.5, 0.8], [0.15, 0.5], [0.85, 0.5]]) {
      for (const e of stackAt(innerWidth * fx, innerHeight * fy)) {
        if (e.scrollHeight <= e.clientHeight + 20 || !/(auto|scroll|overlay)/.test(getComputedStyle(e).overflowY)) continue;
        const a = e.clientWidth * e.clientHeight * (fx === 0.5 ? 1.5 : 1);
        if (a > size) { size = a; best = e; }
      }
    }
    return best || (s.scrollHeight > innerHeight + 20 ? s : null);
  }
  async function step(where) {
    const t0 = performance.now();
    if (where === 'end') {                // the page holds all its text already: once to the end, for what loads there
      if (!box) return { end: true };
      const e = box.el, had = e.scrollHeight;
      e.scrollTo({ top: had, behavior: 'instant' });
      while (performance.now() - t0 < 1500 && e.scrollHeight <= had && !personMoves) await sleep(50);
      return { end: e.scrollHeight <= had, changed: e.scrollHeight > had, person: personMoves };
    }
    if (where === 'back') { if (box && !personMoves) box.el.scrollTo({ top: box.top, behavior: 'instant' }); box = null; return {}; }
    if (!box) {
      const el = mainBox();
      if (!el) return { end: true };
      box = { el, top: el.scrollTop }; personMoves = false;
      const person = (ev) => { if (!ev.isTrusted) return; personMoves = true; for (const t of ['wheel', 'touchmove', 'keydown', 'mousedown']) removeEventListener(t, person, true); };
      for (const t of ['wheel', 'touchmove', 'keydown', 'mousedown']) addEventListener(t, person, { capture: true, passive: true });
      el.scrollTo({ top: 0, behavior: 'instant' }); if (box.top > 0) { await settle(); return { changed: true }; }
    }
    const e = box.el, had = e.scrollHeight;
    const moved = jump(e, (e === document.scrollingElement ? innerHeight : e.clientHeight) * 0.85);
    await settle();
    // at the end: what loads there needs its server
    const atEnd = () => e.scrollTop + e.clientHeight >= e.scrollHeight - 2 && e.scrollHeight <= had;
    if (atEnd()) while (performance.now() - t0 < 1500 && atEnd() && !personMoves) await sleep(50);
    return { end: atEnd(), changed: changedAt >= t0 || e.scrollHeight > had, person: personMoves };
  }
  async function settle() {
    const t = performance.now();
    await sleep(60);
    while (performance.now() - t < 700 && performance.now() - changedAt < 90) await sleep(40);
  }

  // What the page is, when the passage was not found: covered by a dialog, a consent page, a check whether
  // one is a robot, a sign-in page?
  function what() {
    let hit = 0, all = 0, el = null;
    for (let i = 1; i <= 5; i++) for (let j = 1; j <= 5; j++) {
      all++;
      const c = coverAt(innerWidth * i / 6, innerHeight * j / 6, null, true);
      if (c) { hit++; if (!el || c.el.contains(el)) el = c.el; }
    }
    const t = ((document.body && document.body.innerText) || '').replace(/\s+/g, ' ');
    const head = (document.title + ' ' + t.slice(0, 1500)).toLowerCase();
    const has = (re) => re.test(head);
    let why = '';
    if (t.length < 4000 && has(/captcha|are you (a )?(human|robot)|not a robot|kein roboter|verify(ing)? (that )?you|checking your browser|just a moment|nur einen moment|sicherheits(über)?prüfung|unusual traffic|ungewöhnlichen datenverkehr|access denied|zugriff verweigert|blocked by network security/)) why = 'check';
    else if (hit / all > 0.5) why = 'dialog';
    else if (t.length < 9000 && has(/(cookies?|tracking|werbung|daten).{0,300}(accept|agree|zustimm|einverstanden|akzeptier|einwillig)|(accept|agree|zustimm|akzeptier|einwillig).{0,300}(cookies?|tracking|werbung|daten)/)) why = 'consent';
    else if (t.length < 3000 && (document.querySelector('input[type=password]') || has(/\b(log ?in|sign ?in|anmelden|einloggen)\b.{0,120}\b(continue|to see|fortfahren|weiter|um)\b/))) why = 'sign-in';
    return { why, over: say(el), chars: t.length, title: document.title, url: location.href };
  }

  globalThis.brepperShow = { alive, look, place, hold, placeFrame, step, what, clear, marked: () => !!mark && !mark.waiting };
})();
