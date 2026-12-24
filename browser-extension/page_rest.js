// When does a page keep still? Runs in the page (put there with page_tree.js) and lives there while the
// numbers of its controls are known, a minute after the last use at most. Between two steps it learns what
// changes by itself (a clock, a ticker, a list with prices); from begin() on it notes what else changes.
// wait() ends as soon as something came and nothing more comes for a moment. What moves in (a dialog that
// fades, a menu that slides) is waited for by its own end, a wheel that just began to turn or a "Loading …"
// until it goes. Nothing of the page is kept or told: only that it changed, and when.
(() => {
  'use strict';
  const alive = () => { try { return !!chrome.runtime.id; } catch (e) { return false; } };
  if (globalThis.brepperRest && globalThis.brepperRest.alive()) return true;
  const now = () => performance.now();
  // In a tab nobody sees a timer comes once a second at best: the worker counts instead (ops.js, beat).
  const plain = (ms) => new Promise((r) => setTimeout(r, ms));
  const nap = (ms) => (document.hidden ? chrome.runtime.sendMessage({ t: 'beat', ms }).catch(() => plain(ms)) : plain(ms));
  const FEW = ['class', 'style', 'hidden', 'open', 'inert', 'aria-expanded', 'aria-hidden', 'aria-checked', 'aria-pressed', 'aria-selected', 'aria-current', 'aria-disabled',
    'aria-busy', 'aria-valuenow', 'aria-activedescendant', 'src', 'href', 'disabled', 'data-state', 'data-open'];
  const WHAT = { childList: true, characterData: true, subtree: true, attributes: true, attributeOldValue: true, attributeFilter: FEW };
  const KEEP = 60000, LATELY = 1600;
  const SILENT = /^(script|style|link|meta|noscript|template|title|base)$/;
  // what is moved, shown or made room for; a colour that fades is none of it
  const MOVES = /^(all|transform|translate|scale|opacity|visibility|display|height|width|(max|min)-(height|width)|left|top|right|bottom|inset.*|margin.*|clip-path|grid-template.*)$/;
  const WHEELS = '[aria-busy=true],[role=progressbar]:not([aria-valuenow])';

  let roots = new WeakSet(), born = now(), timer = 0;
  let loud = new Map();                        // what changed between two steps: node -> { n: how often, at, names }
  let own = new Map();                         // of these, what still did when the step began: node -> { names, letters }
  let begun = 0, first = 0, last = 0, was = '', said = '', ticks = 0, turning = new Set(), moving = new Set(), doubt = new Set(), el = null;

  const letters = (n) => (n.textContent || '').slice(0, 20000).replace(/[^\p{L}]+/gu, '');
  const mark = () => { last = now(); if (!first) first = last; };
  function nothing(r) {                        // scripts, styles and white space come and go unseen
    if (r.target.localName === 'head' || SILENT.test(r.target.localName || '')) return true;
    for (const l of [r.addedNodes, r.removedNodes]) {
      for (const n of l) if (n.nodeType === 1 ? !SILENT.test(n.localName) : n.nodeType === 3 && /\S/.test(n.data)) return false;
    }
    return true;
  }
  function take(records) {
    const t = now();
    for (const r of records) {
      const node = r.type === 'characterData' ? r.target.parentNode : r.target;
      if (!node) continue;
      if (r.type === 'attributes' ? r.target.getAttribute(r.attributeName) === r.oldValue : r.type === 'childList' && nothing(r)) continue;
      const name = r.type === 'attributes' ? r.attributeName : '';
      if (!begun) {
        const x = loud.get(node) || { n: 0, at: 0, names: new Set() };
        if (t - x.at > 40) x.n++;
        x.at = t; x.names.add(name);
        loud.set(node, x);
        if (loud.size > 400) loud.delete(loud.keys().next().value);
        continue;
      }
      const known = own.get(node);
      if (known) known.at = t;
      if (known && name) { if (!known.names.has(name)) mark(); continue; }
      if (known && known.names.has('')) { doubt.add(node); continue; }
      mark();
      if (name || said.length > 200) continue;
      if (r.type === 'characterData') said += ' ' + r.target.data;
      else for (const n of r.addedNodes) if (!SILENT.test(n.localName || '')) said += ' ' + (n.textContent || '').slice(0, 200);
    }
  }
  const obs = new MutationObserver(take);
  function watch(root) {
    if (roots.has(root)) return;
    roots.add(root);
    obs.observe(root, WHAT);
  }
  function stay() {                            // nobody asked for a minute: the page is left alone
    clearTimeout(timer);
    timer = setTimeout(() => { obs.disconnect(); roots = new WeakSet(); loud = new Map(); own = new Map(); begun = 0; el = null; }, KEEP);
  }

  // what no change of the content says: a tick, a value, the address, how far the page is scrolled
  const state = () => {
    const s = document.scrollingElement;
    return [location.href, document.title, Math.round(s ? s.scrollTop : 0), Math.round(s ? s.scrollHeight / 40 : 0), document.querySelectorAll('dialog[open],details[open],:popover-open').length,
      ...(el ? [el.isConnected, el.checked, el.value, el.disabled, el.selectedIndex] : [])].join('|');
  };
  const seen = (n) => { const r = n.getBoundingClientRect(); return r.width > 3 && r.height > 3 && n.checkVisibility({ opacityProperty: true, visibilityProperty: true }); };
  const wheels = () => [...document.querySelectorAll(WHEELS)].filter(seen);
  // A wheel, of all that moves without an end (a dot that beats beside a menu entry waits for nothing)
  const turns = (a, on) => /spin|load|rotat|progress|skelet|shimmer|busy|wait|\blds\b/i.test(`${a.animationName || ''} ${on.getAttribute('class') || ''} ${on.id}`) ||
    (!/\S/.test(on.textContent || '') && a.effect.getKeyframes().some((k) => /rotate/.test(`${k.transform || ''}`) || (k.rotate && k.rotate !== 'none')));
  // What still moves in since the step began: 'moves', or 'waits' for a wheel that turns without an end
  function motion() {
    let r = '';
    for (const a of document.getAnimations()) {
      const e = a.effect, on = e && e.target;
      if (!on || a.playState !== 'running' || (a.startTime !== null && a.startTime < ticks) || moving.has(a)) continue;
      const end = e.getComputedTiming().endTime;
      // (nothing moves in a tab nobody sees: a dialog that fades in would stay see-through, so it is there at once)
      if (document.hidden && end !== Infinity) { try { a.finish(); mark(); } catch (e_) { /* it has no end after all */ } continue; }
      if (end === Infinity) {
        const b = on.getBoundingClientRect();
        if (seen(on) && b.bottom > 0 && b.top < innerHeight && turns(a, on)) return 'waits';
        continue;
      }
      if (r || e.pseudoElement || end - (a.currentTime || 0) < 20 || end - (a.currentTime || 0) > 2500) continue;
      const names = a.transitionProperty ? [a.transitionProperty] : Object.keys((e.getKeyframes()[0]) || {});
      if (!names.some((n) => MOVES.test(n.replace(/[A-Z]/g, (c) => '-' + c.toLowerCase())))) continue;
      const b = on.getBoundingClientRect();
      if ((b.width > 40 || b.height > 40 || on.scrollHeight > 40) && /\S/.test(on.textContent || '')) r = 'moves';
    }
    return r;
  }
  const waitingWords = () => { const s = said.replace(/\s+/g, ' ').trim(); return s.length > 0 && s.length < 60 && /(…|\.\.\.)$/.test(s); };

  // From here on what changes counts as the answer to a step. on: the control it is done with
  function begin(on) {
    take(obs.takeRecords());
    const t = now();
    own = new Map();
    for (const [n, x] of loud) if (n.isConnected && x.n > 1 && t - x.at < LATELY) own.set(n, { at: x.at, names: x.names, letters: x.names.has('') ? letters(n) : '' });
    el = on || null; begun = t; first = last = 0; said = ''; doubt.clear();
    ticks = document.timeline.currentTime || 0; turning = new Set(wheels()); was = state();
    moving = new Set(document.hidden ? document.getAnimations() : []);       // (there the clock of the animations stands, too)
    stay();
  }
  // react: so long nothing may happen until "nothing happened"; quiet: so long nothing more may come; most: the
  // end in any case; patience: the end while a wheel turns. since: only what came after that counts (the `at` of
  // the wait before).
  async function wait({ react = 450, quiet = 90, most = 1600, patience = 3000, since = 0 }) {
    if (!begun) begin(null);
    const start = now(), from = since || begun;
    // what the page put off a moment comes with the next second there: not before a timer like that came
    let why = '', turn = !document.hidden || react < 50;
    if (!turn) setTimeout(() => { turn = true; }, 100);
    for (;;) {
      take(obs.takeRecords());
      for (const n of doubt) { const s = letters(n), k = own.get(n); if (k && s !== k.letters) { k.letters = s; mark(); } }
      doubt.clear();
      const s = state();
      if (s !== was) { was = s; mark(); }
      const t = now(), hit = last > 0 && last >= from;
      if (turn && (hit ? t - last >= quiet : t - (since ? start : from) >= react)) {
        const m = motion(), waits = m === 'waits' || waitingWords() || wheels().some((w) => !turning.has(w));
        if (!m && !waits) { why = hit ? 'quiet' : 'nothing'; break; }
        if (t - start >= (waits ? patience : most)) { why = waits ? 'waits' : 'most'; break; }
      } else if (t - start >= Math.max(most, hit ? 0 : react)) { why = 'most'; break; }
      await nap(16);
    }
    stay();
    return { changed: first > 0, why, at: now(), ready: document.readyState, much: !!document.body && document.body.innerText.length > 600 };
  }
  // The step is over: what changes from now on does so by itself, and what did so all along probably still does
  function end() {
    take(obs.takeRecords());
    if (begun) {
      loud = new Map();
      for (const [n, x] of own) if (n.isConnected && now() - x.at < LATELY) loud.set(n, { n: 2, at: x.at, names: x.names });
      begun = 0; el = null;
    }
    stay();
  }
  watch(document);
  stay();
  globalThis.brepperRest = { alive, watch, begin, wait, end, stay, lived: () => now() - born };
  return true;
})()
