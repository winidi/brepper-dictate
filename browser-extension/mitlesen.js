// Mitlesen ("reading along"): while a page is open, keeps a record of every piece of text the
// page renders, whether it was in the visible area, and the own link of the post or comment it
// belongs to. One general method for every page: nothing here knows any site.
//
// Runs in every frame, in the extension's isolated world only. The page cannot see this script,
// call it or send it events, and the script writes nothing into the page (outside test mode).
// Each frame reads its own document and sends what it read to the background script, which
// decides from what the browser reports about the sender whether the document may be read at all
// and attaches it to the session of the tab's page.
//
// Terms (see docs/capture-spec.md): a block is an element with a box of its own that directly
// holds rendered text; its text is that text in document order. "Rendered" means it takes part in
// layout and is not hidden. "Seen" means it was in the visible area while the tab was visible.
(() => {
  'use strict';
  if (globalThis.__mitlesenRunning) return;      // the isolated world's own global, not the page's
  globalThis.__mitlesenRunning = true;
  if (chrome.extension && chrome.extension.inIncognitoContext) return;

  const IS_TOP = (() => { try { return window.top === window; } catch (e) { return false; } })();
  const CAP = 20000;              // characters per record; a longer text continues in further records
  const GRACE_MS = 1000;          // a new record waits this long before it is sent, so that an address
                                  // change right after a page rendered its new content can still
                                  // give the record the new address (or drop it, when that address is blocked)
  const NONBLANK = /\S/;
  const VIS_OPTS = { opacityProperty: true };
  const SHOWN_OPTS = { opacityProperty: true, visibilityProperty: true };

  // events of a transition or animation that may reveal text without any change to the DOM
  const FADE_EVENTS = ['transitionstart', 'transitionend', 'animationstart', 'animationend'];

  // ------------------------------------------------------------------ load measurement
  // Every piece of work this script does on the page's main thread is timed, so the tests can
  // report the longest task and the total time the capture costs.
  // Several pieces of work can run inside one task of the page: change callbacks and event
  // listeners run as microtasks or dispatches of the page's own task, as often as the page pauses
  // with a promise or dispatches an event. The longest task is the sum of all of them, so the time
  // is added up per task: a message to a channel of our own runs after the current task and closes
  // its sum. Work that finds the current task already busy gives way (see taskBusy).
  const stats = { tasks: 0, totalMs: 0, maxMs: 0, maxWhat: '', over50: 0, firstPassMs: null, errors: 0, longestCallMs: 0 };
  let inTask = false;
  let taskSum = 0;                // capture time spent in the current task of the page
  let taskWhat = '';
  let taskOpen = false;
  const taskEnd = new MessageChannel();
  taskEnd.port1.onmessage = () => {
    if (taskSum > 50) stats.over50++;
    taskOpen = false; taskSum = 0; taskWhat = '';
  };
  const TASK_SHARE = 12;          // ms of capture work in one task after which further work waits
  const SLICE_SHARE = 8;          // ms one long batch of changes or of hidden text coming into view takes at once
  const taskBusy = () => taskOpen && taskSum >= TASK_SHARE;
  const timed = (fn, what) => function timedWork(...args) {
    if (inTask) return fn.apply(this, args);
    inTask = true;
    const t0 = performance.now();
    try { return fn.apply(this, args); } finally {
      inTask = false;
      const dt = performance.now() - t0;
      stats.tasks++; stats.totalMs += dt;
      if (dt > stats.longestCallMs) { stats.longestCallMs = dt; stats.longestCallWhat = what || fn.name; }
      if (!taskOpen) { taskOpen = true; taskEnd.port2.postMessage(0); }
      taskSum += dt;
      const w = what || fn.name;
      if (taskWhat.indexOf(w) < 0 && taskWhat.length < 80) taskWhat += (taskWhat ? ',' : '') + w;
      if (taskSum > stats.maxMs) { stats.maxMs = taskSum; stats.maxWhat = taskWhat; }
    }
  };
  // Work that gives way: run in a task of its own, right after the current one, as much as fits
  // into a share of that task; the rest in the next.
  const lateJobs = [];
  let lateScheduled = false;
  const lateChannel = new MessageChannel();
  const runLate = timed(function late() {
    lateScheduled = false;
    const t0 = performance.now();
    while (lateJobs.length) {
      if (performance.now() - t0 >= TASK_SHARE) { scheduleLate(); return; }
      const [fn, arg] = lateJobs.shift();
      try { fn(arg); } catch (e) { failed('late', e); }
    }
  }, 'late');
  lateChannel.port1.onmessage = runLate;
  function scheduleLate() {
    if (lateScheduled) return;
    lateScheduled = true;
    lateChannel.port2.postMessage(0);
  }
  function later(fn, arg) { lateJobs.push([fn, arg]); scheduleLate(); }

  // An error is counted; the last one is kept as where it happened, its kind and the place in this
  // script (never its message, which may quote the page), so that a count can be traced.
  const failed = (where, e) => {
    stats.errors++;
    const at = e && typeof e.stack === 'string' ? (e.stack.split('\n').find((l) => /mitlesen\.js:\d+/.test(l)) || '') : '';
    const m = at.match(/at (\S+) .*mitlesen\.js:(\d+):\d+|mitlesen\.js:(\d+):\d+/);
    stats.lastError = `${where} ${(e && e.name) || 'error'}${m ? ' ' + (m[1] ? m[1] + ':' + m[2] : 'line ' + m[3]) : ''}`;
  };

  // ------------------------------------------------------------------ settings (from the background)
  let key = null;                 // record id prefix the background gave this document
  let testHooks = false;
  let blocklist = [];
  let listBroken = 0;             // entries of the user's list that could not be read (the background tells)
  // (v2.7) recordTyped: what the person types is recorded (form fields, drafts in editable elements);
  // markTyped: this document marks copies of typed text (`typed: 'copy'`) instead of dropping them,
  // keeps typed parts of addresses and goes blind for nothing it remembers. markTyped is fixed when
  // the document starts; recordTyped can only be switched off later (the background drops what a
  // document marked once the switch is off).
  let recordTyped = false;
  let markTyped = false;
  // (v2.7) readSecret: a document with a password or card field is read like any other (the fields
  // themselves never; what is typed into them is never recorded, see "never" below). Fixed when the
  // document starts. Off: the rules of v2.2 (see fieldState).
  let readSecret = false;
  const compileList = (list) => (Array.isArray(list) ? list : []).map((s) => {
    try { return new RegExp(s, 'i'); } catch (e) { return null; }
  }).filter(Boolean);
  // The forms of an address that are matched against the block list: as written, decoded ("/%6Cogin"
  // is "/login"), and for an app that routes by the fragment the route read as a path, below the
  // host and below the page's path. "#/…" and "#!/…" are routes; a bare "#word" is a route too,
  // unless it names a place on the page: an element that is a heading, an anchor (a link element
  // without an address), or a section that a heading starts (a documentation page opened at
  // "#login" is read; "#inbox" naming the box of a mail list is a route).
  function namesPlace(w) {
    let el = null;
    try { el = document.getElementById(w) || document.getElementsByName(w)[0] || null; } catch (e) { el = null; }
    if (!el || el.nodeType !== 1) return false;
    if (isHeading(el) || (el.localName === 'a' && !el.hasAttribute('href'))) return true;
    for (let c = el.firstElementChild, d = 0; c && d < 3; c = c.firstElementChild, d++) if (isHeading(c)) return true;
    if (!NONBLANK.test(el.textContent || '')) { const n = el.nextElementSibling; if (n && isHeading(n)) return true; }
    return false;
  }
  function addrForms(u, own) {
    const out = [u];
    let bare = false;
    const add = (x) => { if (x && out.indexOf(x) < 0) out.push(x); };
    try { add(decodeURI(u)); } catch (e) { /* as written */ }
    try { add(decodeURIComponent(u)); } catch (e) { /* as written */ }
    for (const x of out.slice()) {
      const i = x.indexOf('#');
      if (i < 0) continue;
      let f = x.slice(i + 1).replace(/^!/, '');
      if (!f) continue;
      if (f[0] !== '/') {
        if (!/^[a-z][\w.-]*(?:[/?]|$)/i.test(f)) continue;
        bare = true;
        if (!own || namesPlace(f.split(/[/?]/)[0])) continue;
        f = '/' + f;
      }
      const m = /^(https?:\/\/[^/?#]+)([^?#]*)/i.exec(x);
      if (!m) continue;
      add(m[1] + f);
      add(m[1] + m[2].replace(/\/$/, '') + f);
    }
    return { forms: out, bare };
  }
  let blockedSeen = new Map();     // address -> blocked? (for the current list)
  function isBlockedUrl(url) {
    let u = String(url || '');
    if (/^blob:/i.test(u)) u = u.slice(5);
    if (!/^https?:/i.test(u)) return false;
    const c = blockedSeen.get(u);
    if (c !== undefined) return c;
    // a bare word is judged against this document only for its own address
    const own = noHash(u) === noHash(location.href);
    const { forms, bare } = addrForms(u, own);
    const r = blocklist.some((re) => forms.some((f) => re.test(f)));
    if (bare) return r;                  // depends on the document: not kept
    if (blockedSeen.size > 200) blockedSeen = new Map();
    blockedSeen.set(u, r);
    return r;
  }
  const noHash = (href) => String(href || '').split('#')[0];

  // run state
  let started = false;
  let stopped = false;            // for good: the extension went away or the background said so
  let paused = null;              // 'settings' | 'address' | 'field' while reading is held

  // ------------------------------------------------------------------ flat tree
  // What gets rendered: a shadow host shows its shadow root, a slot shows the nodes assigned to
  // it (or its own children when nothing is assigned). Elements that may host a shadow root:
  const HOST_NAMES = new Set(['article', 'aside', 'blockquote', 'body', 'div', 'footer', 'h1', 'h2', 'h3',
    'h4', 'h5', 'h6', 'header', 'main', 'nav', 'p', 'section', 'span']);
  const domApi = (globalThis.chrome && chrome.dom && typeof chrome.dom.openOrClosedShadowRoot === 'function')
    ? chrome.dom : null;
  const hostRoot = new WeakMap();        // host -> its shadow root (open or closed)
  const adopted = new WeakSet();         // roots observed already
  let rootRefs = [];                     // weak references to adopted roots, for the status and test marking
  let rootRefsPruned = 64;
  const slotOfNode = new WeakMap();      // node -> slot it is assigned to (closed roots hide assignedSlot)
  const nodesOfSlot = new WeakMap();     // slot -> nodes assigned when last looked
  let observer = null;

  const canHost = (el) => HOST_NAMES.has(el.localName) || el.localName.indexOf('-') > 0;
  function rootOf(el) {
    if (!canHost(el)) return null;
    let r = hostRoot.get(el);
    if (r) return r;
    try {
      r = domApi ? domApi.openOrClosedShadowRoot(el) : (el.openOrClosedShadowRoot || el.shadowRoot);
    } catch (e) { r = el.shadowRoot || null; }
    if (r) adoptRoot(el, r);
    return r || null;
  }

  function adoptRoot(host, root) {
    hostRoot.set(host, root);
    if (adopted.has(root)) return;
    adopted.add(root);
    if (observer) observer.observe(root, MO_OPTIONS);
    root.addEventListener('slotchange', onSlotChangeTimed, true);
    // the events of a transition or animation do not leave a shadow root: they are heard at the root
    for (const ev of FADE_EVENTS) root.addEventListener(ev, (e) => nudge(e), { capture: true, passive: true });
    for (const s of root.querySelectorAll('slot')) indexSlot(s);
    rootRefs.push(new WeakRef(root));
    // a password or card field in the root holds the reading back before anything after it is read
    if (noteSensitiveIn(root) && started && !stopped) checkFields();
    if (rootRefs.length > rootRefsPruned * 2) pruneRoots();
  }
  // Roots that left the page are let go: only weak references are kept, and those are dropped.
  function pruneRoots() {
    rootRefs = rootRefs.filter((w) => { const r = w.deref(); return r && r.host && r.host.isConnected; });
    rootRefsPruned = Math.max(64, rootRefs.length);
  }
  const liveRoots = () => rootRefs.map((w) => w.deref()).filter((r) => r && r.host && r.host.isConnected);

  function indexSlot(slot) {
    const old = nodesOfSlot.get(slot);
    if (old) for (const n of old) if (slotOfNode.get(n) === slot) slotOfNode.delete(n);
    const now = slot.assignedNodes();
    for (const n of now) slotOfNode.set(n, slot);
    nodesOfSlot.set(slot, now);
    return now;
  }
  const assignedSlotOf = (n) => n.assignedSlot || slotOfNode.get(n) || null;

  // Every walk up or down the flat tree is bounded: a page can move a slot into its own assigned
  // content, and the flat tree then has a loop.
  const FLAT_DEPTH = 512;
  function flatParent(n) {
    const p = n.parentNode;
    if (!p) return null;
    if (p.nodeType === 11) return p.host || null;
    if (p.nodeType !== 1) return null;
    if (hostRoot.has(p)) return assignedSlotOf(n);   // light child of a host: shown only through a slot
    return p;
  }

  function flatChildren(el) {
    if (el.nodeType !== 1) return Array.from(el.childNodes);
    const r = rootOf(el);
    if (r) return Array.from(r.childNodes);
    const ln = el.localName;
    if (ln === 'slot') {
      const a = nodesOfSlot.get(el) || indexSlot(el);
      if (a.length) return a;
    }
    // a closed <details> shows only its summary
    if (ln === 'details' && !el.open) {
      const s = Array.prototype.find.call(el.children, (c) => c.localName === 'summary');
      return s ? [s] : [];
    }
    return Array.from(el.childNodes);
  }

  function flatContains(anc, n) {
    for (let p = n, d = 0; p && d < FLAT_DEPTH; p = flatParent(p), d++) if (p === anc) return true;
    return false;
  }

  // Never read: form fields and what the user edits, scripts, styles, templates, embedded media
  // and frames (each frame reads itself), elements whose children are not rendered, subtrees hidden
  // from assistive technology, and elements put next to <body> rather than inside it (the page
  // renders its content inside <body>; what sits beside it is added by other programs, such as the
  // menus other extensions draw). An <object> is not on the list: when it shows nothing of its own
  // its children are rendered as fallback content and are ordinary text; when it shows a document,
  // its children have no boxes and the rendering check leaves them out.
  const SKIP = new Set(['script', 'style', 'noscript', 'template', 'input', 'textarea', 'select', 'option',
    'optgroup', 'datalist', 'iframe', 'frame', 'frameset', 'embed', 'canvas', 'video', 'audio',
    'progress', 'meter',
    'head', 'title', 'meta', 'link', 'base', 'desc', 'metadata', 'defs', 'symbol', 'clipPath', 'mask',
    'pattern', 'marker', 'linearGradient', 'radialGradient', 'filter']);
  const SEPARATES = new Set(['script', 'style', 'noscript', 'template', 'input', 'textarea', 'select']);

  function excludedSelf(el) {
    const n = el.localName;
    if (SKIP.has(n)) return true;
    if (el.isContentEditable === true) return true;    // editable: what the user types (contenteditable="false" is not)
    if (el.getAttribute('aria-hidden') === 'true') return true;
    if (signInBoxes.length && signInBoxes.indexOf(el) >= 0) return true;   // a sign-in box on a page read otherwise
    if (editorZones.size && editorZones.has(el)) return true;            // an editor that draws what is typed
    const p = el.parentNode;
    return !!p && p === document.documentElement && n !== 'body' && n !== 'head';
  }

  // Per-slice caches: style answers and structure answers stay valid while no script of the page runs.
  let styleCache = new Map();
  let exclCache = new Map();
  let linkCache = new Map();
  let runningCache = new Map();      // links that would be stamps but for a running time (v2.6): 'position' or 'badge'
  let unitCache = new Map();
  let aboveCache = new Map();
  let wrapCache = new Map();
  let stripCache = new Map();
  let openCache = new Map();
  let linkOnlyCache = new Map();
  let shownCache = new Map();
  let idCache = new Map();
  let nearCache = new Map();
  let ownItemCache = new Map();
  let runCache = new Map();
  let targetCache = new Map();
  let sectionCache = new Map();
  let teaserCache = new Map();
  let aroundCache = new Map();
  let selfCache = new Map();
  let headSelfCache = new Map();
  let plainCache = new Map();
  let kidsCache = new Map();
  let rowCache = new Map();
  const newSlice = () => {
    styleCache = new Map(); exclCache = new Map(); linkCache = new Map(); runningCache = new Map(); unitCache = new Map();
    aboveCache = new Map(); wrapCache = new Map(); stripCache = new Map(); openCache = new Map(); linkOnlyCache = new Map(); shownCache = new Map(); idCache = new Map();
    nearCache = new Map(); ownItemCache = new Map(); runCache = new Map(); targetCache = new Map();
    sectionCache = new Map(); teaserCache = new Map(); cardsCache = new WeakMap(); aroundCache = new Map();
    selfCache = new Map(); headSelfCache = new Map(); plainCache = new Map(); kidsCache = new Map(); rowCache = new Map();
  };

  function styleOf(el) {
    let s = styleCache.get(el);
    if (s === undefined) { const c = getComputedStyle(el); s = { d: c.display, v: c.visibility, x: c.textDecorationLine.indexOf('line-through') >= 0, cut: c.overflow !== 'visible' || (!!c.clip && c.clip !== 'auto') || (!!c.clipPath && c.clipPath !== 'none') }; styleCache.set(el, s); }
    return s;
  }
  const displayOf = (el) => styleOf(el).d;
  const isBoxDisplay = (d) => d !== 'contents' && d !== 'none' && !d.startsWith('inline');
  const isBox = (el) => el.nodeType === 1 && isBoxDisplay(displayOf(el));
  function shown(el) {           // rendered, not hidden by opacity or visibility
    let s = shownCache.get(el);
    if (s === undefined) { s = el.checkVisibility(VIS_OPTS); shownCache.set(el, s); }
    return s;
  }

  function excludedFlat(el) {
    const chain = [];
    let res = false;
    for (let e = el, d = 0; e && e.nodeType === 1 && d < FLAT_DEPTH; e = flatParent(e), d++) {
      const c = exclCache.get(e);
      if (c !== undefined) { res = c; break; }
      chain.push(e);
      if (excludedSelf(e)) { res = true; break; }
    }
    for (const e of chain) exclCache.set(e, res);
    return res;
  }

  function boxAncestor(n) {
    for (let p = n && flatParent(n), d = 0; p && d < FLAT_DEPTH; p = flatParent(p), d++) {
      if (p.nodeType !== 1) return null;
      if (isBox(p)) return p;
    }
    return null;
  }
  const blockOf = (el) => (el.nodeType === 1 && isBox(el) ? el : boxAncestor(el));

  // Is there any non-blank text below el? Bounded: a hidden subtree is not read in full to answer.
  function hasSomeText(el, limit = 64) {
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < limit; n = w.nextNode(), k++) if (NONBLANK.test(n.data)) return true;
    return false;
  }

  // ------------------------------------------------------------------ block text
  // The text a block holds itself: its rendered text nodes in flat-tree order, not those of nested
  // blocks. A nested block, a line break or an excluded element separates words. Read as a job that
  // can stop and go on later, so that no single task grows with the size of one element: a block
  // of ten megabytes is read in many short steps and gives one record per CAP characters.
  const CHUNK = 65536;            // characters of one text node handled per step
  function newTextJob(B) {
    return { B, stack: [[flatChildren(B), 0, B]], node: null, off: 0, buf: '', parts: [], sp: false,
      any: false, hidden: [], done: false, struck: [], struckIn: null };
  }
  // (Brepper) Text that is crossed out on the page: the price from before, a point that is done. It is kept
  // like all text, and noted beside it, so that nobody later takes the old price for the one that holds.
  // A line drawn by an element goes through everything below it; one drawn by other means has the tag.
  const STRUCK_TAGS = new Set(['s', 'strike', 'del']);
  const STRUCK_UP = 8, STRUCK_MOST = 8, STRUCK_CHARS = 200;
  const struckOf = new WeakMap();        // block -> its crossed-out parts, when it was read last
  // Some shops draw the line themselves: a thin box that lies across the middle of the price. Looked for only
  // with a short figure in a short text with a currency, inside its block: every look costs a style of its own.
  const DRAWN_UP = 3, DRAWN_CHARS = 24, DRAWN_KIDS = 6, DRAWN_THICK = 4;
  const CURRENCY = /[$£¥₹€₺₽]|\b(?:EUR|CHF|USD|GBP|PLN|SEK|NOK|DKK|kr|zł|Fr)\b/;
  function drawnThrough(e) {
    const { height: high, width: wide } = e.getBoundingClientRect();
    if (high < 8 || wide < 8) return false;
    for (const which of ['::before', '::after']) {
      const c = getComputedStyle(e, which);
      if (c.position !== 'absolute' || c.content === 'none' || c.content === 'normal' || c.display === 'none') continue;
      const line = parseFloat(c.borderTopWidth) || parseFloat(c.borderBottomWidth) || (clearColour(c.backgroundColor) && c.backgroundImage === 'none' ? 0 : parseFloat(c.height) || 0);
      if (!(line > 0 && line <= DRAWN_THICK) || (parseFloat(c.height) || 0) > high * 0.4 || !((parseFloat(c.width) || 0) >= wide * 0.6)) continue;
      const at = (parseFloat(c.top) + (parseFloat(c.height) || 0) / 2) / high;
      if (at > 0.2 && at < 0.8) return true;            // an underline is at the foot
    }
    return false;
  }
  function struckAt(el, text, B) {
    for (let e = el, d = 0; e && e.nodeType === 1 && d < STRUCK_UP; e = flatParent(e), d++) if (STRUCK_TAGS.has(e.localName) || styleOf(e).x) return e;
    if (text.length > DRAWN_CHARS || !/\d/.test(text)) return null;
    for (let e = el, d = 0; e && e.nodeType === 1 && d < DRAWN_UP && e.childElementCount <= DRAWN_KIDS; e = flatParent(e), d++) {
      const t = e.textContent;
      if (t.length > 2 * DRAWN_CHARS) break;
      if (CURRENCY.test(t) && drawnThrough(e)) return e;
      if (e === B) break;
    }
    return null;
  }
  function noteStruck(job, el, text) {
    if (text.length > CHUNK || !NONBLANK.test(text)) return;
    const by = struckAt(el, text, job.B);
    const t = by && text.replace(/\s+/g, ' ').trim();
    if (!t) { job.struckIn = null; return; }
    const n = job.struck.length;
    // "79," and "99" in spans of their own are one price, as the block's text has it
    const joined = n && job.struckIn === by ? [job.struck[n - 1] + ' ' + t, job.struck[n - 1] + t].find((x) => (job.buf + ' ').indexOf(x) >= 0) : null;
    if (joined) job.struck[n - 1] = joined; else if (n < STRUCK_MOST) job.struck.push(t);
    job.struckIn = by;
  }
  const struckIn = (B, text) => (B && struckOf.get(B) || []).filter((x) => x.length <= STRUCK_CHARS && text.indexOf(x) >= 0);
  function emit(job, s) {
    s = s.replace(/\s+/g, ' ');
    if (!s) return;
    if (s === ' ') { job.sp = true; return; }
    if (s[0] === ' ') { s = s.slice(1); job.sp = true; }
    let tail = false;
    if (s[s.length - 1] === ' ') { s = s.slice(0, -1); tail = true; }
    if (job.sp && job.any) job.buf += ' ';
    job.buf += s;
    job.any = true;
    job.sp = tail;
    while (job.buf.length >= CAP + 1) {        // keep a part open until text follows, so its end is final
      job.parts.push(job.buf.slice(0, CAP));
      job.buf = job.buf.slice(CAP);
    }
  }
  // Runs the job until it is done or the budget is used; budget counts nodes and characters.
  function stepText(job, budget) {
    let left = budget;
    const st = job.stack;
    for (;;) {
      if (job.node) {                         // a long text node, in pieces
        const d = job.node.data;
        const end = Math.min(d.length, job.off + CHUNK);
        emit(job, d.slice(job.off, end));
        left -= (end - job.off) / 64;
        job.off = end;
        if (end >= d.length) job.node = null;
        if (left <= 0) return false;
        continue;
      }
      if (!st.length) break;
      if (--left <= 0) return false;
      const top = st[st.length - 1];
      const list = top[0];
      if (top[1] >= list.length) { st.pop(); continue; }
      const node = list[top[1]++];
      if (node.nodeType === 3) {
        const d = node.data;
        if (!d) continue;
        if (styleOf(top[2]).v === 'visible') {
          if (d.length > CHUNK) { job.node = node; job.off = 0; continue; }
          emit(job, d);
          noteStruck(job, top[2], d);
          left -= d.length / 64;
        } else if (NONBLANK.test(d)) job.hidden.push(top[2]);
      } else if (node.nodeType === 1) {
        if (excludedSelf(node)) {
          // what the spec excludes separates words; other unread elements (link, meta, media,
          // frames) only when they take a box of their own
          if (SEPARATES.has(node.localName) || !SKIP.has(node.localName) || isBox(node)) job.sp = true;
          continue;
        }
        const disp = displayOf(node);
        if (disp === 'none') { if (hasSomeText(node)) job.hidden.push(node); continue; }
        if (node.localName === 'br' || isBoxDisplay(disp)) { job.sp = true; continue; }
        if (disp !== 'contents' && !node.checkVisibility(VIS_OPTS)) { if (hasSomeText(node)) job.hidden.push(node); continue; }
        if (st.length < FLAT_DEPTH) st.push([flatChildren(node), 0, node]);
      }
    }
    if (job.buf) job.parts.push(job.buf);
    job.buf = '';
    job.done = true;
    return true;
  }

  // ------------------------------------------------------------------ own link: reading a time
  // A stamp is a link whose whole text reads as a time. Reading goes by whole patterns over the
  // tokens (relative: number + unit; absolute: day + month, a numeric date, a clock), never by a
  // bag of allowed words: "Müller 2020, S. 12" is no time. Vocabulary: English and German.
  const MONTHS = new Set(('jan january januar jän jänner feb february februar febr mar march mär märz maerz '
    + 'apr april may mai jun june juni jul july juli aug august sep sept september oct october okt oktober '
    + 'nov november dec december dez dezember').split(' '));
  const WEEKDAYS = new Set(('mon monday tue tues tuesday wed wednesday thu thur thurs thursday fri friday sat '
    + 'saturday sun sunday mo montag di dienstag mi mittwoch do donnerstag fr freitag sa samstag so sonntag').split(' '));
  const UNITS = new Set(('sec secs second seconds min mins minute minutes hr hrs hour hours day days wk wks week '
    + 'weeks mos month months yr yrs year years sek sekunde sekunden minuten std stunde stunden tg tag tage tagen '
    + 'woche wochen monat monate monaten jahr jahre jahren').split(' '));
  const SHORT_UNITS = new Set('s m h d w y mo t j wo mon'.split(' '));   // only glued to the number, or with ago / vor
  const ARTICLES = new Set('a an one ein eine einer einem einen'.split(' '));
  const RELDAYS = new Set('yesterday today gestern vorgestern heute'.split(' '));
  const GLUED = /^\d{1,3}(s|sec|secs|m|min|mins|h|hr|hrs|d|w|wk|wks|mo|mos|y|yr|yrs|std|t|tg|j|sek)$/;
  const CLOCK = /^\d{1,2}:\d{2}(:\d{2})?(am|pm)?$/;
  const ISO = /^\d{4}-\d{2}-\d{2}(t\d{2}:\d{2}(:\d{2}(\.\d+)?)?(z|[+-]\d{2}:?\d{2})?)?$/;
  const NUMDATE = /^(\d{1,2})[./](\d{1,2})[./](\d{2}|\d{4})?$/;
  const TZ = /^((utc|gmt)?[+-]\d{1,2}(:?\d{2})?|utc|gmt|cet|cest|mez|mesz)$/;
  const validDM = (d, m) => d >= 1 && d <= 31 && m >= 1 && m <= 12;

  function timeLetters(raw) {
    const s = raw.toLowerCase().replace(/[,·•|()\u2013\u2014]/g, ' ').trim();
    if (!s || s.length > 64) return null;
    const toks = s.split(/\s+/);
    if (toks.length > 9) return null;
    let out = '';
    for (let t of toks) {
      const prev = out[out.length - 1] || '';
      if (ISO.test(t)) { out += 'D'; continue; }
      let m = NUMDATE.exec(t);
      if (m) {
        if (!(validDM(+m[1], +m[2]) || validDM(+m[2], +m[1]))) return null;
        out += 'D'; continue;
      }
      t = t.replace(/\.$/, '');
      if (!t) return null;
      if (CLOCK.test(t)) { out += 'C'; continue; }
      if (/^\d{4}$/.test(t)) { if (+t < 1900 || +t > 2100) return null; out += 'Y'; continue; }
      if (/^['\u2019]\d{2}$/.test(t)) { out += 'Y'; continue; }
      if (/^\d{1,3}$/.test(t)) { out += 'N'; continue; }
      if (/^\d{1,2}(st|nd|rd|th)$/.test(t)) { out += 'N'; continue; }
      if (GLUED.test(t)) { out += 'G'; continue; }
      if (t === 'ago') { out += 'A'; continue; }
      if (t === 'vor') { out += 'V'; continue; }
      if ((t === 'am' || t === 'pm' || t === 'a.m' || t === 'p.m') && (prev === 'C' || prev === 'N')) { out += 'P'; continue; }
      if (t === 'at' || t === 'um' || t === 'on' || t === 'am' || t === '@' || t === '-') { out += 'T'; continue; }
      if (t === 'uhr') { out += 'H'; continue; }
      if (prev === 'N' && (UNITS.has(t) || SHORT_UNITS.has(t))) { out += UNITS.has(t) ? 'U' : 'u'; continue; }
      if (prev === 'E' && UNITS.has(t)) { out += 'U'; continue; }
      if (MONTHS.has(t)) { out += 'M'; continue; }
      if (WEEKDAYS.has(t)) { out += 'W'; continue; }
      if (TZ.test(t)) { out += 'Z'; continue; }
      if (ARTICLES.has(t)) { out += 'E'; continue; }
      if (RELDAYS.has(t)) { out += 'R'; continue; }
      if (t === 'just' || t === 'gerade') { out += 'J'; continue; }
      if (t === 'now' || t === 'jetzt' || t === 'eben') { out += 'O'; continue; }
      return null;
    }
    return out;
  }
  const TIME_FORMS = [
    /^V?(N[Uu])+A?$/,                        // 3 hours ago, vor 2 Std., 2 months 2 weeks ago, 2 Std.
    /^(VE[U]|E[U]A)$/,                       // a day ago, vor einem Tag
    /^V?G+A?$/,                              // 3h, 1h 20m, 5m ago
    /^(O|JO)$/,                              // now, just now, gerade eben
    /^T?R(T?CP?H?)?$/,                       // gestern, yesterday at 3:00 pm
    /^T?W?(NMY?|MNY?|D|MN)(T?CP?H?Z?)?$/,    // Dec 17, 18. Okt. 2026, 2026-12-17 12:41, Monday, August 17, 2026 at 10:09 AM GMT+2
    /^T?CP?H?Z?T?W?(NMY?|MNY?|D|MN)$/,       // the clock first: 13:56, 17 December 2026; 16:45 Uhr am 9. Februar 2017
    /^MY$/,                                  // Aug. 2024, Aug '24 (an older date, shown to the month)
    /^T?W?CP?H?Z?$/,                         // 12:41, 3:00 PM, um 12:41 Uhr
  ];
  function readsAsTime(raw) {
    const L = timeLetters(raw);
    if (!L) return false;
    // a one-letter unit stands alone only as a whole "2 d"; in longer sequences it needs ago / vor
    if (L.indexOf('u') >= 0 && L !== 'Nu' && L.indexOf('A') < 0 && L.indexOf('V') < 0) return false;
    if (!TIME_FORMS.some((re) => re.test(L))) return false;
    // day and month in range where both are given as words and numbers
    const toks = raw.toLowerCase().replace(/[,·•|()\u2013\u2014]/g, ' ').trim().split(/\s+/).map((t) => t.replace(/\.$/, ''));
    for (let i = 0; i < L.length; i++) {
      if (L[i] === 'N' && (L[i + 1] === 'M' || L[i - 1] === 'M') && !(+toks[i].replace(/\D/g, '') >= 1 && +toks[i].replace(/\D/g, '') <= 31)) return false;
    }
    return true;
  }

  // ------------------------------------------------------------------ own link: candidates
  const WORD = /^(perma-?link|link|direct link|direktlink|share|teilen|copy link|link kopieren|(beitrags|kommentar|antwort|nachrichten)-?link|(post|comment|reply|answer|message) link|link to (this )?(post|comment|reply|answer|message)|link zu(m|r)? (diesem |dieser )?(beitrag|kommentar|antwort|nachricht)|#\s?\d{1,7}|(post|beitrag|comment|kommentar|reply|antwort|answer|message|nachricht)\s*#\s?\d{1,7})$/i;
  // The name a post-number link gives itself ("Nachricht 2 von 20", "Post #2", "comment 12"):
  // a bare number as the link's text is then the post's number.
  const NUMBER_LABEL = /^(post|beitrag|comment|kommentar|reply|antwort|answer|message|nachricht)\s*(#|nr\.?|no\.?)?\s?\d{1,7}(\s+(of|von)\s+\d{1,7})?$/i;
  // A short label that names an edit, not the item: its date is the date of a revision.
  const EDIT_WORD = /^(edited|bearbeitet|ge(ä|ae)ndert|updated|aktualisiert|modified)\b/i;
  const HEADING_SEL = 'h1,h2,h3,h4,h5,h6,[role=heading]';
  const isHeading = (el) => /^h[1-6]$/.test(el.localName) || el.getAttribute('role') === 'heading';
  const isTimeEl = (el) => el.localName === 'time' || el.hasAttribute('datetime');

  // Same site: the registrable part of the host name. Without the public suffix list this takes
  // the last two labels, or three when the second-to-last is a short generic label under a
  // two-letter country code ("example.co.uk"). Addresses and single-label hosts compare whole.
  function siteOf(host) {
    const h = String(host || '').toLowerCase().replace(/\.$/, '');
    if (!h || /^[\d.]+$/.test(h) || h.indexOf(':') >= 0 || h.indexOf('.') < 0) return h;
    const p = h.split('.');
    if (p.length <= 2) return h;
    const last = p[p.length - 1];
    const second = p[p.length - 2];
    if (last.length === 2 && /^(co|com|net|org|gov|edu|ac|or|ne|go|mil|ltd|plc|nom|sch)$/.test(second)) return p.slice(-3).join('.');
    return p.slice(-2).join('.');
  }
  // A document without an address of its own (about:srcdoc, about:blank) belongs to the site of
  // the document that made it: its origin.
  function pageSite() {
    if (/^https?:/.test(location.protocol)) return siteOf(location.hostname);
    try { if (self.origin && self.origin !== 'null') return siteOf(new URL(self.origin).hostname); } catch (e) { /* opaque */ }
    return '\u0000';                // matches no link
  }
  let mySite = pageSite();
  let pageNoHash = noHash(location.href);

  // An address whose path is only a date is the archive of a day or month, not an item.
  const dateOnlyPath = (path) => /^\/\d{4}(\/\d{1,2}){0,2}\/?$/.test(path) || /^\/\d{4}-\d{2}(-\d{2})?\/?$/.test(path);
  // A link to a person's profile names the author, not the item, also when it is the item's
  // heading: the path is a common profile word and one name ("/user/name", "/members/name.12") or
  // "/@name". Deeper in the path the same word names a section ("/practice/people/an-article").
  // Below the root ("/forum/profile/12-name/") only the words that never name a section count.
  const profilePath = (path) => /^\/(?:@[^/]+|(?:u|user|users|profile|profiles|member|members|author|authors|people|person|benutzer|mitglied|mitglieder|nutzer|autor|autoren)\/[^/]+)\/?$/i.test(path)
    || /\/(?:profile|profiles|member|members|benutzer|mitglied|mitglieder)\/[^/]+\/?$/i.test(path);
  // A link whose query carries another address is a share, redirect or sign-in endpoint: it does
  // not open the item itself.
  function carriesAddress(u) {
    for (const v of u.searchParams.values()) if (/^(https?:|\/\/|\/|www\.)/i.test(v)) return true;
    return false;
  }
  function normAddr(u) {
    let path = u.pathname;
    if (path.length > 1) path = path.replace(/\/+$/, '');
    return `${u.protocol}//${u.host}${path}${u.search}${u.hash}`;
  }
  function candidateHref(a) {
    const raw = a.getAttribute('href');
    if (raw === null) return null;
    const t = raw.trim();
    if (!t || t === '#' || /^(javascript|mailto|tel|sms|data|blob|about|ftp):/i.test(t)) return null;
    let u;
    try { u = new URL(t, document.baseURI); } catch (e) { return null; }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
    if (siteOf(u.hostname) !== mySite) return null;
    if (dateOnlyPath(u.pathname) && !u.search && !u.hash) return null;
    if (profilePath(u.pathname)) return null;
    if (carriesAddress(u)) return null;
    // a link into this page counts only when its fragment names an item by its number (comment-41);
    // a fragment without a number names a region or a heading (the comments, what is new, the top):
    // only a dated link may lead there (see stampHref), never a title, card or permalink word
    if (regionHash(u)) return null;
    return normAddr(u);
  }
  const regionHash = (u) => !!u.hash && !/\d/.test(u.hash) && u.host === location.host && u.pathname === location.pathname && u.search === location.search;
  // The address of a dated link: as candidateHref, and also a link into a region of this page that
  // holds content (the date a section was updated): it speaks only for blocks inside that region
  // (speaksFor).
  function stampHref(a) {
    const h = candidateHref(a);
    if (h) return h;
    let u;
    try { u = new URL((a.getAttribute('href') || '').trim(), document.baseURI); } catch (e) { return null; }
    if (!regionHash(u)) return null;
    const r = normAddr(u);
    return targetOf(r) ? r : null;      // only a region that holds content (an empty anchor names nothing)
  }
  // Is a is below b: the same address or an address under it (a path below, or the same path
  // with more query or a fragment)?
  function atOrBelow(a, b) {
    if (a === b) return true;
    let x, y;
    try { x = new URL(a); y = new URL(b); } catch (e) { return false; }
    if (x.host !== y.host) return false;
    const yp = y.pathname.replace(/\/+$/, '');
    const xp = x.pathname.replace(/\/+$/, '');
    if (xp === yp) {
      if (!y.search) return true;
      return x.search === y.search || x.search.startsWith(y.search + '&');
    }
    return !y.search && (xp.startsWith(yp + '/') || yp === '');
  }

  // The text of a link as one sees it: parts hidden from the eye are left out (not rendered, such
  // as a copy of the date kept for printing; hidden from assistive technology as well; words clipped
  // to a pixel for screen readers), unless nothing of the link is seen; so are separator signs at
  // its ends ("· 1 h").
  const SEPARATORS = /^[\s·•|\u2013\u2014-]+|[\s·•|\u2013\u2014-]+$/g;
  function seenPart(p, a) {
    let boxed = false;
    for (let e = p, d = 0; e && e !== a && d < 16; e = e.parentElement, d++) {
      if (e.getAttribute('aria-hidden') === 'true') return false;
      if (!boxed && styleOf(e).d !== 'contents') {
        boxed = true;
        if (!shown(e)) return false;
        const r = e.getBoundingClientRect();
        if ((r.width <= 1 || r.height <= 1) && styleOf(e).cut) return false;
      }
    }
    return true;
  }
  // Text the eye can see: rendered, and not cut to a box without size (a tooltip kept without size,
  // words clipped to a pixel for screen readers are not there for the eye; a box without size whose
  // content overflows it is seen).
  // (an element drawn as `display: contents` has no box: the box around it decides)
  function seenText(p) {
    for (let e = p, d = 0; e && d < 16; e = e.parentElement, d++) {
      if (styleOf(e).d === 'contents') continue;
      if (!shown(e)) return false;
      const r = e.getBoundingClientRect();
      return !((r.width <= 1 || r.height <= 1) && styleOf(e).cut);
    }
    return !!p;
  }
  function linkText(a) {
    let s = '', all = '';
    const w = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 64; n = w.nextNode(), k++) {
      all += ' ' + n.data;
      const p = n.parentElement;
      if (p === a || !p || seenPart(p, a)) s += ' ' + n.data;
    }
    const t = (NONBLANK.test(s) ? s : all).replace(/\s+/g, ' ').trim();
    return t.replace(SEPARATORS, '') || t;
  }
  // A link that holds a time element with a datetime and no other seen text is a stamp, whatever
  // the time's text reads.
  function timeOnly(a, text) {
    const els = a.getElementsByTagName('*');
    for (let i = 0; i < els.length && i < 24; i++) {
      const e = els[i];
      if (!isTimeEl(e) || !e.getAttribute('datetime')) continue;
      return (e.textContent || '').replace(/\s+/g, ' ').trim().replace(SEPARATORS, '') === text;
    }
    return false;
  }
  // A short relative form whose unit sign is not known ("3 T.", a number and up to four letters)
  // is a stamp when the link carries a full date in its label, title or tooltip.
  const SHORT_REL = /^\d{1,3}\s?\p{L}{1,4}\.?$/u;
  function shortWithDate(a, text) {
    if (!SHORT_REL.test(text)) return false;
    for (const at of a.attributes) {
      const n = at.name;
      if ((n === 'aria-label' || n === 'title' || n.indexOf('tooltip') >= 0) && at.value.length < 80 && /\d/.test(at.value)
          && readsAsTime(at.value) && !/^\d{1,3}\s?\p{L}{1,4}\.?$/u.test(at.value.trim())) return true;
    }
    return false;
  }
  function timeElementText(a) {
    const els = a.getElementsByTagName('*');
    for (let i = 0; i < els.length && i < 24; i++) {
      if (isTimeEl(els[i])) return (els[i].textContent || '').replace(/\s+/g, ' ').trim();
    }
    return null;
  }

  // Words around a link inside its block: is it set in running text? For a word link ("#4711",
  // "Link"), a plain word right before or after it means it is part of a sentence. For a time
  // link, a sentence needs more: a plain word right next to it and a block that holds running
  // text (a meta line such as "commented 3 hours ago" or "Posted on 17 December by Jane" holds a
  // few words; a sentence that mentions a date holds many).
  // A meta line ("posted 3 hours ago by jane", "vor 2 Std. bearbeitet") holds about five plain
  // words; eight or more plain words around a link is running text.
  const SENTENCE_WORDS = 8;
  const RUN_CHARS = 40;           // running text that makes a unit clearly one item: this many characters
                                  // after its heading outside links, list entries and headings
  function textAround(a) {
    const B = blockOf(a);
    if (!B) return { adjacent: false, words: 0 };
    const nodes = [];
    const w = document.createTreeWalker(B, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 400; n = w.nextNode(), k++) nodes.push(n);
    let words = 0;
    let before = null, after = null, rawBefore = '', rawAfter = null, seenA = false;
    const allAround = !seenText(B);
    const plainText = (n) => {
      const p = n.parentElement;
      if (!p || a.contains(n)) return false;
      const host = p.closest('a,button,time,[datetime],[role=button]');
      return !(host && B.contains(host));
    };
    for (const n of nodes) {
      if (a.contains(n)) { seenA = true; continue; }
      if (!NONBLANK.test(n.data)) continue;
      if (!allAround && !seenText(n.parentElement)) {
        // text not there for the eye is no word beside the link, and nothing next to it either
        if (!seenA) { before = ''; rawBefore = ''; } else if (after === null) { after = ''; rawAfter = ''; }
        continue;
      }
      // text of a block nested in B (a paragraph after an inline link) is not next to the link
      if (n.parentElement && n.parentElement !== B && (blockOf(n.parentElement) || B) !== B) continue;
      const plain = plainText(n);
      if (plain) words += (n.data.match(/\p{L}+/gu) || []).length;
      if (!seenA) { before = plain ? n.data : ''; rawBefore = n.data; }
      else if (after === null) { after = plain ? n.data : ''; rawAfter = n.data; }
    }
    // a word right before or after the link; a link in round brackets ("… (#24)") is a reference
    // inside the line as well, also when the brackets belong to the links around it
    const endsWord = (s) => !!s && /\p{L}\s*$/u.test(s);
    const startsWord = (s) => !!s && /^\s*\p{L}/u.test(s);
    const bracketed = /\(\s*$/.test(rawBefore) || /^\s*\)/.test(rawAfter || '');
    return { adjacent: endsWord(before) || startsWord(after) || bracketed, words };
  }

  // A link whose text is a short plain label and whose accessible name (aria-label) reads as a time
  // carries that time: it reads as a stamp. A label that names an edit does not. A date that stands
  // only in a title attribute (a tooltip) does not make a stamp.
  function labelTime(a, text) {
    if (!text || /\d/.test(text) || text.split(' ').length > 3 || EDIT_WORD.test(text)) return false;
    const label = (a.getAttribute('aria-label') || '').trim();
    return !!label && readsAsTime(label);
  }
  // Is link a rendered? A link drawn as `display: contents` has no box of its own: it is rendered
  // when something inside it is.
  function linkShown(a) {
    if (a.checkVisibility()) return true;
    if (styleOf(a).d !== 'contents') return false;
    for (const c of a.children) if (c.checkVisibility()) return true;
    return false;
  }
  // Does the text of link a spell the last segment of its own path ("20 Minuten" leading to
  // /developer/20-minuten)? Then it is the name of what it leads to, not a time.
  function namesOwnPath(a, text) {
    const slug = (x) => x.toLowerCase().normalize('NFKD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
    let seg;
    try { seg = decodeURIComponent(new URL(a.href).pathname.split('/').filter(Boolean).pop() || ''); } catch (e) { return false; }
    const t = slug(text);
    return !!t && slug(seg) === t;
  }
  // A dated link that leads to a moment (the list of what happened then: a timeline at a time, a
  // calendar day), not to the item, is no stamp: (a) when the page holds several dated links whose
  // addresses differ from one another only in parts that are dates or times; (b) when its address
  // holds a date and a time of day and beyond that no number and no fragment (a number: a run of
  // digits that stands as a word of its own, an id; digits inside a word such as a version in a
  // path are no number). A permalink with a date beside a name of its own (/2026/12/19/the-title)
  // stays a stamp.
  const DATE_PARTS = /(?:19|20)\d{2}-\d{1,2}-\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?|(?:19|20)\d{2}\/\d{1,2}(?:\/\d{1,2})?|\b\d{1,2}\.\d{1,2}\.(?:19|20)?\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?/g;
  const HAS_DAY = /(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}\.\d{1,2}\.\d{2,4}/;
  const HAS_CLOCK = /\d{1,2}:\d{2}/;
  const LONE_NUMBER = /#|(?:^|[^\p{L}\p{N}])\p{N}+(?![\p{L}\p{N}])/u;
  const MOMENT_LOOK = 4000;        // links of the page looked at for the shapes of dated addresses
  function datedShape(href) {
    let d = href;
    try { d = decodeURI(href).replace(/%2B/gi, '+').replace(/%3A/gi, ':').replace(/%2F/gi, '/'); } catch (e) { /* as it is */ }
    const i = d.indexOf('//') >= 0 ? d.indexOf('/', d.indexOf('//') + 2) : 0;
    const rest = i >= 0 ? d.slice(i) : '';
    const parts = rest.match(DATE_PARTS);
    if (!parts) return null;
    return { shape: d.slice(0, Math.max(i, 0)) + rest.replace(DATE_PARTS, '\u0001'), parts, rest };
  }
  let datedIndex = null;
  let datedAt = -1e9;
  function datedLinks() {
    if (datedIndex && performance.now() - datedAt < 2000) return datedIndex;
    const idx = new Map();            // shape -> up to three links with different addresses
    const links = document.links;
    for (let i = 0; i < MOMENT_LOOK; i++) {
      const a = links[i];
      if (!a) break;
      const h = a.href;
      if (!h || !/\d{4}/.test(h)) continue;
      const ds = datedShape(h);
      if (!ds) continue;
      let list = idx.get(ds.shape);
      if (!list) idx.set(ds.shape, list = []);
      if (list.length < 3 && !list.some((x) => x.href === h)) list.push(a);
    }
    datedIndex = idx;
    datedAt = performance.now();
    return idx;
  }
  const datedText = (a) => { const t = linkText(a); return !!t && (readsAsTime(t) || timeElementText(a) === t || timeOnly(a, t)); };
  function momentLink(a) {
    const ds = datedShape(a.href);
    if (!ds) return false;
    // (b) a date and a time of day, and beyond them no number and no fragment
    const joined = ds.parts.join(' ');
    if (HAS_DAY.test(joined) && HAS_CLOCK.test(joined) && !LONE_NUMBER.test(ds.rest.replace(DATE_PARTS, ' '))) return true;
    // (a) several dated links whose addresses differ only in dates or times
    const list = datedLinks().get(ds.shape);
    if (!list) return false;
    for (const b of list) if (b !== a && b.href !== a.href && datedText(b)) return true;
    return false;
  }
  // A word for a day without a number ("yesterday", "heute", a weekday's name) is a stamp as any
  // other time, except where it leads to that day rather than to an item: when it stands in a part
  // for moving around (navigation, a menu, a list of tabs), or when its address names a day or a
  // span of time (a query value or a path part that is itself a word for a day or a period, or a
  // date at the end of the path). A time element with a datetime inside it, or the full date in its
  // title or label, keeps it a stamp in every case.
  const dayWordOnly = (text) => { const L = timeLetters(text); return !!L && /^[RWT]+$/.test(L) && /[RW]/.test(L); };
  const DAY_WORDS = new Set([...RELDAYS, ...WEEKDAYS, 'tomorrow', 'morgen', 'übermorgen', 'uebermorgen', 'tonight']);
  const PERIOD_WORDS = new Set(('day days daily week weeks weekly month months monthly year years yearly hour hours '
    + 'tage woche wochen monat monate jahr jahre stunde stunden period zeitraum range').split(' '));
  const PERIOD_GLUED = new Set('h d w m y t j std hrs wk wks mo mos yr yrs'.split(' '));
  const PERIOD_ADJ = new Set(('last this next past previous prev current recent letzte letzten letzter letztes diese diesen '
    + 'dieser dieses nächste nächsten naechste naechsten vergangene vergangenen aktuelle aktuellen').split(' '));
  const DATE_VALUE = /^(?:(?:19|20)\d{2}[-/.]\d{1,2}(?:[-/.]\d{1,2})?|\d{1,2}\.\d{1,2}\.(?:19|20)?\d{2})$/;
  const DATE_PATH_END = /(?:^|\/)(?:19|20)\d{2}\/\d{1,2}(?:\/\d{1,2})?\/?$/;
  function namesDayOrSpan(v) {
    if (!v || v.length > 48) return false;
    const s = v.toLowerCase().trim();
    if (DATE_VALUE.test(s)) return true;
    const toks = s.split(/[^a-z0-9äöüß]+/).filter(Boolean)
      .flatMap((t) => t.split(/(?<=\d)(?=[a-zäöüß])|(?<=[a-zäöüß])(?=\d)/));
    let day = false;
    for (let i = 0; i < toks.length; i++) {
      const t = toks[i];
      if (DAY_WORDS.has(t) || PERIOD_WORDS.has(t)) { day = true; continue; }
      if (PERIOD_GLUED.has(t) && i > 0 && /^\d+$/.test(toks[i - 1])) { day = true; continue; }
      if (PERIOD_ADJ.has(t) || /^\d{1,3}$/.test(t)) continue;
      return false;
    }
    return day;
  }
  function addressNamesDay(href) {
    let u;
    try { u = new URL(href); } catch (e) { return false; }
    for (const v of u.searchParams.values()) if (namesDayOrSpan(v)) return true;
    let path = u.pathname;
    try { path = decodeURIComponent(path); } catch (e) { /* as it is */ }
    path = path.replace(/\/(?:index\.[a-z]{2,5})?$/i, '');
    if (DATE_PATH_END.test(path)) return true;
    const segs = path.split('/').filter(Boolean);
    if (segs.length && DATE_VALUE.test(segs[segs.length - 1].toLowerCase())) return true;
    // a part named "tag" or "tage" is a tag page more often than a day
    return segs.some((g) => !/^tage?$/i.test(g) && namesDayOrSpan(g));
  }
  const MOVE_PART = 'nav,menu,[role="navigation"],[role="menu"],[role="menubar"],[role="tablist"]';
  function dayWordNoStamp(a, text) {
    if (!dayWordOnly(text) || dayWordDated(a)) return false;
    const role = a.getAttribute('role');
    if (role === 'tab' || role === 'menuitem' || a.closest(MOVE_PART)) return true;
    return addressNamesDay(a.href);
  }
  function fullDateIn(s) {
    const L = s && s.length < 80 ? timeLetters(s.trim()) : null;
    return !!L && readsAsTime(s.trim()) && (/D/.test(L) || (/N/.test(L) && /M/.test(L)));
  }
  function dayWordDated(a) {
    const els = a.getElementsByTagName('*');
    for (let i = 0; i < els.length && i < 24; i++) if (isTimeEl(els[i]) && els[i].getAttribute('datetime')) return true;
    return fullDateIn(a.getAttribute('title')) || fullDateIn(a.getAttribute('aria-label'));
  }
  // (v2.6) A clock that is a running time, not a time of day. A link whose whole text is a bare
  // clock ("3:58", "1:21:39") is no stamp when (A) its address names the same span as an offset
  // (a position in a media: t=238s, start=238, #t=3m58s, #t=3:58); (B) it draws further words that
  // are not part of the time, also words hidden from assistive technology but drawn (a suggestion's
  // title beside its duration); (C) the clock is no time of day (hour 24 or more, minutes or seconds
  // 60 or more: "26:36"); (D) it holds a picture the clock belongs to (a running-time badge on a
  // thumbnail: a picture of at least THUMB_PX in both directions, or the clock drawn over it). Only
  // bare clocks are looked at, so nothing of this runs for any other link.
  const BARE_CLOCK = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/;
  const OFFSET_NAMES = new Set('t ts tc time time_continue timestamp start starttime start_time begin at seek pos position offset from jump'.split(' '));
  const OFFSET_UNITS = /^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?$/;
  const THUMB_PX = 48;            // a picture this large in both directions is no icon
  const PICTURES = new Set(['img', 'picture', 'video', 'canvas']);
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const clockSeconds = (m) => (m[3] !== undefined ? +m[1] * 3600 + +m[2] * 60 + +m[3] : +m[1] * 60 + +m[2]);
  // The seconds an address value names as an offset, or -1. A bare number counts only under a name
  // for a time or position; a value with units (3m58s, 238s) or a clock (3:58) under any name.
  function offsetSeconds(name, value) {
    const v = value.trim().toLowerCase().replace(/^npt:/, '').split(',')[0];
    if (!v || v.length > 16) return -1;
    if (/^\d+(\.\d+)?$/.test(v)) return OFFSET_NAMES.has(name.trim().toLowerCase()) ? Math.floor(+v) : -1;
    let m = OFFSET_UNITS.exec(v);
    if (m && (m[1] || m[2] || m[3])) return +(m[1] || 0) * 3600 + +(m[2] || 0) * 60 + Math.floor(+(m[3] || 0));
    m = BARE_CLOCK.exec(v);
    return m ? clockSeconds(m) : -1;
  }
  // (A) the address names the clock's span as an offset: a query value or a value of the fragment
  function positionLink(a, secs) {
    let u;
    try { u = new URL(a.getAttribute('href') || '', document.baseURI); } catch (e) { return false; }
    const names = (params) => { for (const [k, v] of params) if (offsetSeconds(k, v) === secs) return true; return false; };
    if (u.search && names(u.searchParams)) return true;
    return u.hash.indexOf('=') > 0 && names(new URLSearchParams(u.hash.slice(1)));
  }
  // (B) further words the link draws: text with letters that is rendered (hidden from assistive
  // technology or not) and does not itself read as a time; signs, digits and a drawn copy of the
  // date do not count, nor does anything when all the link draws reads as a time ("12:41 Uhr").
  function drawsMoreWords(a) {
    const w = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
    const nodes = [];
    let words = false;
    for (let n = w.nextNode(), k = 0; n && k < 64; n = w.nextNode(), k++) {
      if (!NONBLANK.test(n.data)) continue;
      nodes.push(n);
      if (words || !/\p{L}/u.test(n.data)) continue;
      const p = n.parentElement;
      const t = n.data.replace(/\s+/g, ' ').trim().replace(SEPARATORS, '');
      if (p && t && !readsAsTime(t) && seenText(p) && styleOf(p).v === 'visible') words = true;
    }
    if (!words) return false;
    let drawn = '';
    for (const n of nodes) { const p = n.parentElement; if (p && seenText(p) && styleOf(p).v === 'visible') drawn += ' ' + n.data; }
    drawn = drawn.replace(/\s+/g, ' ').trim().replace(SEPARATORS, '');
    return !readsAsTime(drawn);
  }
  // (D) a picture the clock belongs to: an img, picture, video or canvas, or a box with a CSS
  // background image, that is THUMB_PX or larger in both directions, or (one not around the clock)
  // over which the clock is drawn. A small icon beside the time is no such picture.
  function clockOnPicture(a, clock) {
    let node = null;
    const w = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 32; n = w.nextNode(), k++) if (n.data.indexOf(clock) >= 0) { node = n; break; }
    let cr;
    const clockBox = () => {
      if (cr === undefined) { cr = null; if (node) { const r = document.createRange(); r.selectNodeContents(node); cr = r.getBoundingClientRect(); } }
      return cr;
    };
    const picture = (e, around) => {
      const r = e.getBoundingClientRect();
      if (r.width >= THUMB_PX && r.height >= THUMB_PX) return true;
      if (around) return false;       // a small box around the clock: an icon set beside it by its background
      const c = clockBox();
      return !!c && c.width > 0 && c.height > 0 && r.width > c.width && r.height > c.height
        && c.left >= r.left - 1 && c.right <= r.right + 1 && c.top >= r.top - 1 && c.bottom <= r.bottom + 1;
    };
    const els = a.getElementsByTagName('*');
    for (let i = -1; i < els.length && i < 16; i++) {
      const e = i < 0 ? a : els[i];
      if (PICTURES.has(e.localName)) { if (picture(e, false)) return true; continue; }
      if (e.namespaceURI === SVG_NS) continue;
      // a box around the clock counts only when large: its size is looked at before its style
      const around = !node || e.contains(node);
      if (around) { const r = e.getBoundingClientRect(); if (r.width < THUMB_PX || r.height < THUMB_PX) continue; }
      if (getComputedStyle(e).backgroundImage === 'none') continue;
      if (picture(e, around)) return true;
    }
    return false;
  }
  // A time element whose datetime holds a calendar date says the clock is a time of day.
  function clockDated(a) {
    const els = a.getElementsByTagName('*');
    for (let i = 0; i < els.length && i < 24; i++) if (isTimeEl(els[i]) && /\d{4}-\d{2}-\d{2}/.test(els[i].getAttribute('datetime') || '')) return true;
    return false;
  }
  // Why a link is a running time: 'position' (A: a moment inside something, never an entry's own
  // link) or 'badge' (B, C, D: the running time of what the link leads to); false when it is none.
  function runningClock(a, text) {
    const m = BARE_CLOCK.exec(text);
    if (!m || clockDated(a)) return false;
    if (positionLink(a, clockSeconds(m))) return 'position';                                // (A)
    if (+m[1] >= 24 || +m[2] >= 60 || (m[3] !== undefined && +m[3] >= 60)) return 'badge';  // (C)
    return drawsMoreWords(a) || clockOnPicture(a, text) ? 'badge' : false;                   // (B), (D)
  }
  // Kind of a link by itself: 'stamp', 'word' or null (title and card depend on the unit).
  function linkKind(a) {
    let c = linkCache.get(a);
    if (c !== undefined) return c;
    c = null;
    const text = linkText(a);
    const label = (a.getAttribute('aria-label') || '').trim();
    const title = (a.getAttribute('title') || '').trim();
    if (text && (readsAsTime(text) || timeElementText(a) === text || timeOnly(a, text) || labelTime(a, text) || shortWithDate(a, text)) && !namesOwnPath(a, text)) {
      const t = textAround(a);
      if (!(t.adjacent && t.words >= SENTENCE_WORDS) && !momentLink(a) && !dayWordNoStamp(a, text)) {
        const run = runningClock(a, text);
        if (!run) c = 'stamp'; else runningCache.set(a, run);
      }
    } else if (text && /^#?\d{1,7}$/.test(text) && (NUMBER_LABEL.test(label) || NUMBER_LABEL.test(title))) {
      // a bare number that names itself the post's number ("Nachricht 2 von 4"): its words around
      // it are that phrase, so only running text speaks against it
      if (textAround(a).words < SENTENCE_WORDS) c = 'word';
    } else if ((text && WORD.test(text)) || (!text && (WORD.test(label) || WORD.test(title)))
      || (text && /^\W*$/.test(text) && (WORD.test(label) || WORD.test(title)))) {
      // a reference such as "#4711" inside running text points to another item
      const t = textAround(a);
      if (!t.adjacent && t.words < SENTENCE_WORDS) c = 'word';
    }
    linkCache.set(a, c);
    return c;
  }

  // A link that names a person or an account says who wrote an item, not which item it is: it is
  // never an item's title or card. Signs the page itself gives: rel="author", author or creator
  // microdata, an h-card (or vcard) around the link, an attribute on the link that carries a user;
  // the profile path (see profilePath) keeps such a link from being a candidate at all, and a
  // heading address shared by several units is checked where titles are found (sharedHeading).
  const USER_ATTR = /^data-[\w-]*(user|author|member|profile|account)/i;
  function personSign(a, U) {
    const rel = (a.getAttribute('rel') || '').toLowerCase();
    if (/(^|\s)author(\s|$)/.test(rel)) return 'rel=author';
    for (let e = a, d = 0; e && e !== U && e.nodeType === 1 && d < 12; e = flatParent(e), d++) {
      const ip = (e.getAttribute('itemprop') || '').toLowerCase();
      if (/(^|\s)(author|creator)(\s|$)/.test(ip)) return 'author microdata';
      const cl = e.classList;
      if (cl && (cl.contains('h-card') || cl.contains('vcard') || cl.contains('p-author'))) return 'h-card';
    }
    for (const at of a.attributes) if (USER_ATTR.test(at.name)) return 'user attribute';
    return null;
  }

  // The page address: the same path (a trailing slash aside) and query.
  function isPageAddr(a) {
    let x, y;
    try { x = new URL(a); y = new URL(pageNoHash); } catch (e) { return false; }
    return x.host === y.host && x.pathname.replace(/\/+$/, '') === y.pathname.replace(/\/+$/, '') && x.search === y.search;
  }
  // The address one level up from the page (the thread a page of it belongs to); '' when none.
  function upOne(href) {
    try {
      const u = new URL(href);
      const p = u.pathname.replace(/\/+$/, '');
      const i = p.lastIndexOf('/');
      return i > 0 ? u.origin + p.slice(0, i) : '';
    } catch (e) { return ''; }
  }
  // Does an address lead into the page being read: the page with a fragment, an address below it,
  // or below the address one level up (a post of this thread, read on page 3 of the thread)?
  function intoPage(a) {
    if (atOrBelow(a, pageNoHash)) return true;
    const up = upOne(pageNoHash);
    return !!up && atOrBelow(a, up);
  }
  // A link into the page (the page's address with a fragment) whose fragment names an element
  // that holds content speaks only for blocks inside that element. Null when it is no such link
  // or the target is empty or missing (an empty anchor says nothing).
  function targetOf(href) {
    if (targetCache.has(href)) return targetCache.get(href);
    let t = null;
    const h = href.indexOf('#');
    if (h > 0 && isPageAddr(href.slice(0, h))) {
      let frag = href.slice(h + 1);
      try { frag = decodeURIComponent(frag); } catch (e) { /* as it is */ }
      if (frag) {
        const el = document.getElementById(frag) || document.getElementsByName(frag)[0] || null;
        if (el && hasSomeText(el, 32)) t = el;
      }
    }
    targetCache.set(href, t);
    return t;
  }
  const speaksFor = (href, B) => { const t = targetOf(href); return !t || flatContains(t, B); };

  // ------------------------------------------------------------------ own link: units
  // Item-like units: semantic item elements and roles (cells too: a cell that holds a link and
  // other text owns that link), elements whose id looks like an item id, repeated custom elements,
  // and one of several siblings of the same shape. Embedded units: blockquote, aside, figure.
  const SEMANTIC_ITEM = new Set(['article', 'li', 'tr', 'dt', 'dd', 'td', 'th']);
  const ITEM_ROLES = new Set(['article', 'comment', 'listitem', 'row', 'treeitem', 'cell', 'gridcell']);
  const EMBEDDED = new Set(['blockquote', 'aside', 'figure']);
  const TEXT_LEVEL = new Set(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'a', 'span', 'label', 'button', 'td', 'th',
    'pre', 'code', 'b', 'i', 'em', 'strong', 'small', 'img', 'svg', 'time', 'br', 'hr', 'abbr', 'cite', 'q', 'sup', 'sub', 'mark', 'u', 's', 'font']);
  const idOf = (el) => el.getAttribute('id') || '';

  // An id that addresses an item is made of words and numbers ("comment-123", "post_12", "4711").
  // An id with a random-looking mix of letters and digits is made by a framework, not an item id.
  function idPattern(id) {
    if (!id || id.indexOf(':') >= 0 || id.length > 80) return null;
    let digits = false;
    const parts = id.split(/([-_.])/);
    for (let i = 0; i < parts.length; i++) {
      const t = parts[i];
      if (!/\d/.test(t)) continue;
      if (!/^[a-z]{0,2}\d+$/i.test(t)) return null;
      if (/\d{2,}/.test(t) || /^\d+$/.test(t)) digits = true;
      parts[i] = '#';
    }
    return digits ? parts.join('') : null;
  }

  // Shape: what makes two elements "the same kind of thing" (two comments, two rows). Classes
  // that hold digits are generated or utility classes and say nothing about the kind.
  let shapeCache = new WeakMap();
  function shapeOf(el) {
    let s = shapeCache.get(el);
    if (s) return s;
    const cls = [];
    if (el.classList) {
      for (const c of el.classList) {
        if (!/\d/.test(c)) cls.push(c);
        else if (c.indexOf('__') > 0 && !/\d/.test(c.slice(0, c.indexOf('__')))) cls.push(c.slice(0, c.indexOf('__')));
      }
    }
    s = { tag: el.localName + '|' + (el.getAttribute('role') || ''), idp: TEXT_LEVEL.has(el.localName) ? null : idPattern(idOf(el)), cls };
    shapeCache.set(el, s);
    return s;
  }
  function similar(a, b) {
    if (a === b) return true;
    if (a.nodeType !== 1 || b.nodeType !== 1 || a.localName !== b.localName) return false;
    const x = shapeOf(a);
    const y = shapeOf(b);
    if (x.tag !== y.tag) return false;
    if (x.idp && y.idp) return x.idp === y.idp;
    if (a.localName.indexOf('-') > 0) return true;
    if ((x.idp || y.idp) && (!x.cls.length || !y.cls.length)) return false;
    if (!x.cls.length || !y.cls.length) return x.cls.length === y.cls.length;
    let common = 0;
    for (const c of x.cls) if (y.cls.indexOf(c) >= 0) common++;
    if (common / (x.cls.length + y.cls.length - common) >= 0.75) return true;
    return common >= 3 && common / Math.min(x.cls.length, y.cls.length) >= 0.75;
  }
  // A unit nested in an item and shaped like it is a reply: same element and role, and a shared
  // class, the same id pattern, the same custom element, or both without any class.
  function shapedLike(a, b) {
    if (a.localName !== b.localName) return false;
    const x = shapeOf(a);
    const y = shapeOf(b);
    if (x.tag !== y.tag) return false;
    if (a.localName.indexOf('-') > 0) return true;
    if (x.idp && y.idp && x.idp === y.idp) return true;
    if (!x.cls.length && !y.cls.length) return true;
    return x.cls.some((c) => y.cls.indexOf(c) >= 0);
  }

  const REPEAT_WINDOW = 6;        // siblings looked at on each side: enough to step over the few
                                  // separators, ads or spacer rows that sit between repeated items
  // Items without item markup (a feed of plain boxes, each a post in wrappers of its own, built
  // differently inside): three or more siblings that each hold a dated link of their own, to
  // different addresses, are items.
  const STAMP_LOOK = 16;            // links looked at in one sibling for its first dated link
  // (only a short link with a digit, or one holding a time element, can be a stamp: the others are
  // passed over without reading them)
  const mayBeStamp = (a) => {
    const t = a.textContent;
    if (t.length > 64) return false;
    return /\d/.test(t) || /\d/.test(a.getAttribute('aria-label') || '') || !!a.querySelector('time,[datetime]');
  };
  // (kept until something inside the element changes: see unitsChanged)
  let stampMemo = new WeakMap();
  // (v2.6) For telling items by their links, a running time (a thumbnail's badge, see runningClock)
  // counts as a link of the entry's own as a dated link does; it never answers as a stamp.
  const entryDated = (a) => linkKind(a) === 'stamp' || runningCache.has(a);
  function ownStamp(el) {
    let r = stampMemo.get(el);
    if (r !== undefined) return r;
    r = null;
    // (the collection is read entry by entry: asking for its length would walk all of a large part)
    const links = el.getElementsByTagName('a');
    for (let i = 0; i < STAMP_LOOK; i++) {
      const a = links[i];
      if (!a) break;
      if (!a.hasAttribute('href') || !mayBeStamp(a) || !entryDated(a)) continue;
      const h = candidateHref(a);
      if (h && !intoThisPage(h)) { r = h; break; }
    }
    stampMemo.set(el, r);
    return r;
  }
  // The dated link of an entry of a list, also one into this page that names an item by its number
  // (a comment's "on Oct 24, 2016" leading to #comment-41): the first one among its first links.
  let entryMemo = new WeakMap();
  function entryStamp(el) {
    let r = entryMemo.get(el);
    if (r !== undefined) return r;
    r = null;
    const links = el.getElementsByTagName('a');
    for (let i = 0; i < STAMP_LOOK; i++) {
      const a = links[i];
      if (!a) break;
      if (!a.hasAttribute('href') || !mayBeStamp(a) || linkKind(a) !== 'stamp' || !linkShown(a)) continue;
      const h = candidateHref(a);
      if (h) { r = h; break; }
    }
    entryMemo.set(el, r);
    return r;
  }
  // Does an entry own a link of its own: a dated link, or a link in or around its heading?
  function entryOwnsLink(el) {
    if (entryStamp(el)) return true;
    const h = el.querySelector(HEADING_SEL);
    if (!h) return false;
    const a = h.closest('a[href]') || h.querySelector('a[href]');
    return !!(a && el.contains(a) && candidateHref(a));
  }
  // An entry of a list, or a sibling of the same shape, whose other entries own links of their own:
  // two or more of them (or the only other one) do.
  function amongLinkedEntries(el) {
    const p = el.parentElement;
    if (!p || TEXT_LEVEL.has(el.localName) || hardStop(el)) return false;
    const li = isListEntry(el);
    let others = 0, owning = 0;
    for (const dir of ['previousElementSibling', 'nextElementSibling']) {
      for (let s = el[dir], i = 0; s && i < REPEAT_WINDOW; s = s[dir], i++) {
        if (li ? !isListEntry(s) : !similar(s, el)) continue;
        others++;
        if (entryOwnsLink(s)) owning++;
        if (owning >= 2) return true;
      }
    }
    return owning >= 1 && others === 1;
  }
  // Thread: a unit that owns one dated link and also holds, outside the box of that link, items with
  // dated links of their own (two or more other addresses: the comments under a first post). The
  // link speaks only for the first post: the largest box around it below the unit that holds none
  // of those links, and, where the post is not wrapped in a box of its own (head, text and the
  // list of replies side by side), the elements beside that box up to the first one that holds
  // such a link. Returns the elements of the first post, or null when the unit holds no such items.
  let threadMemo = new WeakMap();
  const THREAD_LOOK = 600;           // links of a unit looked at for the dated links of other items
  // Entries of lists in U that are boxes of their own: a list entry that holds a box (a division,
  // a paragraph, a section) and not a, two or more of them in one list (bounded).
  function boxEntries(U, a) {
    const out = [];
    const lists = new Map();
    let k = 0;
    for (const e of U.querySelectorAll('li,[role="listitem" i]')) {
      if (++k > 400) break;
      if (e.contains(a) || !e.querySelector('div,p,section,article')) continue;
      const P = e.parentElement;
      if (!P || P === U) continue;
      let l = lists.get(P);
      if (!l) lists.set(P, (l = []));
      if (!l.some((x) => x.contains(e) || e.contains(x))) l.push(e);
    }
    for (const l of lists.values()) if (l.length >= 2) out.push(...l);
    return out;
  }
  function stampBox(U, href, a) {
    let c = threadMemo.get(U);
    if (c && c.href === href) return c.box;
    let box = null;
    if (a && U.contains(a)) {
      const others = [];
      const hrefs = new Set();
      const links = U.getElementsByTagName('a');
      for (let i = 0; i < THREAD_LOOK; i++) {
        const b = links[i];
        if (!b) break;
        if (b === a || !b.hasAttribute('href') || !mayBeStamp(b) || linkKind(b) !== 'stamp') continue;
        const h = stampHref(b);
        if (h && h !== href) { others.push(b); hrefs.add(h); }
      }
      // Before their heads are drawn the items of the list have no dated links yet: entries of a
      // list that are boxes of their own (two or more in one list, each holding a box, not the
      // stamp) mark the items as well; the stamp does not reach into them.
      const entries = hrefs.size >= 2 ? [] : boxEntries(U, a);
      if (hrefs.size >= 2 || entries.length) {
        // per element below the unit: the addresses of the other dated links it holds (or the
        // entries of the list)
        const held = new Map();
        const marks = entries.length ? entries.map((e, i) => [e, 'entry ' + i]) : others.map((o) => [o.parentElement, stampHref(o)]);
        for (const [from, h] of marks) {
          for (let p = from; p && p !== U; p = p.parentElement) {
            let set = held.get(p);
            if (!set) held.set(p, (set = new Set()));
            if (set.has(h)) break;
            set.add(h);
          }
        }
        let top = null;
        for (let p = a.parentElement; p && p !== U; p = p.parentElement) {
          if (held.has(p)) break;
          top = p;
        }
        if (!top) top = a;
        box = [top];
        // the elements before and after the box that hold no other dated link, up to the first
        // one that does or a heading; into a part that holds the list of the others (two or more addresses,
        // not itself an item of the unit's kind) the look goes on along its first elements
        const take = (P, from, depth) => {
          const kids = P.children;
          for (let i = from; i < kids.length && i < 64; i++) {
            const k = kids[i];
            if (k === top || k.contains(top)) continue;
            if (isHeading(k)) return;          // a heading starts what follows (the list's own heading)
            const hs = held.get(k) || (k.localName === 'a' && others.includes(k) ? new Set([stampHref(k)]) : null);
            if (!hs) { box.push(k); continue; }
            if (depth < 8 && hs.size >= 2 && !similar(k, U) && !isListEntry(k) && !similarSibling(k)) take(k, 0, depth + 1);
            return;
          }
        };
        const P = top.parentElement;
        if (P && P !== top) {
          const kids = [...P.children];
          const at = kids.indexOf(top);
          // only when nothing before the box holds such a link
          if (at >= 0 && !kids.slice(0, at).some((k) => held.has(k) || others.includes(k))) take(P, 0, 0);
        }
      }
    }
    threadMemo.set(U, { href, box });
    return box;
  }
  const similarSibling = (el) => {
    for (const s of [el.previousElementSibling, el.nextElementSibling]) if (s && similar(s, el)) return true;
    return false;
  };
  function stampedSibling(el) {
    const p = el.parentNode;
    if (!p || TEXT_LEVEL.has(el.localName) || hardStop(el)) return false;
    if (p.childElementCount < 3) return stampedPair(el);
    const mine = ownStamp(el);
    if (!mine) return false;
    const seen = new Set([mine]);
    for (const dir of ['previousElementSibling', 'nextElementSibling']) {
      for (let s = el[dir], i = 0; s && i < REPEAT_WINDOW; s = s[dir], i++) {
        const h = ownStamp(s);
        if (h) seen.add(h);
        if (seen.size >= 3) return true;
      }
    }
    return false;
  }
  // Two alike siblings, each holding one dated link and no other, to two different addresses (the
  // two comments under a post): items of their own, as three would be. A block in one of them
  // takes its dated link, not the link of the unit around both.
  function stampedPair(el) {
    const mine = soleStamp(el);
    if (!mine) return false;
    for (const s of [el.previousElementSibling, el.nextElementSibling]) {
      if (!s || !similar(s, el)) continue;
      const h = soleStamp(s);
      if (h && h !== mine) return true;
    }
    return false;
  }
  function soleStamp(el) {
    let r = null;
    const links = el.getElementsByTagName('a');
    for (let i = 0; i < STAMP_LOOK; i++) {
      const a = links[i];
      if (!a) return r;
      if (!a.hasAttribute('href') || !mayBeStamp(a) || !entryDated(a)) continue;
      const h = candidateHref(a);
      if (!h || intoThisPage(h)) continue;
      if (r && r !== h) return null;
      r = h;
    }
    return null;
  }
  // Entries of a list drawn without list or item markup (alike boxes without a heading, each
  // opening with a link of its own: a picture or a name): three or more alike siblings whose first
  // seen content lies in a link, to three or more different addresses, are items of their own. A heading link of the box
  // around them names the box, not an entry; an entry whose own links give no address (a person)
  // has none.
  function openingLink(el) {
    let r = openCache.get(el);
    if (r !== undefined) return r;
    r = null;
    const w = document.createTreeWalker(el, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 200; n = w.nextNode(), k++) {
      let e;
      if (n.nodeType === 3) { if (!NONBLANK.test(n.data)) continue; e = n.parentElement; }
      else if (n.localName === 'img' || n.localName === 'svg' || n.localName === 'picture') e = n;
      else continue;
      if (!e || !shown(e)) continue;
      const a = e.closest('a[href]');
      if (a && a !== el && el.contains(a)) r = a.getAttribute('href');
      break;
    }
    openCache.set(el, r);
    return r;
  }
  function plainEntry(el) {
    let r = plainCache.get(el);
    if (r === undefined) { r = plainEntryNow(el); plainCache.set(el, r); }
    return r;
  }
  function plainEntryNow(el) {
    // (an entry that holds a heading is a teaser: its heading's link is its own; the look for one
    // comes after the opening link, which is cheap, so that a large container costs no search)
    if (TEXT_LEVEL.has(el.localName) || isCell(el) || isHeading(el)) return false;
    const mine = openingLink(el);
    if (!mine || el.querySelector(HEADING_SEL)) return false;
    const seen = new Set([mine]);
    for (const dir of ['previousElementSibling', 'nextElementSibling']) {
      for (let s = el[dir], i = 0; s && i < REPEAT_WINDOW; s = s[dir], i++) {
        if (!similar(s, el)) continue;
        const h = openingLink(s);
        if (h) seen.add(h);
        if (seen.size >= 3) return true;
      }
    }
    return false;
  }
  function repeatedSibling(el) {
    let same = 0;
    let s = el.previousElementSibling;
    for (let i = 0; s && i < REPEAT_WINDOW; i++, s = s.previousElementSibling) if (similar(s, el) && ++same >= 2) return true;
    s = el.nextElementSibling;
    for (let i = 0; s && i < REPEAT_WINDOW; i++, s = s.nextElementSibling) if (similar(s, el) && ++same >= 2) return true;
    return false;
  }
  function repeatedCustom(el) {
    const n = el.localName;
    let s = el.previousElementSibling;
    for (let i = 0; s && i < REPEAT_WINDOW; i++, s = s.previousElementSibling) if (s.localName === n) return true;
    s = el.nextElementSibling;
    for (let i = 0; s && i < REPEAT_WINDOW; i++, s = s.nextElementSibling) if (s.localName === n) return true;
    let p = flatParent(el);
    for (let i = 0; p && p.nodeType === 1 && i < 12; i++, p = flatParent(p)) if (p.localName === n) return true;
    return false;
  }
  // A table cell is a unit of its own only in a row of several cells; a lone cell is a wrapper.
  const CELL_ROLES = new Set(['cell', 'gridcell']);
  const CELL_TAGS = new Set(['td', 'th']);
  const isCell = (el) => el.localName === 'td' || el.localName === 'th' || CELL_ROLES.has(el.getAttribute('role') || '')
    || (!!el.parentElement && rowByMarkup(el.parentElement));
  function cellAmongCells(el) {
    for (let s = el.previousElementSibling, i = 0; s && i < 64; s = s.previousElementSibling, i++) if (isCell(s)) return true;
    for (let s = el.nextElementSibling, i = 0; s && i < 64; s = s.nextElementSibling, i++) if (isCell(s)) return true;
    return false;
  }
  // An element whose id carries a token that a same-site link inside it ends with (its last path
  // segment or its fragment): the link opens this element, so the element is an item. The answer is
  // kept until something below the element changes, and the first TOKEN_LINKS links are looked at:
  // every block of a large container asks, and an item holds few links.
  const TOKEN_LINKS = 1000;
  let tokenMemo = new WeakMap();
  function tokenItem(el) {
    let r = tokenMemo.get(el);
    if (r === undefined) { r = tokenItemNow(el); tokenMemo.set(el, r); }
    return r;
  }
  function tokenItemNow(el) {
    const id = idOf(el);
    if (!id || id.length > 80 || TEXT_LEVEL.has(el.localName)) return false;
    const frag = '#' + id;
    const toks = id.split(/[-_.:]/).filter((t) => t.length >= 5 && /^[a-z0-9]+$/i.test(t));
    const links = el.getElementsByTagName('a');
    for (let i = 0, a; i < TOKEN_LINKS && (a = links[i]); i++) {
      const raw = a.getAttribute('href');
      if (!raw) continue;
      // a dated link or permalink inside it to this page with the element's id as fragment (a
      // comment's own date)
      if (raw.endsWith(frag)) {
        const h = candidateHref(a);
        if (h && linkKind(a) && targetOf(h) === el) return true;
      }
      for (const t of toks) {
        if (raw.indexOf(t) < 0) continue;
        const h = candidateHref(a);
        if (!h) continue;
        const u = new URL(h);
        const segs = u.pathname.split('/').filter(Boolean);
        if (segs[segs.length - 1] === t || u.hash.slice(1) === t) return true;
      }
    }
    return false;
  }
  // A list entry or a cell (the units the spec calls wrappers when they hold nothing but a link).
  const ENTRY_TAGS = new Set(['li', 'dt', 'dd', 'td', 'th']);
  const ENTRY_ROLES = new Set(['listitem', 'cell', 'gridcell']);
  const isEntry = (el) => ENTRY_TAGS.has(el.localName) || ENTRY_ROLES.has(el.getAttribute('role') || '');
  // An entry of a list is one of a list by its markup, also when the list holds only this entry.
  const isListEntry = (el) => el.localName === 'li' || el.getAttribute('role') === 'listitem';
  // A table row is a record when it holds two cells or more; a row of one cell lays out the page.
  const isRow = (el) => el.localName === 'tr' || el.getAttribute('role') === 'row' || rowByMarkup(el);
  // Boxes side by side that repeat down the page are rows too, judged by the markup: three or more
  // siblings of one shape, each holding the same number (four or more) of child boxes, laid out in a
  // row (a flex box in the direction of a line, a grid of several columns, a table row).
  const ROW_CELLS_MIN = 4;
  // the child boxes of an element: an empty element (a mark a link jumps to) is none
  const SHAPED = new Set(['img', 'svg', 'video', 'audio', 'canvas', 'iframe', 'input', 'button', 'select', 'textarea', 'picture', 'object', 'embed']);
  function boxKids(el) {
    let k = 0;
    for (let c = el.firstElementChild; c && k <= 13; c = c.nextElementSibling) if (c.firstChild || SHAPED.has(c.localName)) k++;
    return k;
  }
  function rowByMarkup(el) {
    if (el.nodeType !== 1) return false;
    let r = rowCache.get(el);
    if (r !== undefined) return r;
    r = false;
    const k = el.childElementCount >= ROW_CELLS_MIN ? boxKids(el) : 0;
    const P = el.parentElement;
    if (k >= ROW_CELLS_MIN && k <= 12 && P && !TEXT_LEVEL.has(el.localName) && el.localName !== 'tr' && el.localName !== 'tbody'
        && el.localName !== 'table' && !isHeading(el)) {
      let n = 0;
      for (let s = P.firstElementChild, i = 0; s && i < 200 && n < 3; s = s.nextElementSibling, i++) if (s.childElementCount >= k && similar(s, el) && boxKids(s) === k) n++;
      if (n >= 3) {
        const cs = getComputedStyle(el);
        const d = cs.display;
        if (d === 'flex' || d === 'inline-flex') r = cs.flexDirection.startsWith('row') && cs.flexWrap === 'nowrap';
        else if (d === 'grid' || d === 'inline-grid') r = cs.gridTemplateColumns.trim().split(/\s+(?![^(]*\))/).length >= 2;
        else r = d === 'table-row';
      }
    }
    rowCache.set(el, r);
    return r;
  }
  function rowOfCells(el) {
    let n = 0;
    for (let c = el.firstElementChild; c; c = c.nextElementSibling) if (isCell(c) && ++n >= 2) return true;
    return false;
  }
  const semanticItem = (el) => (isCell(el) ? cellAmongCells(el) : isRow(el) ? rowOfCells(el)
    : SEMANTIC_ITEM.has(el.localName) || ITEM_ROLES.has(el.getAttribute('role') || ''));
  // An item id belongs to a repeated unit: a neighbour of the element, or of one of its nearest
  // ancestors, holds an element of the same kind and id pattern at the same depth (the next post of
  // a list, each post wrapped in a box of its own), or an element around it has the same kind and
  // id pattern (a reply inside a post). A numbered id that occurs once (the mount point of an app,
  // a lone notice) names a part of the page, not an item; so does one whose repetition is that of
  // the page's landmarks (the panel inside each of two navigation bars).
  const LANDMARK_TAGS = new Set(['header', 'footer', 'nav', 'aside', 'search']);
  const isLandmark = (el) => LANDMARK_TAGS.has(el.localName) || LANDMARK_ROLES.test(el.getAttribute('role') || '');
  const ID_LEVELS = 3;            // wrappers an item may sit in below the list that repeats it
  const ID_LOOK = 300;            // elements looked at for one answer
  // Does an element that `match`es stand next to el, or next to one of el's nearest wrappers at the
  // same depth? Climbs at most ID_LEVELS wrappers, never to `top`, a landmark or the page's body.
  function repeatedNear(el, match, top) {
    let budget = ID_LOOK;
    const at = (S, depth) => {           // an element at exactly `depth` below S that matches
      if (--budget < 0) return false;
      if (depth === 0) return S !== el && match(S);
      for (let c = S.firstElementChild; c; c = c.nextElementSibling) if (at(c, depth - 1)) return true;
      return false;
    };
    let A = el;
    for (let k = 0; k <= ID_LEVELS && A && budget > 0; k++) {
      let s = A.previousElementSibling;
      for (let i = 0; s && i < REPEAT_WINDOW; i++, s = s.previousElementSibling) if (at(s, k)) return true;
      s = A.nextElementSibling;
      for (let i = 0; s && i < REPEAT_WINDOW; i++, s = s.nextElementSibling) if (at(s, k)) return true;
      const p = A.parentElement;
      if (!p || p === top || hardStop(p) || isLandmark(p)) break;
      A = p;
    }
    return false;
  }
  function idItem(el) {
    let r = idCache.get(el);
    if (r !== undefined) return r;
    r = false;
    const idp = TEXT_LEVEL.has(el.localName) ? null : shapeOf(el).idp;
    if (idp) {
      const match = (e) => e.localName === el.localName && e !== el && shapeOf(e).idp === idp;
      r = repeatedNear(el, match, null);
      for (let p = flatParent(el), d = 0; p && p.nodeType === 1 && !r && d < 40; p = flatParent(p), d++) {
        if (hardStop(p)) break;
        r = match(p);
      }
      // or an element inside it does (a reply nested in the only comment of a thread)
      if (!r) {
        const id = idOf(el);
        const lead = id.slice(0, id.search(/\d/));
        if (lead.length >= 2) {
          for (const e of el.querySelectorAll(`${CSS.escape(el.localName)}[id^="${CSS.escape(lead)}"]`)) if (match(e)) { r = true; break; }
        }
      }
    }
    idCache.set(el, r);
    return r;
  }
  // One of several units of the same kind where it stands (below `top`, when given): a card in a
  // shelf, an entry of a column, a row of a list. A unit that is not is the only one of its kind
  // there (the page's main part, a single section).
  function repeatedUnit(el, top) {
    const key = top || el;
    let c = nearCache.get(el);
    if (c && c.has(key)) return c.get(key);
    const r = idItem(el) || repeatedNear(el, (e) => similar(e, el), top || null);
    if (!c) { c = new Map(); nearCache.set(el, c); }
    c.set(key, r);
    return r;
  }
  function itemLike(el) {
    let r = unitCache.get(el);
    if (r !== undefined) return r;
    unitCache.set(el, false);          // guards the look at the items around it
    const ln = el.localName;
    if (semanticItem(el)) r = true;
    else if (idItem(el)) r = true;
    else if (ln.indexOf('-') > 0) r = repeatedCustom(el) || tokenItem(el);
    else if (tokenItem(el)) r = true;
    else if (TEXT_LEVEL.has(ln)) r = false;
    else {
      const x = shapeOf(el);
      r = ((x.cls.length > 0 || el.hasAttribute('role')) && (repeatedSibling(el) || replyOf(el))) || stampedSibling(el);
    }
    unitCache.set(el, r);
    return r;
  }
  // An element nested in an item and made like it (the same element and role, all of the item's
  // classes, perhaps one more such as a state) is an item of its own: a reply, also when it is the
  // only one at its level.
  // Classes alone do not make two elements alike (layout classes repeat everywhere): the two must
  // also be built alike, their first parts of the same shape.
  function replyOf(el) {
    const A = itemAbove(el);
    if (!A || A.localName !== el.localName) return false;
    const x = shapeOf(el);
    const y = shapeOf(A);
    if (x.tag !== y.tag) return false;
    const classesAlike = similar(el, A)
      || (y.cls.length && y.cls.every((c) => x.cls.indexOf(c) >= 0))     // the item's classes and a state
      || (x.cls.length && x.cls.every((c) => y.cls.indexOf(c) >= 0));    // the item carries a state the reply lacks
    if (!classesAlike) return false;
    const fa = el.firstElementChild;
    const fb = A.firstElementChild;
    return !!fa && !!fb && fb !== el && !fb.contains(el) && similar(fa, fb);
  }
  // A sub-section with a heading of its own inside a unit ("Comments", "Related", "More from …"): a
  // section, details, aside, fieldset or form whose first rendered text belongs to a heading, a
  // summary or a legend. It is a unit of its own for ownership: a link inside it never speaks for
  // text outside it.
  const SECTION_TAGS = new Set(['section', 'details', 'aside', 'fieldset', 'form']);
  function titledSection(el) {
    if (!SECTION_TAGS.has(el.localName)) return false;
    let r = sectionCache.get(el);
    if (r !== undefined) return r;
    r = false;
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 64; n = w.nextNode(), k++) {
      if (!NONBLANK.test(n.data)) continue;
      const p = n.parentElement;
      if (!p || SKIP.has(p.localName)) continue;
      for (let e = p; e && e !== el; e = e.parentElement) {
        if (isHeading(e) || e.localName === 'summary' || e.localName === 'legend') { r = true; break; }
      }
      break;
    }
    // a section that holds the item's first heading is the item's main part (its title and body),
    // not a sub-section of it
    if (r) {
      const I = itemAbove(el);
      const h = I && I.querySelector(HEADING_SEL);
      r = !!I && !!h && !el.contains(h);
    }
    sectionCache.set(el, r);
    return r;
  }
  const isUnit = (el) => itemLike(el) || EMBEDDED.has(el.localName) || titledSection(el);
  // An item by its markup: an article, a list entry, a table row, a term or its definition, or an
  // element with such a role. Only these carry the `id` kind: an id elsewhere names a region.
  const MARKUP_ITEMS = new Set(['article', 'li', 'tr', 'dt', 'dd']);
  const MARKUP_ROLES = /^(article|comment|listitem|row|treeitem)$/;
  const markupItem = (el) => MARKUP_ITEMS.has(el.localName) || MARKUP_ROLES.test(el.getAttribute('role') || '');

  // Where a walk ends: the page body, the main content, a dialog; and the page's landmarks
  // (header, footer, navigation, side column, search) when they stand at page level, that is, not
  // inside an item.
  const HARD_ROLES = /^(main|dialog|alertdialog)$/;
  const LANDMARK_ROLES = /^(banner|contentinfo|navigation|complementary|search)$/;
  const hardStop = (el) => {
    const ln = el.localName;
    return ln === 'body' || ln === 'html' || ln === 'main' || ln === 'dialog' || HARD_ROLES.test(el.getAttribute('role') || '');
  };
  function itemAbove(el) {
    if (aboveCache.has(el)) return aboveCache.get(el);
    let r = null;
    const chain = [];
    for (let p = flatParent(el), d = 0; p && p.nodeType === 1 && d < FLAT_DEPTH; p = flatParent(p), d++) {
      if (aboveCache.has(p)) { r = p && itemLike(p) ? p : aboveCache.get(p); break; }
      chain.push(p);
      if (hardStop(p)) break;
      if (itemLike(p)) { r = p; break; }
    }
    // every element of the chain below the found item has that item above it
    for (let i = 0; i < chain.length; i++) {
      const c = chain[i];
      if (c === r) break;
      if (!aboveCache.has(c)) aboveCache.set(c, r);
    }
    aboveCache.set(el, r);
    return r;
  }
  const landmarkStop = (el) => isLandmark(el) && !itemAbove(el);
  const stopAt = (el) => hardStop(el) || landmarkStop(el);

  // A unit that holds nothing but one link (a list entry or cell around a link) is a wrapper: the
  // link belongs to the unit around it. A link that wraps two or more blocks is a card, and the
  // unit around a card owns it.
  const WRAP_SCAN = 200;          // nodes looked at: a list entry around one link holds a handful;
                                  // past this the unit holds more than a link and is no wrapper
  function linkWrapsBlocks(a) {
    let n = 0;
    const w = document.createTreeWalker(a, NodeFilter.SHOW_ELEMENT);
    for (let e = w.nextNode(), k = 0; e && k < 400; e = w.nextNode(), k++) {
      if (isBox(e) && hasOwnTextNode(e) && ++n >= 2) return true;
    }
    return false;
  }
  function hasOwnTextNode(e) {
    for (let c = e.firstChild; c; c = c.nextSibling) if (c.nodeType === 3 && NONBLANK.test(c.data)) return true;
    return false;
  }
  // A strip of controls (the menu of a post: "Share", "Edit", "Follow"): two or more links or
  // buttons, no heading, and no text outside them. It is a part of the unit around it, not a unit
  // of its own: its permalink word or dated link is that unit's.
  const CONTROL_SEL = 'a[href],button,[role="button"],[role="menuitem"]';
  function controlStrip(V) {
    let r = stripCache.get(V);
    if (r !== undefined) return r;
    let controls = 0, other = false, nodes = 0;
    const all = !seenText(V);
    const stack = [[flatChildren(V), 0, false]];
    while (stack.length && !other) {
      const top = stack[stack.length - 1];
      if (top[1] >= top[0].length) { stack.pop(); continue; }
      const n = top[0][top[1]++];
      if (n.nodeType === 3) { if (!top[2] && WORDISH.test(n.data) && n.parentElement && (all || seenText(n.parentElement))) other = true; continue; }
      if (n.nodeType !== 1) continue;
      if (++nodes > WRAP_SCAN || isHeading(n)) { other = true; break; }
      if (SKIP.has(n.localName)) continue;
      if (!top[2] && n.matches(CONTROL_SEL)) {
        controls++;
        if (n.localName === 'a' && linkWrapsBlocks(n)) { other = true; break; }
        if (stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, true]);
        continue;
      }
      if (stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, top[2]]);
    }
    r = !other && controls >= 2;
    stripCache.set(V, r);
    return r;
  }
  // An entry whose text sits in links only (apart from numbers and punctuation), not counting a list
  // nested in it: an entry of a menu or of a table of contents.
  const NESTED_LIST_SEL = 'ul,ol,menu,[role="list"],[role="menu"]';
  function linkOnlyEntry(V) {
    let r = linkOnlyCache.get(V);
    if (r !== undefined) return r;
    let links = 0, other = false, nodes = 0;
    const stack = [[flatChildren(V), 0, false]];
    while (stack.length && !other) {
      const top = stack[stack.length - 1];
      if (top[1] >= top[0].length) { stack.pop(); continue; }
      const n = top[0][top[1]++];
      if (n.nodeType === 3) { if (!top[2] && /\p{L}/u.test(n.data)) other = true; continue; }
      if (n.nodeType !== 1) continue;
      if (++nodes > WRAP_SCAN) { other = true; break; }
      if (SKIP.has(n.localName) || n.matches(NESTED_LIST_SEL)) continue;
      if (n.localName === 'a' && n.hasAttribute('href')) {
        links++;
        if (linkWrapsBlocks(n)) { other = true; break; }
        if (stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, true]);
        continue;
      }
      if (stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, top[2]]);
    }
    r = !other && links > 0;
    linkOnlyCache.set(V, r);
    return r;
  }
  function isWrapper(V) {
    let r = wrapCache.get(V);
    if (r !== undefined) return r;
    r = false;
    let link = null, other = false, nodes = 0;
    // (what is not seen counts as well when nothing of V is seen: a part hidden as a whole)
    const all = !seenText(V);
    const seen = (e) => all || seenText(e);
    const stack = [[flatChildren(V), 0, false]];
    while (stack.length && !other) {
      const top = stack[stack.length - 1];
      if (top[1] >= top[0].length) { stack.pop(); continue; }
      const n = top[0][top[1]++];
      if (n.nodeType === 3) { if (!top[2] && NONBLANK.test(n.data) && seen(n.parentElement)) other = true; continue; }
      if (n.nodeType !== 1) continue;
      if (++nodes > WRAP_SCAN) { other = true; break; }
      if (SKIP.has(n.localName)) continue;
      if (isUnit(n) && seen(n)) { other = true; break; }
      if (n.localName === 'a' && n.hasAttribute('href')) {
        if (link) { other = true; break; }
        link = n;
        if (stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, true]);
        continue;
      }
      if (stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, top[2]]);
    }
    r = !other && !!link && !linkWrapsBlocks(link);
    wrapCache.set(V, r);
    return r;
  }

  // A wrapper speaks for a block in it only when the block lies in its one link or holds it: text
  // the wrapper keeps without size (a closed menu) was read when it was shown, and is not the link's.
  function wrapsBlock(V, B) {
    if (B === V) return true;
    const a = V.querySelector('a[href]');
    return !a || a.contains(B) || B.contains(a);
  }

  // The candidates a unit owns: links in its flat subtree that are not inside a nested unit of
  // their own. Read as a resumable scan (a unit may be large), memoized until something inside
  // the unit changes.
  const SCAN_STEP = 1500;          // nodes per call; the next call goes on where this one stopped
  const MAX_REGION = 60000;        // a region larger than this is a page, not an item: no own link
  let unitMemo = new WeakMap();
  const LATER_HEADINGS = 16;       // later headings looked at for a part of its own
  // Text before the unit's first heading: short labels (author, date, category, a number) are
  // fine; a block of running text there (outside links: the text of a link names its target) means
  // the heading belongs to something inside the unit.
  function preText(m, node) {
    const p = node.parentElement;
    if (!p || !shown(p) || styleOf(p).v !== 'visible') return;
    const w = (node.data.match(/\p{L}+/gu) || []).length;
    if (!w) return;
    const B = blockOf(p) || p;
    if (!m.pre) m.pre = new Map();
    const n = (m.pre.get(B) || 0) + w;
    m.pre.set(B, n);
    // a label for screen readers (a media player names what it plays) is not running text, nor is
    // the text of a control part drawn as a box of its own with a button in it and no paragraph
    // (a player: its label, its title, "Play")
    if (n >= SENTENCE_WORDS && !labelOnly(p) && !controlPart(B)) m.runBefore = true;
  }
  // The page's own address with a fragment (a link into the page being read)?
  function intoThisPage(href) {
    const h = href.indexOf('#');
    return h > 0 && isPageAddr(href.slice(0, h));
  }
  // A same-site link with a fragment: its address and the element the fragment names (by id, or
  // an anchor by name), or null.
  function fragOf(a) {
    const raw = a.getAttribute('href');
    if (!raw || raw.indexOf('#') < 0) return null;
    let u;
    try { u = new URL(raw.trim(), document.baseURI); } catch (e) { return null; }
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') || siteOf(u.hostname) !== mySite || u.hash.length < 2) return null;
    if (carriesAddress(u)) return null;
    let f = u.hash.slice(1);
    try { f = decodeURIComponent(f); } catch (e) { /* as it is */ }
    const root = a.getRootNode();
    const byId = root && typeof root.getElementById === 'function' ? root.getElementById(f) : document.getElementById(f);
    const T = byId || document.getElementsByName(f)[0] || null;
    // an item's name carries a number (p851638, comment:36); a word names a part of the page
    // (#comments, #quickstart, #respond)
    return T ? { href: normAddr(u), T, num: /\d/.test(f) } : null;
  }
  // Is there an element between link a and T (T around a) shaped like T: a reply inside T whose
  // link names the item it answers, not itself?
  function nestedLike(a, T) {
    for (let e = flatParent(a), d = 0; e && e !== T && e.nodeType === 1 && d < 40; e = flatParent(e), d++) {
      if (shapedLike(e, T) && itemLike(e)) return true;
    }
    return false;
  }
  // Does element e start with a heading that carries an anchor (an id on it or inside it)?
  function startsWithAnchoredHead(e) {
    const h = e.querySelector(HEADING_SEL);
    return !!h && startsWith(h, e) && (!!h.id || !!h.querySelector('[id],a[name]'));
  }
  // The self link of unit U: a link in U that leads to U itself. (a) Its fragment names U, or an
  // item around the link that holds U, with this page's address or another address of the site;
  // an empty anchor before all of U's text, the only one in U, names U as well (the mark a page
  // puts at the start of a comment); (b) its fragment names the heading or anchor that starts U,
  // the link stands in that heading, and U is one of several like units that each start this way.
  // Several different links by (b) are section headings: none is U's. The answer ranks as a dated
  // link when its text is a time.
  const SELF_LOOK = 40;            // links with a fragment looked at in one unit
  // Does the empty anchor T (an anchor element with nothing in it) stand before all text of U, and
  // is it the only empty anchor in U? Then it marks U's start.
  const emptyAnchor = (e) => e.localName === 'a' && !e.firstElementChild && !NONBLANK.test(e.textContent);
  function startMark(T, U) {
    if (T === U || !emptyAnchor(T) || !flatContains(U, T)) return false;
    let first = null;
    const w = document.createTreeWalker(U, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 64; n = w.nextNode(), k++) {
      if (WORDISH.test(n.data) && n.parentElement && shown(n.parentElement)) { first = n; break; }
    }
    if (!first || !(T.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING)) return false;
    let marks = 0;
    for (const e of U.querySelectorAll('a[id],a[name]')) if (emptyAnchor(e) && ++marks > 1) return false;
    return true;
  }
  // Does T hold several items? A row's cells are its parts, not items: a row holds several items
  // only when they stand in its cells.
  function holdsItems(T) {
    if (!isRow(T)) return containerOfItems(T);
    let n = 0;
    for (const c of flatChildren(T)) {
      if (c.nodeType !== 1) continue;
      for (const x of isCell(c) ? flatChildren(c) : [c]) if (x.nodeType === 1 && (itemLike(x) || cardLink(x)) && ++n >= 2) return true;
    }
    return false;
  }
  function selfLink(U, m) {
    let r = selfCache.get(U);
    if (r !== undefined) return r;
    r = null;
    const byA = new Map();
    const byB = new Map();
    let H;
    const list = U.querySelectorAll('a[href*="#"]');
    for (let i = 0; i < list.length && i < SELF_LOOK; i++) {
      const a = list[i];
      const f = fragOf(a);
      if (!f || !f.num || !linkShown(a)) continue;
      const T = startMark(f.T, U) ? U : f.T;
      if ((T === U || T.contains(U)) && itemLike(T) && !holdsItems(T)) {
        if (!nestedLike(a, T) && !byA.has(f.href)) byA.set(f.href, a);
      } else if (U.contains(T)) {
        if (H === undefined) H = U.querySelector(HEADING_SEL);
        const head = H && (T === H || H.contains(T) || T.contains(H)) ? H : null;
        if (head && head.contains(a) && startsWith(head, U) && !byB.has(f.href)) byB.set(f.href, a);
      }
    }
    let pick = null;
    if (byA.size) {
      // a link the unit owns as a candidate first, then the address into this page, then the first
      const all = [...byA];
      pick = all.find(([h]) => m && (m.stamp.has(h) || m.word.has(h))) || all.find(([h]) => intoThisPage(h)) || all[0];
    } else if (byB.size === 1 && repeatedNear(U, (e) => similar(e, U) && startsWithAnchoredHead(e), null)) {
      pick = [...byB][0];
    }
    if (pick) {
      const [href, a] = pick;
      const t = linkText(a);
      r = { link: href, kind: linkKind(a) === 'stamp' || (t && readsAsTime(t) && !momentLink(a) && !dayWordNoStamp(a, t) && !runningClock(a, t)) ? 'stamp' : 'word', self: true };
    }
    selfCache.set(U, r);
    return r;
  }

  // A heading heads something when it is shown and holds text or a link: the empty or hidden
  // heading of a media player's title bar or of its menu heads nothing.
  function headingShown(h) {
    return shown(h) && styleOf(h).v === 'visible' && (hasSomeText(h) || !!h.querySelector('a[href],img'));
  }

  // Does item S begin with a heading that holds a link of the site or sits in one (a teaser)?
  const SHELF_LOOK = 16;           // parts of a unit looked at for a heading link of their own
  function headLinked(S) {
    const h = S.querySelector(HEADING_SEL);
    if (!h) return false;
    const a = h.querySelector('a[href]') || h.closest('a[href]');
    return !!a && S.contains(a) && !!candidateHref(a);
  }

  // The self link of element E that is no item by its look (the only post on its page): E begins
  // with a heading, and a link in that heading, or around it, has a fragment that names E. Not for
  // an element that holds several items.
  // The first heading of E when it holds E's first text (E begins with it), or null. Only the start
  // of E is walked: a large element without a heading costs no search through all of it.
  function headingFirst(E) {
    let H = null;
    const w = document.createTreeWalker(E, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 400; n = w.nextNode(), k++) {
      if (n.nodeType === 1) { if (!H && n.matches(HEADING_SEL)) H = n; continue; }
      if (WORDISH.test(n.data) && n.parentElement && shown(n.parentElement)) return H && H.contains(n) ? H : null;
    }
    return null;
  }
  function headSelf(E) {
    let r = headSelfCache.get(E);
    if (r !== undefined) return r;
    r = null;
    const H = headingFirst(E);
    if (H && !containerOfItems(E)) {
      const around = H.closest('a[href]');
      const links = around && E.contains(around) ? [around] : [...H.querySelectorAll('a[href*="#"]')].slice(0, 8);
      for (const a of links) {
        const f = fragOf(a);
        if (f && f.num && f.T === E && linkShown(a)) { r = { link: f.href, kind: 'word', self: true }; break; }
      }
    }
    headSelfCache.set(E, r);
    return r;
  }

  function scanUnit(U) {
    let m = unitMemo.get(U);
    if (m && m.done) return m;
    if (!m) {
      m = { done: false, stack: [[flatChildren(U), 0, null]], nodes: 0, tooBig: false, stamp: new Map(),
        word: new Map(), links: [], cands: [], textOutside: false, hiddenLinks: false, firstHeading: null,
        title: null, card: null, pre: null, runBefore: false, later: [], split: null, splits: [], subs: [], parts: 0, running: null };
      unitMemo.set(U, m);
    }
    const st = m.stack;
    let n = 0;
    while (st.length) {
      if (++n > SCAN_STEP) return m;
      const top = st[st.length - 1];
      if (top[1] >= top[0].length) { st.pop(); continue; }
      const node = top[0][top[1]++];
      const inLink = top[2];
      if (node.nodeType === 3) {
        if (!NONBLANK.test(node.data)) continue;
        const p = node.parentElement;
        const vis = !!p && shown(p) && styleOf(p).v === 'visible';
        if (!inLink && !m.textOutside && vis) m.textOutside = true;
        if (!m.firstHeading && !m.runBefore && !inLink) preText(m, node);
        continue;
      }
      if (node.nodeType !== 1) continue;
      if (++m.nodes > MAX_REGION) { m.tooBig = true; st.length = 0; break; }
      const ln = node.localName;
      if (SKIP.has(ln)) continue;
      if (isUnit(node) && !isWrapper(node) && !controlStrip(node)) {      // owns its own links
        m.textOutside = true;
        if (m.subs.length < 64 && itemLike(node)) m.subs.push(node);
        continue;
      }
      if (isHeading(node) && headingShown(node)) {
        if (!m.firstHeading) { m.firstHeading = node; m.pre = null; } else if (m.later.length < LATER_HEADINGS) m.later.push(node);
      }
      if (ln === 'a' && node.hasAttribute('href') && !inLink) {
        if (!linkShown(node)) { m.hiddenLinks = true; continue; }
        m.links.push(node);
        const href = candidateHref(node);
        if (href) {
          m.cands.push({ a: node, href });
          const k = linkKind(node);
          if (k && !m[k].has(href)) m[k].set(href, node);
          else if (!k && runningCache.get(node) === 'badge' && !intoThisPage(href)) (m.running || (m.running = new Set())).add(href);
        } else if (linkKind(node) === 'stamp') {
          const h = stampHref(node);
          if (h && !m.stamp.has(h)) m.stamp.set(h, node);
        }
        if (st.length < FLAT_DEPTH) st.push([flatChildren(node), 0, node]);
        continue;
      }
      if (st.length < FLAT_DEPTH) st.push([flatChildren(node), 0, inLink]);
    }
    // title: the link of the unit's first heading (a link inside it or around it). A link that names
    // a person is no title, nor is a link into this page (the anchor of a section heading inside a
    // post): such a link counts only as the unit's self link (see selfLink).
    const headLinks = (h) => new Set(m.cands.filter((c) => (c.a.contains(h) || h.contains(c.a)) && !intoThisPage(c.href)).map((c) => c.href));
    let titleA = null;
    if (m.firstHeading) {
      const hs = [...headLinks(m.firstHeading)];
      // several links in the heading that lead to a path and to paths below it ("owner / name"):
      // the one below all the others names the item
      const t = hs.length === 1 ? hs[0] : hs.length <= 4 ? hs.find((x) => hs.every((y) => atOrBelow(x, y))) : null;
      if (t) { m.title = t; titleA = m.cands.find((c) => c.href === m.title && (c.a.contains(m.firstHeading) || m.firstHeading.contains(c.a))).a; }
    }
    // a row of cells: its title is the link of its first heading in the order of the page, which may
    // stand in a cell that owns its links; a later heading (inside a tag's link in a later cell) is
    // that link's text and nothing more (see rowTitle)
    if (m.title && isRow(U)) {
      const hs = U.querySelectorAll(HEADING_SEL);
      for (let i = 0; i < hs.length && i < 8; i++) {
        if (!headingShown(hs[i])) continue;
        if (hs[i] !== m.firstHeading) { m.title = null; titleA = null; }
        break;
      }
    }
    if (m.title) {
      const why = personSign(titleA, U) || (sharedHeading(U, m.title) ? 'shared heading' : null);
      if (why) { m.person = why; m.title = null; }
    }
    // a later heading that links elsewhere starts a part of its own (a teaser in a shelf): the
    // title covers the unit's text up to there
    if (m.title) {
      for (const h of m.later) {
        const hs = [...headLinks(h)];
        if (hs.some((x) => x !== m.title && !atOrBelow(x, m.title))) {
          if (!m.split) m.split = h;
          m.parts++;
        }
        // a heading with one link of its own (also one below the title: an article under its
        // section) heads a part of the unit, see partFor
        if (hs.length === 1 && hs[0] !== m.title && !hs[0].startsWith(m.title + '#')) m.splits.push({ h, href: hs[0] });
      }
      for (let i = 0; i < m.subs.length && i < SHELF_LOOK && m.parts < 2; i++) if (headLinked(m.subs[i])) m.parts++;
    }
    m.pre = null;
    m.later = null;
    // card: the unit's whole text is one link that wraps two or more blocks
    if (m.links.length === 1 && !m.textOutside && m.cands.length === 1 && linkWrapsBlocks(m.cands[0].a) && !intoThisPage(m.cands[0].href)) {
      const why = personSign(m.cands[0].a, U);
      if (why) m.person = why; else m.card = m.cands[0].href;
    }
    // (v2.6) a running time is no date, but in an entry among alike entries that each hold a link of
    // their own to different addresses (stampedSibling, fed by entryDated) a running-time badge (B, C,
    // D; never a position link, A: a moment inside something) is the entry's own link:
    // the entry's card when it owns nothing stronger and its running times lead to one address only
    // (a video card whose title is no heading). Never for a unit that is no such entry: a player
    // around a wall of stills, an article or player with one preview, a section around a grid.
    if (!m.stamp.size && !m.word.size && !m.title && !m.card && !m.person && m.running && m.running.size === 1 && stampedSibling(U)) m.card = [...m.running][0];
    m.running = null;
    m.anchors = m.cands.map((c) => c.a);
    m.stack = null;
    m.done = true;
    return m;
  }
  const PENDING = { pending: true };
  const NO_LINK = { link: null, kind: null };

  const TURNED_DOWN = { link: null, kind: null, turnedDown: true };

  // A heading's link names the thing the heading heads, and a card link the thing the card shows;
  // for block B that is not always B's item. Why the title or card of unit U does not count for B,
  // or null when it does:
  //   - the heading follows running text of U, or B follows a later heading of U that links
  //     elsewhere: the heading belongs to something inside U;
  //   - the link leads to a parent of this page (the heading of a side box naming the forum or
  //     section the page belongs to);
  //   - U is the only one of its kind where it stands (the page's main part, a single section) and
  //     its heading leads neither to this page nor below it: it leads to a parent or a neighbour
  //     (a lone teaser, see teaserUnit, is the exception: its heading leads to what it teases);
  //   - B sits in a repeated part of U that is an item of its own (a card in a shelf, an entry of a
  //     column, a row of a list) or holds text of list entries, or B, after the title, is nothing
  //     but a link up from the title: B belongs to those items or names that page. Entries that
  //     are one link each keep the title when U is clearly one item: it has running text of its
  //     own, or a stamp that agrees with the title. The block that holds the heading itself keeps
  //     it, unless its own text mixes the heading with list entries in a unit that is not clearly
  //     one item (a column drawn as one block);
  //   - U is a shelf: it holds two or more items headed by links of their own, and U owns no
  //     dated link or permalink; its heading's link names the shelf, for the heading's own block.
  // The reasons that make U a part of something larger come first: then the walk goes on upward.
  // The last three end the walk (see choose).
  const IN_SUB_ITEM = 'the block sits in a repeated part of the unit';
  const LABEL_UP = 'the block is the label of a link to another place, and the unit is not clearly one item';
  const SHELF = 'the unit is a shelf of items headed by links of their own, and the block is in none of them';
  const OWN_BOX = 'the heading link speaks for its own box, and the block sits in a box beside it headed by a title of its own';
  // A unit made of boxes side by side (a story and a media box): the heading link of one box
  // speaks for that box. A block in another box of the unit that is headed by a heading of its own
  // without a link does not take it. Both boxes open with their heading (a few words before it at
  // most: a label, a length).
  const BOX_HEAD_WORDS = 8;
  function otherBox(U, H, B) {
    let C = flatParent(B);
    for (let d = 0; C && C !== U && !flatContains(C, H) && d < FLAT_DEPTH; C = flatParent(C), d++);
    if (!C || !flatContains(C, H)) return false;
    const childOf = (x) => { for (let e = x, d = 0; e && d < FLAT_DEPTH; e = flatParent(e), d++) if (flatParent(e) === C) return e; return null; };
    const X = childOf(H), Y = childOf(B);
    if (!X || !Y || X === Y || X === H || TEXT_LEVEL.has(X.localName) || TEXT_LEVEL.has(Y.localName)) return false;
    let own = null;
    for (const h of Y.querySelectorAll(HEADING_SEL)) {
      if (!headingShown(h)) continue;
      own = h;
      break;
    }
    if (!own || own.querySelector('a[href]') || own.closest('a[href]')) return false;
    return opensWith(X, H) && opensWith(Y, own);
  }
  function opensWith(X, H) {
    let words = 0;
    const w = document.createTreeWalker(X, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 200; n = w.nextNode(), k++) {
      if (H.contains(n) || (H.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING)) return true;
      if (!seenText(n.parentElement)) continue;
      words += (n.data.match(/\p{L}+|\d+/gu) || []).length;
      if (words > BOX_HEAD_WORDS) return false;
    }
    return false;
  }
  function titleRefused(U, m, B, sub, T, kind, subKind, agreeing) {
    if (kind === 'title') {
      if (m.split && follows(B, m.split)) return 'a later heading that links elsewhere starts a part of its own';
    }
    if (pathAbove(T, pageNoHash)) return 'the link leads to a parent of this page';
    // (a semantic item is never a lone card, unless it is a part of an item around it; of its
    // kind: a unit of the same shape that is headed by a link as well; inside an item, only units
    // within that item count: an embedded preview in each post of a feed is still the only one of
    // its post)
    if (kind === 'title' && !isPageAddr(T) && !atOrBelow(T, pageNoHash) && !(semanticItem(U) && !itemAbove(U)) && !headedKin(U)) {
      return 'the unit is the only one of its kind and the link leads away from this page';
    }
    const H = kind === 'title' ? m.firstHeading : null;
    const headingBlock = !!H && (H === B || H.contains(B) || B.contains(H));
    // (a cell is one item when its row is: the dated link may stand in another cell of the row)
    const oneItem = () => agreeing || hasOwnRunText(U, m) || (isCell(U) && clearlyOne(U) === true);
    if (headingBlock) return spansEntries(B, m) && !oneItem() ? IN_SUB_ITEM : null;
    if (H && otherBox(U, H, B)) return OWN_BOX;
    // a shelf: a unit that holds two or more items headed by links of their own is a container;
    // its heading's link names the shelf (its own block), and text of it in none of those items
    // has no own link
    if (kind === 'title' && m.parts >= 2 && !m.stamp.size && !m.word.size && !isPageAddr(T) && !atOrBelow(T, pageNoHash)) return SHELF;
    if ((sub || spansEntries(B, m)) && !(subKind !== 'blocks' && oneItem())) return IN_SUB_ITEM;
    if (H) {
      // a block that is nothing but a link of its own to another place (a seller, an author, a
      // genre, "all categories") names that place, not the item, unless the item is clearly one
      const L = labelLink(B, U, true);
      if (L && L !== T && !atOrBelow(L, T) && !oneItem()) return LABEL_UP;
    }
    return null;
  }
  // Does block B hold, as its own text, text of list entries inside it (a list rendered inline in
  // one block, together with what stands around it)? That text belongs to the entries. A block
  // that holds the unit's heading and a list was such a block when it was read, also when the
  // page has laid it out apart since.
  function spansEntries(B, m) {
    const H = m.firstHeading;
    if (H && H !== B && B.contains(H) && B.querySelector('li, [role="listitem"]')) return true;
    const w = document.createTreeWalker(B, NodeFilter.SHOW_TEXT);
    const links = new Set();
    let outside = false;
    for (let n = w.nextNode(), k = 0; n && k < WRAP_SCAN; n = w.nextNode(), k++) {
      if (!NONBLANK.test(n.data) || (blockOf(n.parentElement) || n.parentElement) !== B) continue;
      for (let e = n.parentElement; e && e !== B; e = e.parentElement) if (isListEntry(e)) return true;
      const a = n.parentElement.closest('a[href]');
      if (a && B.contains(a)) links.add(candidateHref(a) || a); else if (WORDISH.test(n.data)) outside = true;
    }
    // a block whose words all lie in links to two or more places is a row of entries drawn inline
    return !outside && links.size >= 2;
  }
  // The same-site address of the link block B is the label of: B lies inside the link, or all of
  // B's own text lies inside one link within B. Null when there is no such link. With `any`, also
  // a link that is no candidate (a profile, another site): its address as written.
  function labelLink(B, U, any) {
    const addr = (a) => candidateHref(a) || (any ? a.href : null);
    for (let e = B, d = 0; e && e !== U && e.nodeType === 1 && d < FLAT_DEPTH; e = flatParent(e), d++) {
      if (e.localName === 'a' && e.hasAttribute('href')) return addr(e);
    }
    let link;
    const w = document.createTreeWalker(B, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < WRAP_SCAN; n = w.nextNode(), k++) {
      if (!NONBLANK.test(n.data) || (blockOf(n.parentElement) || n.parentElement) !== B) continue;
      let a = n.parentElement;
      while (a && a !== B && !(a.localName === 'a' && a.hasAttribute('href'))) a = a.parentElement;
      if (!a || a === B) return null;
      if (link === undefined) link = a; else if (a !== link) return null;
    }
    return link ? addr(link) : null;
  }
  // Is the path of address a a proper parent of the path of address b (same host; the query is
  // not looked at)?
  function pathAbove(a, b) {
    let x, y;
    try { x = new URL(a); y = new URL(b); } catch (e) { return false; }
    if (x.host !== y.host) return false;
    const xp = x.pathname.replace(/\/+$/, '');
    const yp = y.pathname.replace(/\/+$/, '');
    return xp !== yp && (xp === '' || yp.startsWith(xp + '/'));
  }
  // Is B the element h, inside it, or after it in document order? Elements in different trees
  // count as after (the title is then not given: no guess).
  function follows(B, h) {
    if (B === h || h.contains(B)) return true;
    const pos = h.compareDocumentPosition(B);
    return !!(pos & Node.DOCUMENT_POSITION_DISCONNECTED) || !!(pos & Node.DOCUMENT_POSITION_FOLLOWING);
  }

  // The answer of a unit that owns candidates, for block B; TURNED_DOWN when every candidate the
  // unit owns was turned down for B (the unit is then a part of the item around it); NOT_FOR_BLOCK
  // when none of its candidates speaks for B (links into the page that lead elsewhere in it).
  //   - the strongest kind present wins; one address of it is the answer, except that
  //   - a stamp or word address below the unit's title or card agrees with it: the title or card,
  //     the upper one, is the answer (the topic of a topic row, not its last reply);
  //   - one that disagrees (neither is below the other) is the answer when it leads into the page
  //     being read and the title does not (a heading inside a post that links away is a name or a
  //     category); otherwise the title or card is;
  //   - several addresses of the strongest kind: the title or card when all lie at or below it,
  //     else the stem when one is the stem of all others (a thread and its last page), else none.
  const NOT_FOR_BLOCK = { link: null, kind: null, notForBlock: true };
  const SUB_NO_LINK = { link: null, kind: null, sub: true };
  // The rank of a heading: 1 to 6 by its tag, by aria-level for role="heading" (2 without one).
  function headingLevel(h) {
    const t = /^h([1-6])$/.exec(h.localName);
    if (t) return +t[1];
    const l = parseInt(h.getAttribute('aria-level') || '', 10);
    return l >= 1 && l <= 9 ? l : 2;
  }
  // The part of unit U that block B sits in and that a later heading of U heads with a link of its
  // own: the largest element around that heading that holds neither the unit's first heading nor
  // another such heading (a teaser in a group under a section heading, its player before its
  // heading). Its heading's link, or null. The unit's first heading heads the whole, so only a
  // later heading of a lower rank heads a part; headings of the same rank are parallel (cards side
  // by side), and the unit's own rules decide.
  function partFor(U, m, B) {
    const top = m.firstHeading ? headingLevel(m.firstHeading) : 0;
    for (const { h, href } of m.splits) {
      if (headingLevel(h) <= top) continue;
      let box = h;
      for (let p = box.parentElement; p && p !== U && U.contains(p); p = p.parentElement) {
        if (p.contains(m.firstHeading) || m.splits.some((o) => o.h !== h && p.contains(o.h))) break;
        box = p;
      }
      if (box.contains(B)) return href;
    }
    return null;
  }

  // A post that quotes another holds two dated links: its own in its head, the quoted post's at the
  // head of the quote. A block inside a part that holds a dated link before the block and not the
  // unit's first one belongs to that part (the quoted post); every other block of the unit, the
  // line above the head that says who passed the post on included, and the counters after the
  // quote, takes the first dated link, when that one stands at the start of the unit (only a few
  // words before it).
  const HEAD_WORDS = 16;
  function quotedStamp(U, m, B, addrs) {
    const entries = [...m.stamp.entries()].filter(([h]) => addrs.indexOf(h) >= 0);
    if (entries.length < 2) return null;
    const [firstHref, firstA] = entries[0];
    const before = (a) => B.contains(a) || !!(a.compareDocumentPosition(B) & Node.DOCUMENT_POSITION_FOLLOWING);
    for (let X = flatParent(B), d = 0; X && X !== U && X.nodeType === 1 && d < 40; X = flatParent(X), d++) {
      if (flatContains(X, firstA)) break;
      const inner = [];
      for (const [h, a] of entries) if (flatContains(X, a) && before(a)) inner.push([h, a]);
      if (inner.length > 1) return null;
      // the quoted part opens with its head: before its dated link only links (a picture, the
      // name) and a few words; a body that holds the quote and goes on after it is no such part
      if (inner.length === 1 && headStamp(X, inner[0][1], true)) return { link: inner[0][0], why: 'the block sits in a quoted part headed by its own' };
    }
    return headStamp(U, firstA, false) ? { link: firstHref, why: 'the first stands at the start of the unit' } : null;
  }
  const QUOTE_HEAD_WORDS = 3;       // words outside links before the dated link of a quoted post
  function headStamp(U, a, quoted) {
    let words = 0;
    const w = document.createTreeWalker(U, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 400; n = w.nextNode(), k++) {
      if (a.contains(n)) return true;
      if (a.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING) return true;
      const p = n.parentElement;
      if (!p || !shown(p)) continue;
      if (quoted && p.closest('a[href]')) continue;
      words += (n.data.match(/\p{L}+/gu) || []).length;
      if (words > (quoted ? QUOTE_HEAD_WORDS : HEAD_WORDS)) return false;
    }
    return false;
  }
  function choose(U, m, B, sub, say, subKind) {
    const speaks = (h) => speaksFor(h, B);
    if (m.title && m.splits.length && !sub) {
      const p = partFor(U, m, B);
      // a block that is a link of its own (a category label in the teaser) is not answered by the part
      const L = p && labelLink(B, U, true);
      if (p && (!L || L === p) && speaks(p)) { if (say) say(`the block sits in a part headed by its own link ${p}`); return { link: p, kind: 'title' }; }
    }
    const stamps = [...m.stamp.keys()].filter(speaks);
    const words = [...m.word.keys()].filter(speaks);
    let title = m.title && speaks(m.title) ? m.title : null;
    // a heading that follows running text of the unit is no title of it (a link preview inside a
    // post): it neither answers nor stands against the unit's stamp
    if (title && m.runBefore) { if (say) say(`title ${title} follows running text: no title of the unit`); title = null; }
    const card = m.card && speaks(m.card) ? m.card : null;
    if (!stamps.length && !words.length && !title && !card) {
      if (say) say('its links into the page lead elsewhere in it');
      return NOT_FOR_BLOCK;
    }
    const tc = new Set();
    if (title) tc.add(title);
    if (card) tc.add(card);
    const Tall = tc.size === 1 ? [...tc][0] : null;
    const Tkind = Tall ? (card === Tall ? 'card' : 'title') : null;
    const agreeing = !!Tall && stamps.concat(words).some((a) => atOrBelow(a, Tall));
    let T = Tall;
    // a title turned down because B sits in an item of its own ends the walk: that item has no
    // link, and it never takes the link of the item around it either
    let down = TURNED_DOWN;
    let inSub = false;
    if (T) {
      const why = titleRefused(U, m, B, sub, T, Tkind, subKind, agreeing);
      if (why) { if (say) say(`${Tkind} ${T} not for this block: ${why}`); T = null; if (why === IN_SUB_ITEM || why === LABEL_UP || why === SHELF || why === OWN_BOX) down = SUB_NO_LINK; }
      inSub = why === IN_SUB_ITEM || why === OWN_BOX;
    }
    const k = stamps.length ? 'stamp' : words.length ? 'word' : null;
    if (k) {
      const addrs = k === 'stamp' ? stamps : words;
      // a repeated part limits titles and cards only: the unit's own dated link or word answers
      // as if the refused title or card were not there
      if (inSub) {
        if (addrs.length === 1) { if (say) say(`${k} ${addrs[0]}: a repeated part does not limit it`); return { link: addrs[0], kind: k }; }
        const stem = addrs.find((x) => addrs.every((y) => atOrBelow(y, x)));
        if (stem) { if (say) say(`${addrs.length} ${k} addresses below ${stem}`); return { link: stem, kind: k }; }
        if (say) say(`${addrs.length} ${k} addresses: ${addrs.slice(0, 3).join(' , ')}`);
        return NO_LINK;
      }
      if (k === 'stamp' && addrs.length > 1 && !(Tall && addrs.every((x) => atOrBelow(x, Tall)))) {
        const q = quotedStamp(U, m, B, addrs);
        if (q) { if (say) say(`${addrs.length} stamps: ${q.why}`); return { link: q.link, kind: 'stamp' }; }
      }
      if (addrs.length === 1) {
        const a = addrs[0];
        if (!Tall) return { link: a, kind: k };
        if (atOrBelow(a, Tall)) {
          if (T) return { link: T, kind: Tkind };
          return down === SUB_NO_LINK ? down : { link: a, kind: k };
        }
        if (intoPage(a) && !intoPage(Tall)) {
          if (say) say(`${k} ${a} leads into this page, the ${Tkind} ${Tall} does not`);
          return down === SUB_NO_LINK ? down : { link: a, kind: k };
        }
        // order in the head: a dated link that stands before the heading heads the unit (a status
        // with a preview card below it); the heading's link names what the heading heads
        const sa = k === 'stamp' && Tkind === 'title' && m.firstHeading ? m.stamp.get(a) : null;
        if (sa && !m.firstHeading.contains(sa) && (sa.compareDocumentPosition(m.firstHeading) & Node.DOCUMENT_POSITION_FOLLOWING)) {
          if (say) say(`${k} ${a} stands before the heading with the ${Tkind} ${Tall}`);
          return down === SUB_NO_LINK ? down : { link: a, kind: k };
        }
        if (say) say(`${k} ${a} points elsewhere than the ${Tkind} ${Tall}`);
        return T ? { link: T, kind: Tkind } : down;
      }
      if (Tall && addrs.every((x) => atOrBelow(x, Tall))) return T ? { link: T, kind: Tkind } : down;
      if (!Tall) {
        const stem = addrs.find((x) => addrs.every((y) => atOrBelow(y, x)));
        if (stem) { if (say) say(`${addrs.length} ${k} addresses below ${stem}`); return { link: stem, kind: k }; }
      }
      if (say) say(`${addrs.length} ${k} addresses: ${addrs.slice(0, 3).join(' , ')}`);
      return NO_LINK;
    }
    if (T) return { link: T, kind: Tkind };
    if (Tall) return down;
    if (say) say('title and card differ');
    return NO_LINK;
  }
  const owns = (m) => m.stamp.size > 0 || m.word.size > 0 || !!m.title || !!m.card;

  // A repeated part of a unit is an item of its own (a card, a review, a slide, an entry that is a
  // link or a button) when it renders more than one block ('blocks'), or when all its text sits in
  // one link or button ('control'). A part that is a single line of plain text (one of the detail
  // lines of a card, a bullet) is the unit's own text (false).
  const CONTROL_ROLES = new Set(['button', 'link', 'tab', 'menuitem', 'option']);
  const isControl = (e) => (e.localName === 'a' && e.hasAttribute('href')) || e.localName === 'button' ||
    CONTROL_ROLES.has(e.getAttribute('role') || '');
  const WORDISH = /[\p{L}\p{N}]/u;
  const RUN_SCAN = 400;           // text nodes looked at for running text of a unit
  function itemOfItsOwn(el) {
    let r = ownItemCache.get(el);
    if (r !== undefined) return r;
    r = false;
    let first = null, ctl, mixed = false, nodes = 0;
    const stack = [[flatChildren(el), 0, isControl(el) ? el : null]];
    while (stack.length && !r && nodes <= WRAP_SCAN) {
      const top = stack[stack.length - 1];
      if (top[1] >= top[0].length) { stack.pop(); continue; }
      const n = top[0][top[1]++];
      nodes++;
      if (n.nodeType === 3) {
        if (!NONBLANK.test(n.data) || !n.parentElement || !shown(n.parentElement)) continue;
        const b = blockOf(n.parentElement) || n.parentElement;
        // separators between entries ("a, b · c") are not text of their own
        const word = WORDISH.test(n.data);
        if (!first) { first = b; if (word) ctl = top[2]; } else {
          if (b !== first) r = true;
          if (word) { if (ctl === undefined) ctl = top[2]; else if (top[2] !== ctl) mixed = true; }
        }
        continue;
      }
      if (n.nodeType === 1 && !SKIP.has(n.localName) && stack.length < FLAT_DEPTH) stack.push([flatChildren(n), 0, top[2] || (isControl(n) ? n : null)]);
    }
    r = r ? 'blocks' : (first && ctl && !mixed && nodes <= WRAP_SCAN ? 'control' : false);
    ownItemCache.set(el, r);
    return r;
  }

  // Does unit U have running text of its own after its heading (an excerpt, a body): RUN_CHARS
  // characters or more outside links, buttons, list entries, headings and units nested in U (a
  // teaser's excerpt is the teaser's text, not U's)? Then U is an item, and entries of it that are
  // one link each (author, category, tags) are its labels; a unit without such text (a heading over
  // a column of links) is a group, and its entries are items.
  function hasOwnRunText(U, m) {
    let r = runCache.get(U);
    if (r !== undefined) return r;
    r = false;
    const H = m.firstHeading;
    let chars = 0;
    const w = document.createTreeWalker(U, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && !r && k < RUN_SCAN; n = w.nextNode(), k++) {
      if (!WORDISH.test(n.data)) continue;
      const p = n.parentElement;
      if (!p || (H && (H.contains(p) || !follows(p, H)))) continue;
      let skip = false;
      for (let e = p; e && e !== U && !skip; e = e.parentElement) skip = isControl(e) || isListEntry(e) || isHeading(e) || (isUnit(e) && !isWrapper(e)) || plainEntry(e);
      if (skip || !shown(p)) continue;
      chars += n.data.replace(/\s+/g, ' ').trim().length;
      if (chars >= RUN_CHARS) r = true;
    }
    runCache.set(U, r);
    return r;
  }
  // A unit that owns nothing and sits inside an item without being shaped like it is a part of
  // that item (a bullet in a post); a unit shaped like a part (a bullet in that bullet) is a part too.
  function isPart(I) {
    const m = scanUnit(I);
    if (!m.done || m.tooBig || owns(m)) return false;
    const J = itemAbove(I);
    return !!J && !(shapedLike(I, J) && itemLike(I));
  }

  // An item spread over neighbouring rows (a title row, then a row with its date link), repeated
  // in a regular pattern: the title row takes the link of the row after it, but only when that
  // link carries the title row's item number, so a row can never take another item's link.
  function rowPair(U, say) {
    const num = (idOf(U).match(/\d{2,}/) || [])[0];
    if (!num || !idItem(U)) return null;
    const S = U.nextElementSibling;
    if (!S || similar(S, U)) return null;
    let regular = false;
    let s = S.nextElementSibling;
    for (let i = 0; s && i < 4 && !regular; i++, s = s.nextElementSibling) {
      if (similar(s, U)) { const t = s.nextElementSibling; regular = !!t && similar(t, S); }
    }
    if (!regular) {
      let p = U.previousElementSibling;
      for (let i = 0; p && i < 4 && !regular; i++, p = p.previousElementSibling) {
        if (similar(p, U)) { const t = p.nextElementSibling; regular = !!t && similar(t, S); }
      }
    }
    if (!regular) return null;
    const first = firstBlockIn(S);
    if (!first) return null;
    const r = resolve(first, null, S);
    if (r.pending) return r;
    if (!r.link || r.kind === 'id') return null;
    const re = new RegExp('(^|\\D)' + num + '(\\D|$)');
    if (!re.test(r.link)) { if (say) say('the next row\'s link does not carry this row\'s number'); return null; }
    if (say) say('item spread over two rows: ' + r.link);
    return r;
  }
  function firstBlockIn(S) {
    const w = document.createTreeWalker(S, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 200; n = w.nextNode(), k++) {
      if (!NONBLANK.test(n.data)) continue;
      const B = boxAncestor(n);
      if (B && flatContains(S, B)) return B;
    }
    return null;
  }

  // The address of the link of el's first heading, or null.
  function headingHref(el) {
    const h = el.querySelector(HEADING_SEL);
    if (!h) return null;
    const a = h.closest('a[href]') || h.querySelector('a[href]');
    return a && el.contains(a) ? candidateHref(a) : null;
  }
  // Is there, near unit U (within the item around it), another unit of its shape that is headed by
  // a link too, or one with an item id of the same form?
  function headedKin(U) {
    // a unit that starts the item around it (holds its first words) is the head of that item: its
    // kin are the heads of the other items; any other unit looks only within its own item, and so
    // does a cell (its row answers for the item)
    const I = itemAbove(U);
    const top = I && (isCell(U) || !startsWith(U, I)) ? I : null;
    return idItem(U) || repeatedNear(U, (e) => similar(e, U) && !!headingHref(e), top);
  }
  function startsWith(U, I) {
    const w = document.createTreeWalker(I, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 64; n = w.nextNode(), k++) {
      if (WORDISH.test(n.data) && n.parentElement && shown(n.parentElement)) return U.contains(n);
    }
    return false;
  }
  // The same address heads another unit of the same shape nearby (the posts of one author): it
  // names a person or a group, not this unit.
  function sharedHeading(U, href) {
    return repeatedNear(U, (e) => similar(e, U) && headingHref(e) === href, null);
  }

  // A card: a link that wraps two or more blocks, is one of several of its kind (by its shape, or one
  // of several cards in the item around it) and shows what an item shows. It is an item that is one
  // link; its address is its own. A single card (a link preview in a post, a box with the last
  // reply) is not.
  function cardLink(a) {
    if (a.localName !== 'a' || !a.hasAttribute('href')) return null;
    const href = candidateHref(a);
    if (!href || !linkWrapsBlocks(a)) return null;
    const I = itemAbove(a);
    if (personSign(a, I)) return null;
    if (!repeatedNear(a, (e) => e.localName === 'a' && similar(e, a) && e.hasAttribute('href'), I) && !(I && severalCards(I))) return null;
    return itemContent(a) ? href : null;
  }
  // Does a card hold what an item shows: a heading, a time, or a line of running text? A link
  // around a number and a label (a count that opens a list, a tab) is a control, not an item.
  function itemContent(a) {
    if (a.querySelector(HEADING_SEL + ',time,[datetime]')) return true;
    const words = new Map();
    const w = document.createTreeWalker(a, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 200; n = w.nextNode(), k++) {
      if (!WORDISH.test(n.data) || !n.parentElement) continue;
      const b = blockOf(n.parentElement) || n.parentElement;
      const t = n.data.trim();
      if (readsAsTime(t)) return true;
      const c = (words.get(b) || 0) + (t.match(/\p{L}+/gu) || []).length;
      if (c >= SENTENCE_WORDS) return true;
      words.set(b, c);
    }
    return false;
  }
  const CARD_LOOK = 64;           // links looked at for a second card
  let cardsCache = new WeakMap();
  function severalCards(I) {
    let r = cardsCache.get(I);
    if (r !== undefined) return r;
    r = false;
    let n = 0, k = 0;
    for (const a of I.querySelectorAll('a[href]')) {
      if (++k > CARD_LOOK) break;
      if (candidateHref(a) && linkWrapsBlocks(a) && ++n >= 2) { r = true; break; }
    }
    cardsCache.set(I, r);
    return r;
  }
  // The link a unit sits in as its whole content (a card drawn as a link around an article).
  function linkAround(U) {
    const t = (U.textContent || '').trim();
    for (let p = flatParent(U), d = 0; p && p.nodeType === 1 && d < 4; p = flatParent(p), d++) {
      if (stopAt(p)) return null;
      if (p.localName === 'a' && p.hasAttribute('href')) return (p.textContent || '').trim() === t ? p : null;
      if (isUnit(p)) return null;
    }
    return null;
  }

  // A lone teaser: an element outside every item that begins with a link standing alone (a dated
  // link, or a heading link; labels for screen readers before it, as a media player has, do not
  // count) and has more text after it outside links (an excerpt, a date; a list of further links
  // is a menu) or holds heading and excerpt in that one link, all of whose links lead to that
  // address or below it (the only entry of a list, a page without landmarks). It is a unit; its
  // link is its own, also when it is the only one of its kind.
  const TEASER_SCAN = 300;        // text nodes and links looked at: a teaser is small
  const TEASER_NODES = 3000;      // all nodes looked at (a media player is many elements, little text)
  // Text drawn in a box of at most one pixel: a label for screen readers.
  const controlPart = (B) => B.nodeType === 1 && !!B.querySelector('button') && !B.querySelector('p') && B.localName !== 'p';
  function labelOnly(p) {
    const r = p.getBoundingClientRect();
    return r.width <= 1 || r.height <= 1;
  }
  function teaserUnit(el) {
    const ln = el.localName;
    if (TEXT_LEVEL.has(ln) || SKIP.has(ln) || !el.firstElementChild || hardStop(el) || isLandmark(el)) return false;
    let r = teaserCache.get(el);
    if (r !== undefined) return r;
    r = !itemAbove(el) && teaserOf(el);
    teaserCache.set(el, r);
    return r;
  }
  function teaserOf(el) {
    let lead = null, leadBlock = null, more = false;
    const links = [];
    const w = document.createTreeWalker(el, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let k = 0, all = 0;
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (++all > TEASER_NODES) return false;
      if (n.nodeType === 1) {
        if (n.localName === 'a' && n.hasAttribute('href')) { links.push(n); if (++k > TEASER_SCAN) return false; }
        continue;
      }
      if (++k > TEASER_SCAN) return false;
      if (!WORDISH.test(n.data)) continue;
      const p = n.parentElement;
      if (!p || SKIP.has(p.localName) || !shown(p)) continue;
      const b = blockOf(p) || p;
      if (!lead) {
        if (labelOnly(p)) continue;        // a label for screen readers is not what the teaser begins with
        const a = p.closest('a[href]');
        if (!a || !el.contains(a)) return false;
        const href = candidateHref(a);
        if (!href || personSign(a, el)) return false;
        if (linkKind(a) !== 'stamp' && !p.closest(HEADING_SEL) && !a.querySelector(HEADING_SEL)) return false;
        if (labelLink(b, el) !== href) return false;
        lead = href; leadBlock = b;
        // a link that holds a heading and the text below it is the teaser's lead and its text
        if (a.querySelector(HEADING_SEL) && linkWrapsBlocks(a)) more = true;
      } else if (b !== leadBlock && !p.closest('a[href]')) more = true;
    }
    if (!lead || !more) return false;
    for (const a of links) {
      const h = candidateHref(a);
      if (h && h !== lead && !atOrBelow(h, lead)) return false;
    }
    return true;
  }

  // A layout part: a unit only because it is one of several siblings of the same shape (the rows
  // of a post's layout), not an item by markup, id, name, quote, section or likeness to the item
  // around it.
  function layoutPart(N, I) {
    return itemLike(N) && !semanticItem(N) && !idItem(N) && N.localName.indexOf('-') < 0 && !tokenItem(N)
      && !EMBEDDED.has(N.localName) && !titledSection(N) && !replyOf(N) && !shapedLike(N, I);
  }
  // The stamp or word of item I that sits in a layout part of I: when I owns no candidate itself and
  // its layout parts offer exactly one dated link or permalink address (one that speaks for B), that
  // address is I's. Items of their own inside I (entries, quotes, replies) are not looked into.
  // The look is kept per item (all addresses its layout parts offer; dropped when anything below
  // the item changes) and done in steps of LIFT_STEP nodes: every block of a large item asks for
  // it, and one look over a large item is longer than a task may be.
  const LIFT_SCAN = 3000;         // nodes looked at below an item for its layout parts
  const LIFT_STEP = 300;          // nodes per call; the next call goes on where this one stopped
  let liftMemo = new WeakMap();
  function liftedLink(I, B) {
    let L = liftMemo.get(I);
    if (!L) { L = { stack: [flatChildren(I)], idx: [0], n: 0, over: false, stamp: new Set(), word: new Set() }; liftMemo.set(I, L); }
    if (L.stack) {
      const { stack, idx } = L;
      let step = 0;
      while (stack.length) {
        const top = stack.length - 1;
        if (idx[top] >= stack[top].length) { stack.pop(); idx.pop(); continue; }
        if (++step > LIFT_STEP) return PENDING;
        const N = stack[top][idx[top]++];
        if (N.nodeType !== 1 || SKIP.has(N.localName)) continue;
        if (++L.n > LIFT_SCAN) { L.over = true; break; }
        if (isUnit(N) && !isWrapper(N)) {
          if (!layoutPart(N, I)) continue;
          const m = scanUnit(N);
          if (!m.done) { idx[top]--; L.n--; return PENDING; }
          for (const k of ['stamp', 'word']) for (const h of m[k].keys()) L[k].add(h);
        }
        stack.push(flatChildren(N)); idx.push(0);
      }
      L.stack = L.idx = null;
    }
    if (L.over) return null;
    for (const k of ['stamp', 'word']) {
      let one = null, more = false;
      for (const h of L[k]) if (speaksFor(h, B)) { if (one) { more = true; break; } one = h; }
      if (more) return null;
      if (one) return { link: one, kind: k };
    }
    return null;
  }

  // An item that is a row of cells whose candidates the cells own: the row's title is the title of
  // its first cell with text, when that cell has one (a forum's name and description in a board
  // index); the other cells of the row (counts, labels) take it.
  function rowTitle(R) {
    // the link of the row's first heading in the order of the page
    const hs = R.querySelectorAll(HEADING_SEL);
    for (let i = 0; i < hs.length && i < 8; i++) {
      const h = hs[i];
      if (!headingShown(h)) continue;
      const a = h.closest('a[href]') || h.querySelector('a[href]');
      const href = a && R.contains(a) && linkShown(a) ? candidateHref(a) : null;
      if (href && !pathAbove(href, pageNoHash) && !intoThisPage(href) && !personSign(a, R)) return href;
      break;
    }
    for (const c of flatChildren(R)) {
      if (c.nodeType !== 1 || !isCell(c) || !hasSomeText(c, 16)) continue;
      const m = scanUnit(c);
      if (!m.done) return PENDING;
      return m.title && !pathAbove(m.title, pageNoHash) ? m.title : null;
    }
    return null;
  }
  // Is the item I (for a cell: the row it is a cell of) clearly one item: running text of its own
  // after its heading, a dated link or permalink that lies below its title, or such a link and no
  // title at all (the item is then answered by that link, which covers all of its parts)? For a
  // row the cells' candidates count (each cell owns its own links).
  function clearlyOne(I) {
    if (isCell(I)) { const R = itemAbove(I); if (R && isRow(R)) I = R; }
    const units = isRow(I) ? flatChildren(I).filter((c) => c.nodeType === 1 && isCell(c)) : [I];
    let title = null;
    const dated = [];
    for (const U of units) {
      const m = scanUnit(U);
      if (!m.done) return PENDING;
      if (m.tooBig) return false;
      if (hasOwnRunText(U, m)) return true;
      if (!title && m.title) title = m.title;
      for (const k of ['stamp', 'word']) for (const h of m[k].keys()) dated.push(h);
    }
    return title ? dated.some((a) => atOrBelow(a, title)) : dated.length > 0;
  }
  // Outside every item: is list entry E a label of running text around it (the tags under a post
  // the page does not mark as an item)? Going up from E, the first element that has running text of
  // its own (RUN_CHARS outside links, list entries and headings) makes it one; an element with a
  // heading but no such text (a titled group of links) or the page level makes it an entry of its
  // own.
  const AROUND_LEVELS = 8;
  function labelOfText(E) {
    for (let A = flatParent(E), d = 0; A && A.nodeType === 1 && d < AROUND_LEVELS; A = flatParent(A), d++) {
      if (stopAt(A) || hardStop(A) || isLandmark(A)) return false;
      let r = aroundCache.get(A);
      if (r === undefined) { r = runTextIn(A); aroundCache.set(A, r); }
      if (r) return true;
      if (A.querySelector(HEADING_SEL)) return false;
    }
    return false;
  }
  function runTextIn(A) {
    let chars = 0;
    const w = document.createTreeWalker(A, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < RUN_SCAN; n = w.nextNode(), k++) {
      if (!WORDISH.test(n.data)) continue;
      const p = n.parentElement;
      if (!p || SKIP.has(p.localName)) continue;
      let skip = false;
      for (let e = p; e && e !== A && !skip; e = e.parentElement) skip = isControl(e) || isListEntry(e) || isHeading(e);
      if (skip || !shown(p)) continue;
      chars += n.data.replace(/\s+/g, ' ').trim().length;
      if (chars >= RUN_CHARS) return true;
    }
    return false;
  }
  // A row of cells that names nothing (no cell offers a title or card or starts with a link to a
  // place; the first cell may name a person, the author of a post drawn as a row) whose cells offer
  // exactly one dated link or one permalink address that speaks for B: that address is the row's
  // own. A row that names something (a forum by its name) keeps a dated link in the cell it stands
  // in (the last reply).
  function namesByFirstLine(c) {
    const w = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(), k = 0; n && k < 64; n = w.nextNode(), k++) {
      if (!WORDISH.test(n.data) || !n.parentElement || !shown(n.parentElement)) continue;
      const a = n.parentElement.closest('a[href]');
      return !!a && c.contains(a) && !!candidateHref(a) && !linkKind(a);
    }
    return false;
  }
  function rowStamp(R, B) {
    const found = { stamp: new Set(), word: new Set() };
    for (const c of flatChildren(R)) {
      if (c.nodeType !== 1 || !isCell(c)) continue;
      const m = scanUnit(c);
      if (!m.done) return PENDING;
      if (m.tooBig || m.title || m.card || namesByFirstLine(c)) return null;
      for (const k of ['stamp', 'word']) for (const h of m[k].keys()) if (speaksFor(h, B)) found[k].add(h);
    }
    for (const k of ['stamp', 'word']) {
      if (found[k].size === 1) return { link: [...found[k]][0], kind: k };
      if (found[k].size > 1) return null;
    }
    return null;
  }
  // A unit whose children are two or more items (the wrapper of all posts) is a container, never
  // an item of its own.
  function containerOfItems(el) {
    // the boxes of a row drawn by markup are its cells, parts of it, not items it holds
    const row = rowByMarkup(el);
    let n = 0;
    for (const c of flatChildren(el)) {
      if (c.nodeType !== 1) continue;
      if (row && !CELL_TAGS.has(c.localName) && !CELL_ROLES.has(c.getAttribute('role') || '')) { if (cardLink(c) && ++n >= 2) return true; continue; }
      if ((itemLike(c) || cardLink(c)) && ++n >= 2) return true;
    }
    return false;
  }
  // Is el one of a run of siblings of its tag of which some hold nothing but one link (the entries
  // of a menu, one of them a heading over a sub-menu)? Their ids number menu entries, not items.
  function amongLinkEntries(el) {
    for (const dir of ['previousElementSibling', 'nextElementSibling']) {
      for (let s = el[dir], i = 0; s && i < REPEAT_WINDOW; s = s[dir], i++) {
        if (s.localName === el.localName && (isWrapper(s) || linkOnlyEntry(s)) && s.querySelector('a[href]')) return true;
      }
    }
    return false;
  }
  // Does entry el head a sub-menu: it holds a list of its own whose entries are mostly one link
  // each, or it begins with a control that opens a pop-up or folds out (aria-haspopup,
  // aria-expanded) and holds a list? Replies nested in a comment are not entries of one link, and
  // a comment begins with its author, not with a control.
  const SUBMENU_LOOK = 24;
  function headsSubMenu(el) {
    if (!isListEntry(el)) return false;
    const L = el.querySelector('ul,ol,[role="menu"],[role="list"]');
    if (!L) return false;
    const t = el.querySelector('[aria-haspopup],[aria-expanded]');
    if (t && isControl(t) && !L.contains(t) && startsWith(t, el)) return true;
    let n = 0, one = 0;
    for (const c of L.children) {
      if (++n > SUBMENU_LOOK) break;
      if ((isWrapper(c) || linkOnlyEntry(c)) && c.querySelector('a[href]')) one++;
    }
    return one >= 2 && one * 2 >= Math.min(n, SUBMENU_LOOK);
  }
  // The id answer for unit el where the walk ends: only the block's own item, an item by its markup
  // (an article, an entry, a row) carrying an item id itself, not a container; never when the
  // block sits in a part that is an item of its own (a repeated part, or a unit with an item id of
  // its own, such as a reply inside a comment): the id of the unit around it names another item.
  function idAnswer(el, ownId, sub, say) {
    if (ownId || sub || !markupItem(el) || !idItem(el) || !/^https?:/.test(location.protocol)) return null;
    if (containerOfItems(el)) { if (say) say(el, 'holds several items: no id'); return null; }
    if (amongLinkEntries(el)) { if (say) say(el, 'an entry among entries that are one link each (a menu): no id'); return null; }
    if (headsSubMenu(el)) { if (say) say(el, 'an entry that heads a list of entries that are one link each (a sub-menu): no id'); return null; }
    if (linkOnlyEntry(el)) {
      const I = itemAbove(el);
      if (I && markupItem(I) && linkOnlyEntry(I)) { if (say) say(el, 'an entry of links only in an entry of links only (a table of contents): no id'); return null; }
    }
    if (say) say(el, 'its id');
    return { link: pageNoHash + '#' + idOf(el), kind: 'id' };
  }

  // Units a block's walk went through: a change in any of them may change the block's link.
  // Blocks that left the page are let go: a unit's set is cleared of them whenever it has doubled
  // since the last time.
  let walkedBy = new WeakMap();
  function note(U, B) {
    let s = walkedBy.get(U);
    if (!s) { s = new Set(); s.limit = 16; walkedBy.set(U, s); }
    s.add(B);
    if (s.size >= s.limit) {
      for (const x of s) if (!x.isConnected) s.delete(x);
      s.limit = Math.max(16, 2 * s.size);
    }
  }

  // A part of a control the page draws itself (the options of a suggestion list, the entries of
  // a menu, the tabs of a tab bar): no item, so never an id.
  const WIDGET_ROLES = new Set(['option', 'listbox', 'menu', 'menubar', 'menuitem', 'menuitemcheckbox',
    'menuitemradio', 'tab', 'tablist', 'tree', 'treeitem', 'combobox']);
  function widgetPart(el) {
    for (let e = el, d = 0; e && e.nodeType === 1 && d < 8; e = flatParent(e), d++) {
      if (WIDGET_ROLES.has((e.getAttribute('role') || '').trim().toLowerCase())) return true;
    }
    return false;
  }
  // The own link of block B: walk up from the block to the first unit that owns candidates or is
  // an item of its own. `limit`: do not walk past this element (used for the row after a title row).
  function resolve(B, trace, limit) {
    const say = trace ? (el, m) => trace.push(`${el.localName}${idOf(el) ? '#' + idOf(el) : ''}${el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.') : ''}: ${m}`) : null;
    let sub = null;     // the outermost repeated part passed on the way up (an item of its own)
    let subKind = null; // 'control' (one link or button) or 'blocks' (see itemOfItsOwn)
    let ownId = false;  // a unit passed on the way carries an item id of its own (see idAnswer)
    let cellPart = false; // the walk came through a cell that owns nothing (see rowTitle)
    let lastId = null;  // the innermost item by markup with an item id the walk passed (see lastResort)
    let innerId = null; // an element with an item id the walk passed before lastId
    const passed = [];  // the parts that are items of their own the walk passed
    // The walk found no link: the id of the block's innermost item by markup that carries an item
    // id, unless the block sits in an item of its own inside it (a reply in a comment: one of
    // several alike there); a wrapper inside the item, the only one of its kind, does not count.
    const lastResort = () => {
      if (limit || !lastId) return NO_LINK;
      // an element with an item id of another number on the way: the block sits in an item
      // nested in lastId (a reply in a comment); a wrapper of lastId carries its number
      if (innerId && innerId !== lastId && lastId.contains(innerId)) {
        const own = idOf(lastId).match(/\d+/g) || [];
        if (!(idOf(innerId).match(/\d+/g) || []).some((x) => own.indexOf(x) >= 0)) return NO_LINK;
      }
      for (const s of passed) {
        if (s === lastId || !lastId.contains(s)) continue;
        if (repeatedNear(s, (e) => similar(e, s), lastId)) return NO_LINK;
      }
      if (say) say(lastId, 'the walk found no link: the id of the item by markup the block sits in');
      return { link: pageNoHash + '#' + idOf(lastId), kind: 'id' };
    };
    for (let el = B, d = 0; el && el.nodeType === 1 && d < 100; el = flatParent(el), d++) {
      if (stopAt(el)) { if (say) say(el, 'stop: page level'); return lastResort(); }
      if (!lastId && !limit && markupItem(el) && idItem(el) && /^https?:/.test(location.protocol)
        && !containerOfItems(el) && !amongLinkEntries(el) && !headsSubMenu(el) && !widgetPart(el)) lastId = el;
      else if (!lastId && !innerId && !limit && idOf(el) && /\d/.test(idOf(el)) && idItem(el)) innerId = el;
      if (el.localName === 'a' && !limit) {
        const c = cardLink(el);
        if (c) {
          if (say) say(el, 'a card, one of several or outside every item: its own address');
          return { link: c, kind: 'card' };
        }
      }
      if (!limit && !sub && idOf(el) && !itemLike(el)) {
        // an element named by an id that starts with a heading linking to that id (a lone post)
        const hs = headSelf(el);
        if (hs) { if (say) say(el, `its heading links to it -> ${hs.link} [${hs.kind}]`); return hs; }
      }
      const teaser = !isUnit(el) && !limit && teaserUnit(el);
      if (!isUnit(el) && !teaser) {
        if (!sub && !limit && el !== B && plainEntry(el)) {
          sub = el; subKind = itemOfItsOwn(el) || 'control'; passed.push(el);
          if (say) say(el, 'one of several alike entries that open with links of their own: an item of its own');
        }
        if (el === limit) break;
        continue;
      }
      if (isEntry(el) && isWrapper(el) && wrapsBlock(el, B)) {
        // a list entry or cell that holds nothing but one link owns nothing for the unit around it:
        // a stamp, word or title in it belongs to that unit. The entry itself, when one of several,
        // is an item of its own below that unit; a list entry whose whole text is one link is a
        // card for its own text (a tag, a category, a menu entry): the link is its own, unless it
        // names a person.
        const I = itemAbove(el);
        if (!limit && isListEntry(el)) {
          // ... in an item that is clearly one (running text, or a dated link agreeing with its
          // title), the entry is a label of that item (a tag, its category) and takes its link
          const a = el.querySelector('a[href]');
          const h = a && candidateHref(a);
          if (h && !personSign(a, I)) {
            const one = I ? clearlyOne(I) : labelOfText(el);
            if (one === PENDING) return PENDING;
            if (!one) { if (say) say(el, `a list entry that is one link: its own address${I ? ' (the item around it, ' + I.localName + '.' + String(I.className).slice(0, 40) + ', is not clearly one)' : ''}`); return { link: h, kind: 'card' }; }
            if (say) say(el, I ? 'a list entry that is one link, a label of an item that is clearly one' : 'a list entry that is one link, a label of the running text around it');
          }
        }
        if (I && !isCell(el) && (isListEntry(el) || repeatedUnit(el, I))) { sub = el; subKind = 'control'; passed.push(el); }
        if (el === limit) break;
        continue;
      }
      if (!limit) note(el, B);
      const m = scanUnit(el);
      if (!m.done) return PENDING;
      if (m.tooBig) { if (say) say(el, 'unit too large to be an item'); return NO_LINK; }
      if (!limit && !sub && itemLike(el)) {
        // a link that leads to the unit itself is its own, whatever else it holds
        const sl = selfLink(el, m);
        if (sl) { if (say) say(el, `its self link -> ${sl.link} [${sl.kind}]`); return sl; }
      }
      let turnedDown = false;
      if (owns(m)) {
        if (say) say(el, `${teaser ? 'a lone teaser; ' : ''}owns stamp=${m.stamp.size} word=${m.word.size} title=${m.title ? 1 : 0} card=${m.card ? 1 : 0}${m.person ? ' (person: ' + m.person + ')' : ''}`);
        const r = choose(el, m, B, sub, say ? (x) => say(el, x) : null, subKind);
        if (r !== TURNED_DOWN && r !== NOT_FOR_BLOCK && r.kind === 'stamp' && r.link && !r.sub) {
          // a thread: the first post's dated link is not for the items below it nor for what
          // stands beside both
          const box = stampBox(el, r.link, m.stamp.get(r.link));
          if (box && !box.some((x) => flatContains(x, B))) {
            if (say) say(el, `-> its dated link ${r.link} is the first post's (${box.map((x) => x.localName).join(',')}); the unit also holds items with dated links of their own: no own link`);
            return NO_LINK;
          }
        }
        if (r !== TURNED_DOWN && r !== NOT_FOR_BLOCK) {
          if (say) say(el, '-> ' + (r.link || 'no own link') + (r.kind ? ' [' + r.kind + ']' : ''));
          return r.sub ? NO_LINK : r;
        }
        turnedDown = true;
      } else if (say && m.person) say(el, 'its title or card names a person: ' + m.person);
      const what = turnedDown ? 'its candidates were turned down' : 'owns nothing' + (say ? ` (links ${m.links.length}, candidates ${m.cands.length}, parts ${m.subs.length}, first heading ${m.firstHeading ? m.firstHeading.localName : 'none'}: ${m.cands.slice(0, 8).map((c) => `"${linkText(c.a).slice(0, 24)}" ${linkKind(c.a)}${linkKind(c.a) === null ? ' ' + JSON.stringify(textAround(c.a)) : ''}`).join('; ')})` : '');
      if (!turnedDown && !limit && itemLike(el) && !isCell(el) && repeatedNear(el, (e) => similar(e, el), null)) {
        // an item of a list (one of several of its shape) may have its dated link in a layout part
        // of it (a header row); a permalink word only when the item is one by markup or id
        let lf = liftedLink(el, B);
        if (lf === PENDING) return PENDING;
        if (lf && lf.kind !== 'stamp' && !semanticItem(el) && !idItem(el)) lf = null;
        if (lf) { if (say) say(el, `${what} itself; the ${lf.kind} ${lf.link} in a layout part of it is its own`); return lf; }
      }
      if (!turnedDown && !limit) {
        // a unit drawn inside a link that is its whole content: the link is its card
        const L = linkAround(el);
        const h = L && candidateHref(L);
        if (h && !personSign(L, itemAbove(L))) { if (say) say(el, what + '; the link around it is its card'); return { link: h, kind: 'card' }; }
      }
      const I = itemAbove(el);
      if (I) {
        if (shapedLike(el, I) && itemLike(el) && !isPart(I)) {
          if (say) say(el, what + ' and is shaped like the item around it: no own link');
          return idAnswer(el, ownId, sub, say) || NO_LINK;
        }
        if (!turnedDown && !limit && !sub && !isCell(el) && (isListEntry(el) || similarSibling(el)) && amongLinkedEntries(el)) {
          // an entry whose other entries own links of their own takes no link from above
          const h = entryStamp(el);
          if (say) say(el, `${what}; one of entries that own links of their own: ${h ? 'its dated link ' + h : 'no own link'}`);
          return h ? { link: h, kind: 'stamp' } : NO_LINK;
        }
        if (!isCell(el) && itemLike(el) && (isListEntry(el) || repeatedUnit(el, I) || stampedSibling(el))) {
          const k = itemOfItsOwn(el);
          if (k) { sub = el; subKind = k; passed.push(el); }
        } else if (!sub && plainEntry(el)) { sub = el; subKind = itemOfItsOwn(el) || 'control'; passed.push(el); }
        if (idOf(el) && idItem(el)) ownId = true;
        if (isCell(el)) cellPart = true;
        if (say) say(el, what + ': a part of the item around it');
        if (el === limit) break;
        continue;
      }
      if (limit) break;
      if (cellPart && isRow(el) && !turnedDown && !sub) {
        const t = rowTitle(el);
        if (t === PENDING) return PENDING;
        if (t) { if (say) say(el, 'a row whose title (its first heading) is ' + t); return { link: t, kind: 'title' }; }
        const st = rowStamp(el, B);
        if (st === PENDING) return PENDING;
        if (st) { if (say) say(el, `a row that names nothing; the ${st.kind} ${st.link} of one of its cells is its own`); return st; }
      }
      const rp = !turnedDown && itemLike(el) ? rowPair(el, say ? (x) => say(el, x) : null) : null;
      if (rp) return rp;
      const id = idAnswer(el, ownId, sub, say);
      if (id) return id;
      if (say) say(el, what + ' and no item is around it: no own link');
      return lastResort();
    }
    if (say && !limit) say(B, 'outside every unit: no own link');
    return lastResort();
  }

  // ------------------------------------------------------------------ the record
  function hashText(str) {          // cyrb53: 53 bits as 14 hex digits
    let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
    for (let i = 0; i < str.length; i++) {
      const ch = str.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    return (4294967296 * (2097151 & h2) + (h1 >>> 0)).toString(16).padStart(14, '0');
  }

  // Sortable order keys: base-36 strings; blocks found in document order count up, blocks that
  // appear later take a key between their recorded neighbours; continuation records of a long
  // text follow their first record.
  const DIG = '0123456789abcdefghijklmnopqrstuvwxyz';
  function between(a, b) {
    let out = '';
    for (let i = 0; ; i++) {
      const ca = i < a.length ? DIG.indexOf(a[i]) : 0;
      const cb = b !== null && i < b.length ? DIG.indexOf(b[i]) : 36;
      if (ca === cb) { out += DIG[ca]; continue; }
      const mid = (ca + cb) >> 1;
      if (mid > ca) return out + DIG[mid];
      out += DIG[ca];
      b = null;
    }
  }
  const nextKey = (max) => (max ? parseInt(max.slice(0, 6), 36) + 1 : 36 ** 5).toString(36).padStart(6, '0');
  // A feed that adds its items one by one at the top (or a log that adds them before a fixed last
  // line) puts each new block next to the one added just before. The middle of the gap would make
  // the keys grow by a character every five items; the key next to the neighbour that holds the
  // longer key (the one added last) leaves the rest of the gap for the items still to come, and
  // when a gap is used up the key grows by as much as the two neighbours differ in length, so that
  // the length grows with the logarithm of the number of items. Keys never end in "0" (nothing
  // would sort between "a" and "a0").
  function keyBelow(n, L) {         // the largest key of length L below n (L >= n.length), or null
    let s = n;
    for (let tries = 0; tries < 2; tries++) {
      let i = s.length - 1;
      while (i >= 0 && s[i] === '0') i--;
      if (i < 0) return null;
      s = s.slice(0, i) + DIG[DIG.indexOf(s[i]) - 1] + 'z'.repeat(Math.max(0, L - i - 1));
      if (s.length > L) s = s.slice(0, L);
      if (s[s.length - 1] !== '0') return s;
    }
    return null;
  }
  function keyAbove(p, L) {         // the smallest key of length L above p (L >= p.length), or null
    if (L > p.length) return p + '0'.repeat(L - p.length - 1) + '1';
    let i = p.length - 1;
    while (i >= 0 && p[i] === 'z') i--;
    if (i < 0) return null;
    const s = p.slice(0, i) + DIG[DIG.indexOf(p[i]) + 1];
    return s.length === L ? s : s + '0'.repeat(L - s.length - 1) + '1';
  }
  function keyBetween(p, n) {
    let k = keyBelow(n, n.length);
    if (k && k > p) return k;
    if (p) { k = keyAbove(p, p.length); if (k && k < n) return k; }
    k = n.length >= p.length ? keyBelow(n, n.length + Math.max(1, n.length - p.length))
      : keyAbove(p, p.length + Math.max(1, p.length - n.length));
    if (k && k > p && k < n) return k;
    return between(p, n);
  }

  let recs = new Map();               // record id -> record
  let byKey = new Map();              // hash|link|at -> record id
  let elRec = new WeakMap();          // element -> ids of the records it shows now (one per part)
  let elState = new WeakMap();        // element -> { x, y, scrolls, inputs, ticks } at its last commit
  let maxOrder = '';
  let recCounter = 0;
  const dirtyRecs = new Set();
  let curAt = noHash(location.href);  // the page address blocks are rendered under now
  const startedAt = Date.now();
  let scrolls = 0;                    // scroll events seen (any element)
  let inputs = 0;                     // clicks and keys seen

  const flatIndex = (list, n) => { for (let i = 0; i < list.length; i++) if (list[i] === n) return i; return -1; };
  // In a long list of siblings the flat-tree neighbours are found without copying the parent's
  // child list: where the flat tree is the DOM (the parent is a shadow root, or an element that
  // shows its own children: no shadow root, not a slot, not a closed <details>) the DOM siblings
  // are the flat ones.
  // (asked again and again for the same parent when a block's neighbours are looked for: kept for
  // the slice)
  function plainKids(el) {
    if (el.nodeType !== 1) return false;
    let r = kidsCache.get(el);
    if (r === undefined) { r = el.localName !== 'slot' && !(el.localName === 'details' && !el.open) && !rootOf(el); kidsCache.set(el, r); }
    return r;
  }
  function plainSiblings(n) {
    const p = n.parentNode;
    if (!p) return false;
    if (p.nodeType === 11) return !!p.host;
    return p.nodeType === 1 && !hostRoot.has(p) && plainKids(p);
  }
  function lastFlatChild(c) {
    if (plainKids(c)) return c.lastChild;
    const kids = flatChildren(c);
    return kids.length ? kids[kids.length - 1] : null;
  }
  function firstFlatChild(c) {
    if (plainKids(c)) return c.firstChild;
    const kids = flatChildren(c);
    return kids.length ? kids[0] : null;
  }
  function flatPrev(n) {
    let c;
    if (plainSiblings(n)) {
      c = n.previousSibling;
      if (!c) return flatParent(n);
    } else {
      const p = flatParent(n);
      if (!p) return null;
      const list = flatChildren(p);
      const i = flatIndex(list, n);
      if (i <= 0) return p;
      c = list[i - 1];
    }
    for (let d = 0; d < 60 && c.nodeType === 1; d++) {
      const last = lastFlatChild(c);
      if (!last) break;
      c = last;
    }
    return c;
  }
  function flatNext(n) {
    if (n.nodeType === 1) {
      const first = firstFlatChild(n);
      if (first) return first;
    }
    for (let c = n, d = 0; c && d < FLAT_DEPTH; c = flatParent(c), d++) {
      if (plainSiblings(c)) {
        if (c.nextSibling) return c.nextSibling;
        continue;
      }
      const p = flatParent(c);
      if (!p) return null;
      const list = flatChildren(p);
      const i = flatIndex(list, c);
      if (i >= 0 && i + 1 < list.length) return list[i + 1];
    }
    return null;
  }
  function neighbourOrder(B, forward) {
    let n = B;
    for (let steps = 0; steps < 300; steps++) {
      n = forward ? flatNext(n) : flatPrev(n);
      if (!n) return null;
      if (n.nodeType === 1 && n !== B) {
        const ids = elRec.get(n);
        const r = ids ? recs.get(ids[forward ? 0 : ids.length - 1]) : null;
        if (r) return r.order;
      }
    }
    return null;
  }
  function orderFor(B, inFirstPass) {
    let k;
    if (!inFirstPass) {
      const prev = neighbourOrder(B, false);
      const next = neighbourOrder(B, true);
      if (next !== null && (prev === null || prev < next)) k = keyBetween(prev || '', next);
    }
    if (!k) k = nextKey(maxOrder);
    if (k > maxOrder) maxOrder = k;
    return k;
  }
  const partOrder = (base, i) => base + i.toString(36).padStart(4, '0');

  const digitsMasked = (s) => s.replace(/\d+/g, '#');
  // (Brepper) A running clock moves by the seconds that went by: "2 days, 06:31:04" is "2 days, 06:31:02" two seconds later. So it
  // is told from a row that is used again even while somebody scrolls; a shop's countdowns left a record a second each.
  const RUNNING = /\b(\d{1,3}):([0-5]\d):([0-5]\d)(?![\d:])/;
  function ranOn(rec, text) {
    const a = RUNNING.exec(rec.text), b = RUNNING.exec(text);
    if (!a || !b || rec.text.replace(RUNNING, '') !== text.replace(RUNNING, '')) return false;
    const sec = (m) => (Number(m[1]) * 60 + Number(m[2])) * 60 + Number(m[3]);
    return Math.abs(Math.abs(sec(a) - sec(b)) - (Date.now() - rec.changedAt) / 1000) <= 2.4;
  }
  // the key of a record: of fixed size (a hash of its text's hash, its own link and its address)
  const keyFor = (hash, link, at) => hashText(hash + '|' + (link || '') + '|' + at);
  const keyOf = (r) => (r.key !== undefined ? r.key : keyFor(r.hash, r.link, r.at));
  function rekey(r, fn) {
    const old = keyOf(r);
    if (byKey.get(old) === r.id) byKey.delete(old);
    fn(r);
    const k = keyOf(r);
    if (!byKey.has(k)) byKey.set(k, r.id);
  }
  function placeOf(B) {
    const b = B.getBoundingClientRect();
    return { x: Math.round(b.left), y: Math.round(b.top) };
  }

  function newRecord(B, part, text, hash, link, kind, order, mark) {
    const id = key + '.' + (++recCounter);
    const rec = { id, text, hash, at: curAt, link, linkKind: link ? kind : null, seen: false, seenAt: null,
      loadedAt: Date.now(), changedAt: Date.now(), order, sent: false, el: new WeakRef(B), changing: false, sentAt: 0 };
    if (mark) rec.typed = mark;
    recs.set(id, rec);
    byKey.set(keyOf(rec), id);
    markDirty(rec);
    return rec;
  }

  // A short text in a cell of a table is told apart by its row and its column: "4,35 %" in five rows
  // is five values. (One record for all of them would leave the other rows without theirs, and every
  // column behind it would move up.) "" for everything else, and for the cell that names the row.
  const CELL = 'td,th,[role="cell"],[role="gridcell"]', ROW = 'tr,[role="row"]';
  function cellSpot(B, text) {
    if (text.length > 60 || !B.closest) return '';
    const cell = B.closest(CELL), row = cell && cell.parentElement && cell.parentElement.closest(ROW);
    if (!row || row.childElementCount > 60 || row.isContentEditable) return '';
    let n = -1, at = -1, name = '';
    for (const other of row.children) {
      n++;
      if (other === cell || other.contains(cell)) { at = n; if (name) break; continue; }
      if (at < 0 && !name && other.childElementCount < 30) name = other.textContent.trim().slice(0, 120);
    }
    return name && at > 0 ? `\n${at}\n${name}` : '';
  }

  // Commits what block B shows now. A text is never overwritten by another text: every distinct
  // text gets its own record, except growth (the new text starts with the old one) and tickers
  // (the same element, at the same place, changing only in its digits again and again with no
  // scrolling and no click or key in between).
  // mark (v2.7): 'copy' for a text that mode off would drop as a copy of typed text; a record that
  // stood before keeps what it was.
  function commit(B, parts, link, kind, inFirstPass, mark) {
    const ids = elRec.get(B) || [];
    const now = ids.slice();
    const st = elState.get(B);
    const place = parts.length === 1 && ids.length <= 1 ? placeOf(B) : null;
    let baseOrder = null;
    for (let i = 0; i < parts.length; i++) {
      const text = parts[i];
      const cur = ids[i] !== undefined ? recs.get(ids[i]) : null;
      if (cur && cur.text === text) {
        if (cur.link !== link && (!link || !cur.link)) {
          // the link was found later, or is no longer certain: never keep a link that is not
          rekey(cur, (r) => { r.link = link; r.linkKind = link ? kind : null; });
          markDirty(cur);
          continue;
        }
        if (cur.link === link) continue;
        // the same text with another item's link: a recycled row, a new record below
      }
      // (a crossed-out "49,99 €" is not the same text as the "49,99 €" of the next thing)
      const hash = hashText(text + (parts.length === 1 ? cellSpot(B, text) : '') + (struckIn(B, text).length ? '\nstruck' : ''));
      const same = byKey.get(keyFor(hash, link, curAt));
      if (same !== undefined && recs.has(same) && recs.get(same).text !== null) { now[i] = same; recs.get(same).el = new WeakRef(B); continue; }
      if (cur && cur.text !== null && cur.at === curAt && (cur.link === link || (!cur.link && link))) {
        if (text.startsWith(cur.text)) {                         // growth: a streaming text
          rekey(cur, (r) => { r.text = text; r.hash = hash; r.link = link; r.linkKind = link ? kind : null; r.changedAt = Date.now(); if (mark) r.typed = mark; else if (r.typed) delete r.typed; });
          markDirty(cur, true);
          continue;
        }
        if (i === 0 && st && ((place && digitsMasked(cur.text) === digitsMasked(text)
            && st.scrolls === scrolls && st.inputs === inputs && st.x === place.x && st.y === place.y) || ranOn(cur, text))) {
          if (st.ticks >= 1) {                                   // a ticker: the same record follows it
            rekey(cur, (r) => { r.text = text; r.hash = hash; r.changedAt = Date.now(); if (mark) r.typed = mark; else if (r.typed) delete r.typed; });
            markDirty(cur, true);
            st.ticks++;
            // the ticker's earlier value need not be kept: dropped while it is still unsent
            const first = st.prevId ? recs.get(st.prevId) : null;
            if (first && !first.sent && first.el && first.el.deref() === B) dropRecord(first);
            st.prevId = null;
            continue;
          }
        }
      }
      if (baseOrder === null) {
        const first = ids[0] !== undefined ? recs.get(ids[0]) : null;
        baseOrder = i === 0 || !first ? orderFor(B, inFirstPass) : first.order;
      }
      const rec = newRecord(B, i, text, hash, link, kind, i === 0 ? baseOrder : partOrder(baseOrder, i), mark);
      // a first digits-only change at the same place may be the start of a ticker
      if (i === 0 && cur && cur.text !== null && st && ((place && digitsMasked(cur.text) === digitsMasked(text)
          && st.scrolls === scrolls && st.inputs === inputs && st.x === place.x && st.y === place.y) || ranOn(cur, text))) { st.ticks = 1; st.prevId = cur.id; }
      else if (i === 0 && st) { st.ticks = 0; st.prevId = null; }
      now[i] = rec.id;
    }
    now.length = parts.length;
    elRec.set(B, now);
    if (place) {
      const s = st || { ticks: 0 };
      s.x = place.x; s.y = place.y; s.scrolls = scrolls; s.inputs = inputs;
      if (!st) elState.set(B, s);
    }
    watchSeen(B);
  }

  // ------------------------------------------------------------------ seen
  let seenIO = null;
  const inViewHidden = new Set();   // unseen blocks in view while the tab is hidden
  function watchSeen(B) {
    if (!seenIO) return;
    const ids = elRec.get(B);
    if (!ids || !ids.some((id) => { const r = recs.get(id); return r && !r.seen; })) return;
    seenIO.observe(B);
  }
  function markSeen(B, now) {
    const ids = elRec.get(B);
    if (!ids) return;
    for (const id of ids) {
      const r = recs.get(id);
      if (r && !r.seen) { r.seen = true; r.seenAt = now; markDirty(r); }
    }
  }
  const onSeen = timed(function seen(entries) {
    if (taskBusy() || lateJobs.length) { later(seenNow, entries); return; }
    seenNow(entries);
  }, 'seen');
  function seenNow(entries) {
    const now = Date.now();
    const visible = document.visibilityState === 'visible';
    for (const e of entries) {
      if (!e.isIntersecting) { inViewHidden.delete(e.target); continue; }
      if (visible) { markSeen(e.target, now); seenIO.unobserve(e.target); inViewHidden.delete(e.target); }
      else inViewHidden.add(e.target);
    }
    scheduleFlush();
  }

  // ------------------------------------------------------------------ hidden text
  // Blocks holding text that is not rendered (yet) are kept with the parts that hide it. They are
  // checked again (only those parts) when something changes around them, when they come into
  // view, on interactions, and by a slow sweep.
  const pool = new Map();           // block -> elements whose text is hidden (the block itself when wholly hidden)
  const poolInView = new Set();
  let revealIO = null;
  function toPool(B, parts) {
    if (!pool.has(B) && revealIO) revealIO.observe(B);
    pool.set(B, parts);
  }
  function fromPool(B) {
    if (!pool.delete(B)) return;
    poolInView.delete(B);
    if (revealIO) revealIO.unobserve(B);
  }
  function poolChanged(B) {
    const parts = pool.get(B);
    if (!parts) return false;
    for (const p of parts) {
      if (!p.isConnected) return true;
      if (p.checkVisibility(SHOWN_OPTS)) return true;
    }
    return false;
  }
  const onReveal = timed(function reveal(entries) {
    if (taskBusy() || lateJobs.length) { later(revealNow, entries); return; }
    revealNow(entries);
  }, 'reveal');
  function revealNow(entries) {
    newSlice();
    const t0 = performance.now();
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i];
      if (e.isIntersecting) { poolInView.add(e.target); if (poolChanged(e.target)) queueBlock(e.target); }
      else poolInView.delete(e.target);
      if ((i & 15) === 15 && i + 1 < entries.length && performance.now() - t0 > SLICE_SHARE) { later(revealNow, entries.slice(i + 1)); break; }
    }
    if (blockQueue.size) { if (taskBusy() || fieldsDirty) schedulePump(); else pump(4); }
  }

  // Pool members under elements whose class, style or similar changed: the only ones that can
  // have been revealed by those changes. Collected and checked at most every POOL_MS.
  const POOL_MS = 150;            // a revealed text shows up within a fraction of a second; checking more
                                  // often only repeats work while a page animates its classes
  const poolDirty = new Set();
  let poolTimer = 0;
  let poolScan = null;              // resumable full check (sweep)
  function poolTouch(el, withSiblings) {
    if (!pool.size) return;
    poolDirty.add(el);
    if (withSiblings && el.parentElement) poolDirty.add(el.parentElement);
    if (!poolTimer && !stopped) poolTimer = setTimeout(timed(poolCheck, 'hidden text'), POOL_MS);
  }
  // One check goes through the pool in slices and goes on where it stopped, so that it comes to an
  // end however large the pool is; elements touched meanwhile are checked by the next one.
  let poolPass = null;
  function poolCheck() {
    poolTimer = 0;
    if (paused || stopped) { poolDirty.clear(); poolPass = null; return; }
    newSlice();
    if (!poolPass) {
      if (!poolDirty.size) return;
      poolPass = { dirty: new Set(poolDirty), keys: [...pool.keys()], i: 0 };
      poolDirty.clear();
    }
    const P = poolPass;
    const deadline = performance.now() + 6;
    while (P.i < P.keys.length) {
      const B = P.keys[P.i++];
      if (!pool.has(B)) continue;
      if (!B.isConnected) { fromPool(B); continue; }
      let under = false;
      for (let p = B, d = 0; p && p.nodeType === 1 && d < 64; p = flatParent(p), d++) if (P.dirty.has(p)) { under = true; break; }
      if (under && poolChanged(B)) queueBlock(B);
      if ((P.i & 31) === 0 && performance.now() > deadline) break;
    }
    if (P.i >= P.keys.length) poolPass = null;
    if ((poolPass || poolDirty.size) && !poolTimer && !stopped) poolTimer = setTimeout(timed(poolCheck, 'hidden text'), POOL_MS);
    if (blockQueue.size) { if (restyled) schedulePump(); else pump(4); }
  }

  // ------------------------------------------------------------------ typed text and its copies
  // What the user types is never recorded, wherever the page shows it.
  // - Two kinds. Typed into a search field: judged by the copy test in this document (in every
  //   frame of the tab while this document is the tab's page). Typed anywhere else: belongs to the
  //   tab. The keys of what was typed go to the background, which keeps them for the tab (in the
  //   browser's memory only, never on disk, never sent) and judges every record of every frame of
  //   the tab against them, also in the documents opened in the tab within ten minutes after the
  //   typing. Besides the copy test, a block that holds such a typed value of four or more
  //   characters as words of its own is not recorded.
  // - The memory (keys only, see typed.js): every state of the line the caret is in, in fields of
  //   any size (in a long line or a large editor the text around the caret); everything one act
  //   brought in (a paste, a drop, a filled-in form, a dictated sentence), every line; the keys as
  //   a stream, whatever the field does with them; the whole value of every field typed into, and
  //   every line of it, when the typing stops; what a field or an editable element held at the
  //   start where the person could have typed it. Only the person's own events count: what the
  //   page makes up never fills the memory. A long text is taken in slices, and while that runs
  //   the document counts as typing; a memory that cannot keep what was typed stops the reading
  //   of the document (and the background that of the tab).
  // - Typing is the tab's: while the person types in any frame of the tab, every frame holds the
  //   blocks that appear or change; when the typing stops they are read again and judged, the
  //   others are not recorded.
  // - The copy test: a block is a copy when it is a part of a typed line, when a typed state of
  //   four characters or more makes up at least half of it, or when it holds a run of 20 typed
  //   characters; compared without case, white space, punctuation, markup signs and the shape of
  //   quotation marks.
  // - An editor behind a field the eye cannot read (tiny, off the screen, clipped, transparent):
  //   the box in which the answer to the keys is drawn is an editor as a whole, never read again.
  //   It is told by what changes right after the keys; it is never main, body or a box with more
  //   than half of the page's text (there the stream of keys alone protects).
  // - Typing zone: text that changes right after a key inside the editor the keys went to is typed
  //   text when the field's value cannot be read.
  const T = mitlesenTyped;
  const ZONE_MS = 300;              // "right after a key event": an editor redraws within a frame or two
  const ECHO_MS = 1000;             // an editor behind a hidden field draws the answer to a key within this
  const BURST_END_MS = 1000;        // a pause this long ends the typing
  const MEM_MAX = 1000000;          // keys the memory holds (some 300,000 characters typed)
  const LONG_LINE = 4000;           // a longer line is remembered around the caret
  const AROUND = 300;               // characters before and after the caret remembered there
  const SLICE_TEXT = 8192;          // characters of one long text taken into the memory at once
  // Four memories: what the person typed here outside search fields (it counts for the tab) and
  // into search fields (for this page only), and what fields held when the script started, of
  // either kind. What a field held at the start is judged by the narrower test (isCopyWhole), and
  // so is what was typed for blocks that stood here before the first key.
  const memOther = T.memory(MEM_MAX);
  const memSearch = T.memory(MEM_MAX);
  const memStart = T.memory(MEM_MAX);
  const memStartSearch = T.memory(MEM_MAX);
  const MEMS = { other: memOther, search: memSearch, start: memStart, startSearch: memStartSearch };
  const mem = { ever: false, firstKeyAt: 0, lastKeyAt: 0, tabKeyAt: 0 };
  const memOf = (kind) => MEMS[kind] || memOther;
  const OUTS = { other: T.delta(), search: T.delta(), start: T.delta(), startSearch: T.delta() };
  const outOf = (kind) => OUTS[kind] || OUTS.other;
  const outCount = () => OUTS.other.n + OUTS.search.n + OUTS.start.n + OUTS.startSearch.n;
  const memFull = () => memOther.full || memSearch.full || memStart.full || memStartSearch.full;
  const typing = { lastKeyAt: 0, field: null, zone: null, zoneAt: 0, fields: new WeakMap(), held: new Map(),
    typedHashes: new Set(), typedEls: new WeakSet(), releaseTimer: 0, noted: new WeakSet(), burst: new Set(),
    kinds: new WeakMap() };
  const editorZones = new Set();    // containers that draw the text of an editor with a hidden field
  const NOT_TEXT = /^(checkbox|radio|button|submit|reset|file|image|color|range|hidden|date|datetime-local|month|week|time)$/;
  // Every input the browser treats as a text field counts, whatever its type attribute says.
  function editableField(el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.localName === 'textarea') return el;
    if (el.localName === 'input') return NOT_TEXT.test(el.type) ? null : el;
    if (el.isContentEditable) return el;
    return null;
  }
  const secretField = (f) => f.localName === 'input' && (f.type === 'password' || /(^|\s)cc-/i.test(f.getAttribute('autocomplete') || '')
    || (readSecret && wasPassword.has(f)));
  function deepActive() {
    let a = document.activeElement;
    for (let i = 0; a && i < 32; i++) {
      const r = rootOf(a);
      if (!r || !r.activeElement) break;
      a = r.activeElement;
    }
    return a;
  }
  function fieldOfEvent(e) {
    const path = e.composedPath ? e.composedPath() : [];
    return editableField(path[0] || e.target) || editableField(deepActive());
  }
  // A search field: type search, role searchbox, inside a part with role search, or a name, id,
  // placeholder or label that reads search, Suche, query, find or filter, or is the letter q. A
  // field in doubt is not a search field.
  const SEARCH_WORDS = /search|suche|query|find|filter/i;
  function kindOf(f) {
    let k = typing.kinds.get(f);
    if (k) return k;
    k = 'other';
    try {
      const name = f.getAttribute('name') || '', id = f.getAttribute('id') || '';
      if ((f.localName === 'input' && f.type === 'search') || (f.getAttribute('role') || '').toLowerCase() === 'searchbox'
          || f.closest('[role="search" i],search') || /^q$/i.test(name) || /^q$/i.test(id)) k = 'search';
      else {
        let w = `${name} ${id} ${f.getAttribute('placeholder') || ''} ${f.getAttribute('aria-label') || ''}`;
        if (f.labels) for (const l of f.labels) w += ' ' + (l.textContent || '').slice(0, 80);
        if (SEARCH_WORDS.test(w)) k = 'search';
      }
    } catch (e) { k = 'other'; }
    typing.kinds.set(f, k);
    return k;
  }
  // The smallest container around the field that renders text besides the field.
  function zoneOf(f) {
    for (let p = flatParent(f), d = 0; p && p.nodeType === 1 && d < 40; p = flatParent(p), d++) {
      if (p.localName === 'html') return p;
      const w = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(), k = 0; n; n = w.nextNode(), k++) {
        if (k > 400) return p;
        if (!NONBLANK.test(n.data) || f.contains(n)) continue;
        const pe = n.parentElement;
        if (pe && (SKIP.has(pe.localName))) continue;
        return p;
      }
      const r = p.nodeType === 1 ? rootOf(p) : null;
      if (r && hasSomeText(r, 400)) return p;
    }
    return null;
  }
  // A field the person types into but cannot read: tiny, off the page, not shown, nearly
  // transparent, clipped away, or written in a transparent colour.
  const clearColour = (c) => typeof c === 'string' && (c === 'transparent' || /^rgba\([^)]*,\s*0(?:\.0+)?\)$/.test(c));
  function hiddenField(f) {
    const r = f.getBoundingClientRect();
    if (r.width <= 3 || r.height <= 3) return true;
    if (r.right + scrollX <= 0 || r.bottom + scrollY <= 0) return true;
    if (r.left + scrollX >= Math.max(document.documentElement.scrollWidth, innerWidth)) return true;
    if (!f.checkVisibility(SHOWN_OPTS)) return true;
    const st = getComputedStyle(f);
    if (parseFloat(st.opacity) < 0.05) return true;
    if (st.clip && st.clip !== 'auto') return true;
    return clearColour(st.color) || clearColour(st.webkitTextFillColor);
  }
  // The last key into a hidden field, and how many changes after it were looked at.
  const sink = { f: null, at: 0, looks: 0, hidden: false };
  let pageTextAt = -1e9;
  let pageTextLen = 0;
  function pageText() {
    const now = performance.now();
    if (now - pageTextAt > 1000) { pageTextLen = ((document.body || document.documentElement).textContent || '').length; pageTextAt = now; }
    return pageTextLen;
  }
  // The box that holds both the hidden field and something that changed right after a key to it:
  // the editor that draws the answer to the keys. Never main, body or a box with more than half of
  // the page's text.
  function echoBox(n) {
    const f = sink.f;
    if (!f || !f.isConnected || !n) return null;
    const up = new Set();
    for (let p = f, d = 0; p && d < 64; p = flatParent(p), d++) up.add(p);
    let A = n.nodeType === 1 ? n : flatParent(n);
    for (let d = 0; A && d < FLAT_DEPTH && !up.has(A); d++) A = flatParent(A);
    if (!A || A.nodeType !== 1 || A === f) return null;
    const ln = A.localName;
    if (ln === 'html' || ln === 'body' || ln === 'main' || (A.getAttribute('role') || '').toLowerCase() === 'main') return null;
    if (2 * (A.textContent || '').length > pageText()) return null;
    return A;
  }
  function lookForEcho(records) {
    if (!sink.f || performance.now() - sink.at > ECHO_MS) return;
    for (let i = 0; i < records.length && sink.looks < 8; i++) {
      const m = records[i];
      if (m.type === 'attributes') continue;
      sink.looks++;
      const Z = echoBox(m.target);
      if (Z && !editorZones.has(Z)) editorZone(Z);
    }
  }

  // The text of the line the caret is in: { key, text, near, cut }. In a line of more than
  // LONG_LINE characters (one long line, a large editor) only the text around the caret, before
  // and after it, wherever the caret stands (cut); near: the words close to the caret.
  const LINE_TAGS = new Set(['div', 'p', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'blockquote', 'section',
    'article', 'tr', 'td', 'th', 'dt', 'dd', 'figure', 'header', 'footer', 'figcaption']);
  function lineAt(f) {
    if (f.localName === 'input' || f.localName === 'textarea') {
      const v = f.value || '';
      let c = v.length;
      try { if (typeof f.selectionStart === 'number') c = f.selectionStart; } catch (e) { /* no caret */ }
      const s = v.lastIndexOf('\n', c - 1) + 1;
      let e = v.indexOf('\n', c);
      if (e < 0) e = v.length;
      const near = v.slice(Math.max(s, c - 200), Math.min(e, c + 200));
      if (e - s <= LONG_LINE) return { key: s, text: v.slice(s, e), near, cut: false };
      const from = Math.max(s, c - AROUND);
      return { key: s, text: v.slice(from, Math.min(e, c + AROUND)), near, cut: true, caret: c - from };
    }
    const root = f.getRootNode();
    const sel = root && root.getSelection ? root.getSelection() : getSelection();
    const n = sel && sel.anchorNode;
    if (!n || !f.contains(n)) {
      const t = (f.textContent || '').slice(0, LONG_LINE + 1);
      return { key: f, text: t.slice(0, LONG_LINE), near: t.slice(0, 400), cut: t.length > LONG_LINE };
    }
    let el = n.nodeType === 1 ? n : n.parentElement;
    for (let d = 0; el && el !== f && d < 32 && !LINE_TAGS.has(el.localName); d++) el = el.parentElement;
    if (!el || !f.contains(el)) el = f;
    const a = aroundCaret(el, n, sel.anchorOffset);
    const near = a.before.slice(-200) + a.after.slice(0, 200);
    if (a.whole) return { key: el, text: a.before + a.after, near, cut: false };
    const pre = a.before.slice(-AROUND);
    return { key: el, text: pre + a.after.slice(0, AROUND), near, cut: true, caret: pre.length };
  }
  // The text of line element L before and after the caret (node n, offset off), up to LONG_LINE
  // characters each way; whole: all of L, and no longer than LONG_LINE.
  function aroundCaret(L, n, off) {
    if (n.nodeType !== 3) {
      // a caret between elements: its place counted in characters from the start of L
      let pos = 0;
      try { const r = document.createRange(); r.setStart(L, 0); r.setEnd(n, off); pos = r.toString().length; } catch (e) { pos = 0; }
      const t = L.textContent || '';
      return { before: t.slice(Math.max(0, pos - LONG_LINE), pos), after: t.slice(pos, pos + LONG_LINE), whole: t.length <= LONG_LINE };
    }
    let before = n.data.slice(0, off), after = n.data.slice(off), whole = true;
    const w = document.createTreeWalker(L, NodeFilter.SHOW_TEXT);
    w.currentNode = n;
    for (let p = w.previousNode(); p; p = w.previousNode()) {
      if (before.length > LONG_LINE) { whole = false; break; }
      before = p.data + before;
    }
    w.currentNode = n;
    for (let p = w.nextNode(); p; p = w.nextNode()) {
      if (after.length > LONG_LINE) { whole = false; break; }
      after += p.data;
    }
    if (before.length + after.length > LONG_LINE) whole = false;
    return { before, after, whole };
  }

  // The keys as a stream: the characters keyed one after another, per field (or none), whatever
  // the field does with them. Enter, Tab and keys that move the caret start a new line.
  const NO_TYPE = new Set(['Shift', 'Control', 'Alt', 'AltGraph', 'Meta', 'CapsLock', 'NumLock', 'ScrollLock', 'Fn',
    'FnLock', 'Hyper', 'Super', 'Symbol', 'SymbolLock', 'OS', 'Dead', 'Process', 'Unidentified', 'Compose']);
  const stream = { f: null, kind: 'other', raw: '', c: '', st: null };
  function streamEnd() {
    if (stream.raw) T.addParts(memOf(stream.kind), T.words(stream.raw.slice(-400)), outOf(stream.kind));
    stream.raw = ''; stream.c = ''; stream.st = null;
  }
  // returns whether the key types (a modifier alone, or a key outside a field that types no
  // character, does not)
  function streamKey(e, f, kind) {
    const k = e.key;
    if (typeof k !== 'string' || NO_TYPE.has(k) || e.isComposing) return false;
    const single = [...k].length === 1;
    if (!f && (!single || e.ctrlKey || e.metaKey)) return false;
    if (stream.f !== f) { streamEnd(); stream.f = f; stream.kind = kind; }
    if (e.ctrlKey || e.metaKey) return true;                // a shortcut; a paste arrives as input
    if (k === 'Backspace') { stream.raw = stream.raw.slice(0, -1); stream.c = T.canon(stream.raw); return true; }
    if (!single) { streamEnd(); return true; }
    stream.raw += k;
    if (stream.raw.length > LONG_LINE) stream.raw = stream.raw.slice(-2 * AROUND);
    const was = stream.c.length;
    const cs = T.canonStarts(stream.raw);
    stream.c = cs.c; stream.st = cs.st;
    const m = memOf(kind), o = outOf(kind);
    T.addState(m, stream.c, stream.st, stream.c.length - 1, o);
    if (stream.c.length > was) T.addEnds(m, stream.c, stream.st, Math.min(was, stream.c.length - 1), stream.c.length, o, false);
    if (/[\s\p{P}\p{S}]/u.test(k)) T.addParts(m, T.words(stream.raw.slice(-400)), o);
    return true;
  }

  // Everything one act brought in (a paste, a drop, a dictated sentence, a form the browser
  // filled in): every line. A long text is taken in slices (memWork).
  const memJobs = [];
  // (v2.7) typed text recorded: the memory only marks copies; a text this long would fill it (and
  // building that many keys costs long tasks), so marking stops for the document at once
  const MARK_TEXT_MAX = 200000;
  function memText(text, kind) {
    if (!text || memOff) return;
    if (markTyped && text.length > MARK_TEXT_MAX) { stopMarking(); return; }
    if (kind === 'other' || kind === 'search') mem.ever = true;
    if (text.length <= SLICE_TEXT) { textKeys(text, kind, null); return; }
    memJobs.push({ text, kind, pos: 0, tailC: '', tailSt: new Uint8Array(0), tailW: [] });
    if (memJobs.length === 1) setTimeout(memWork, 0);
  }
  // every line of a text (job: one slice of a longer text, which goes on where the last ended)
  function textKeys(text, kind, job) {
    const m = memOf(kind), o = outOf(kind);
    const lines = text.split('\n');
    for (let i = 0; i < lines.length; i++) {
      const lead = job && i === 0;
      const cs = T.canonStarts(lines[i]);
      let c = cs.c, st = cs.st;
      if (lead && job.tailC) {
        c = job.tailC + cs.c;
        st = new Uint8Array(c.length);
        st.set(job.tailSt, 0);
        st.set(cs.st, job.tailC.length);
      }
      const ws = lead && job.tailW.length ? job.tailW.concat(cs.ws) : cs.ws;
      T.addState(m, c, st, 0, o);
      T.addParts(m, ws, o);
      if (!job) T.addValue(m, lines[i], o);
      if (job && i === lines.length - 1) {
        job.tailC = c.slice(-(T.RUN - 1));
        job.tailSt = st.slice(st.length - job.tailC.length);
        let n = 0, k = ws.length;
        while (k > 0 && n + ws[k - 1].length <= T.PART) n += ws[--k].length;
        job.tailW = ws.slice(k);
      }
    }
  }
  // (the function's own name is not the timed work: a slice that comes again schedules memWork)
  const memWork = timed(function memSlice() {
    const t0 = performance.now();
    let keyed = false;
    while (memJobs.length && performance.now() - t0 < SLICE_SHARE) {
      const j = memJobs[0];
      if (j.kind === 'other' || j.kind === 'search') keyed = true;
      let end = Math.min(j.text.length, j.pos + SLICE_TEXT);
      if (end < j.text.length) {
        const nl = j.text.lastIndexOf('\n', end);
        if (nl > j.pos) end = nl + 1;
        else { const sp = j.text.lastIndexOf(' ', end); if (sp > j.pos + SLICE_TEXT / 2) end = sp + 1; }
      }
      textKeys(j.text.slice(j.pos, end), j.kind, j);
      j.pos = end;
      if (j.pos >= j.text.length) memJobs.shift();
      if (startKind(j.kind) && startTooBig()) return;
    }
    if (keyed) mem.lastKeyAt = Date.now();   // a typed text still being taken in counts as typing
    if (memFullNow()) return;
    sendTyped();
    if (memJobs.length) setTimeout(memWork, 0);
    else { rejudgeUnsent(); scheduleRelease(); }
  }, 'typing');
  // A memory that cannot keep what the person typed: the document is not read further (and the
  // background reads no document of the tab within the ten minutes).
  function memFullNow() {
    if (memOff || !memFull()) return false;
    memJobs.length = 0;
    // (v2.7) typed text recorded: the document is read on, marking stops
    if (markTyped) { stopMarking(); return false; }
    sendTyped();
    if (started && !stopped && paused !== 'memory') pauseFor('memory');
    return true;
  }

  // What the person typed into field f by event e.
  function remember(e, f, kind) {
    if (memOff) return;
    const m = memOf(kind), o = outOf(kind);
    let ent = typing.fields.get(f);
    if (!ent) { ent = { key: null, c: '', read: false, before: null }; typing.fields.set(f, ent); }
    const plain = f.localName === 'input' || f.localName === 'textarea';
    if (e.type === 'beforeinput') {
      if (plain) {
        try { ent.before = { s: f.selectionStart, len: f.value.length }; } catch (err) { ent.before = null; }
      } else {
        const t = e.data || (e.dataTransfer ? e.dataTransfer.getData('text/plain') : '');
        if (t && t.length > 1) memText(t, kind);
      }
      return;
    }
    if (e.type === 'input' && plain) {
      // one act: what came in between the caret before and the caret after it
      const b = ent.before;
      ent.before = null;
      const it = e.inputType || '';
      let s1 = null;
      try { s1 = f.selectionStart; } catch (err) { s1 = null; }
      if (b && typeof b.s === 'number' && typeof s1 === 'number' && s1 - b.s > 1) memText(f.value.slice(b.s, s1), kind);
      else if (!b && (f.value || '').length > 1 && (it === '' || it === 'insertReplacementText' || it.startsWith('insertFrom'))) memText(f.value, kind);
      else if (e.data && e.data.length > 1) memText(e.data, kind);
    } else if (e.type === 'compositionend' && e.data && e.data.length > 1) memText(e.data, kind);
    if (e.type !== 'input' && e.type !== 'compositionend' && e.type !== 'compositionupdate') return;
    const L = lineAt(f);
    const { c, st } = T.canonStarts(L.text);
    if (L.key !== ent.key) { ent.key = L.key; ent.c = ''; }
    if (c === ent.c) return;
    let from = 0;
    // what typing put in (or took out): between the first and the last character that differ from
    // the state before; in a cut line, the character before the caret
    let a, b;
    if (!L.cut) {
      const n = Math.min(c.length, ent.c.length);
      while (from < n && c.charCodeAt(from) === ent.c.charCodeAt(from)) from++;
      let e1 = c.length, e0 = ent.c.length;
      while (e1 > from && e0 > from && c.charCodeAt(e1 - 1) === ent.c.charCodeAt(e0 - 1)) { e1--; e0--; }
      a = from; b = e1;
    } else {
      b = T.canon(L.text.slice(0, L.caret || 0)).length;
      a = Math.max(0, b - 1);
    }
    T.addState(m, c, st, from, o);
    if (!markTyped && c.length < 4) noteTrail(L.text);           // (Brepper) too short for the memory of typed text
    T.addEnds(m, c, st, a, b, o, false);
    T.addParts(m, T.words(L.near), o);
    ent.c = c;
    if (c.length >= 3) ent.read = true;
  }
  // The whole value of every field typed into, and every line of it, when the typing stops.
  function valueKeys(v, kind) {
    if (!v || v.length > 100000 || memOff) return;
    const m = memOf(kind), o = outOf(kind);
    T.addValue(m, v, o);
    const lines = v.indexOf('\n') >= 0 ? v.split('\n').slice(0, 2000) : [v];
    if (lines.length > 1) for (const ln of lines) T.addValue(m, ln, o);
    T.addItems(m, v, o);
    // the typing paused: the end of every line of what the person typed ends a word
    if (!startKind(kind)) {
      for (const ln of lines) {
        const cs = T.canonStarts(ln.length > 200 ? ln.slice(-200) : ln);
        if (cs.c.length >= 3) T.addEnds(m, cs.c, cs.st, cs.c.length - 1, cs.c.length, o, true);
      }
    }
  }
  function noteValues() {
    for (const f of typing.burst) {
      let v = '';
      if (f.localName === 'input' || f.localName === 'textarea') v = f.value || '';
      else if ((f.textContent || '').length <= 2000) v = f.innerText || f.textContent || '';
      valueKeys(v, kindOf(f));
    }
    typing.burst.clear();
    if (stream.raw) valueKeys(stream.raw, stream.kind === 'search' ? 'search' : 'other');
  }

  // The keys go to the background: at once for the first key of a burst, then at most every
  // 100 ms, and when the typing stops; in messages of at most 20,000 keys.
  let typedSentAt = 0;
  let typedTimer = 0;
  let burstAnnounced = false;
  function takeDelta(d, max) {
    const o = T.delta();
    let n = 0;
    for (const kind of T.KINDS) {
      if (n >= max || !d[kind].length) continue;
      const k = Math.min(d[kind].length, max - n);
      o[kind] = d[kind].splice(0, k);
      n += k;
    }
    d.n -= n;
    o.n = n;
    return o;
  }
  function sendTyped() {
    if (typedTimer) { clearTimeout(typedTimer); typedTimer = 0; }
    if (stopped) return;
    // (v2.7) the memory overflowed while marking: the background is told once, nothing more is sent
    if (memOff) { if (!memOffTold) { memOffTold = true; postTyped({ t: 'typed', at: mem.lastKeyAt, first: mem.firstKeyAt, full: true }); } return; }
    typedSentAt = Date.now();
    if (mem.lastKeyAt) burstAnnounced = true;
    if (memFull()) {
      // a memory that overflowed makes the tab blind: its keys are not needed any more, only the word
      for (const kind of Object.keys(OUTS)) OUTS[kind] = T.delta();
      unconfirmed.clear();
    }
    for (let i = 0; i < 100; i++) {
      const msg = { t: 'typed', at: mem.lastKeyAt, first: mem.firstKeyAt, full: memFull() };
      let room = 20000;
      for (const kind of Object.keys(OUTS)) { msg[kind] = takeDelta(OUTS[kind], room); room -= msg[kind].n; }
      if (!postTyped(msg)) return;
      if (outCount() <= 0) break;
    }
  }
  // A message of keys is kept until the background answers that it holds them where a stop of the
  // background does not lose them; without an answer (the background stopped) it is sent again.
  const unconfirmed = new Map();     // seq -> { msg, at }
  let typedSeq = 0;
  let resendTimer = 0;
  function postTyped(msg, seq = ++typedSeq) {
    unconfirmed.set(seq, { msg, at: Date.now() });
    let p;
    try { p = chrome.runtime.sendMessage(msg); } catch (e) { stopForGood(); return false; }
    if (p && p.then) {
      p.then((r) => { if (r && r.done) unconfirmed.delete(seq); else resendSoon(300); }, () => resendSoon(300));
    }
    resendSoon(4000);
    return true;
  }
  let resendAt = 0;
  function resendSoon(ms) {
    if (stopped) return;
    const when = Date.now() + ms;
    if (resendTimer && resendAt <= when) return;
    clearTimeout(resendTimer);
    resendAt = when;
    resendTimer = setTimeout(() => {
      resendTimer = 0;
      const now = Date.now();
      for (const [seq, u] of [...unconfirmed]) if (now - u.at >= 250) { unconfirmed.delete(seq); if (!postTyped(u.msg, seq)) return; }
      if (unconfirmed.size) resendSoon(4000);
    }, ms);
  }
  function announce() {
    const now = Date.now();
    if (!burstAnnounced || now - typedSentAt >= 100) { sendTyped(); return; }
    if (!typedTimer) typedTimer = setTimeout(sendTyped, 100 - (now - typedSentAt));
  }

  // Typing is what a person does: a key, a paste, a drop, a cut or a composition the browser
  // reports (the page cannot make these), and an input that the browser announced (its trusted
  // beforeinput: keys, an input method, dictation, a paste) or that follows within a moment the
  // person's own act in this document (a key or pointer press: an editor that inserts the key's
  // text itself), or of a kind only the browser makes (a filled-in form, a spelling correction).
  // Text a page inserts by itself (execCommand fires a trusted input event, never a beforeinput)
  // is not the person's, also while the browser still counts the person as active: it holds
  // nothing back, it never makes the tab blind and it cannot fill the memory of typed text. The
  // field's new value counts as a value the page wrote (a draft it restores is text the person
  // typed before), within the document's bound for such text; a page that puts more than the
  // bound into its fields makes the document an editor (see editorDoc), the tab is not blind.
  const BROWSER_INPUT = new Set(['', 'insertReplacementText']);
  const PERSON_ACTS = ['keydown', 'pointerdown', 'mousedown', 'touchstart', 'paste', 'drop', 'cut',
    'compositionstart', 'compositionupdate', 'compositionend', 'beforeinput', 'textInput'];
  const ACT_MS = 1000;            // an input this soon after the person's act is the person's
  let personActAt = -Infinity;
  for (const ev of PERSON_ACTS) {
    addEventListener(ev, (e) => { if (e.isTrusted) personActAt = performance.now(); }, { capture: true, passive: true });
  }
  function personInput(e) {
    if (e.type !== 'input' && e.type !== 'beforeinput') return true;
    if (e.type === 'beforeinput' || BROWSER_INPUT.has(e.inputType || '')) return true;
    return performance.now() - personActAt <= ACT_MS;
  }
  function pageInserted(e) {
    const f = fieldOfEvent(e);
    if (!f || secretField(f)) return;
    const v = pageValue(f);
    if (v === null || fieldText.seen.get(f) === v) return;
    typing.noted.add(f);
    fieldText.seen.set(f, v);
    if (fieldText.editor || !v.trim()) return;
    // more than the bound put into the document's fields by the page: an editor from now on
    if (fieldText.chars + v.length > EDITOR_CHARS) { editorDoc(); return; }
    queueStart(f, v, false);
  }
  const onKey = timed(function key(e) {
    if (!e.isTrusted) return;                        // what the page makes up is not the person typing
    if (!personInput(e)) { if (e.type === 'input' && started && !stopped) pageInserted(e); return; }
    const f = fieldOfEvent(e);
    if (stopped) return;                             // (Brepper) switched off: nothing is kept any more
    if (f && (secretField(f) || isCode(f))) {        // a password or card field: never shown back
      if (f.type === 'password') wasPassword.add(f);
      if (e.type === 'input') neverInput(f);
      return;
    }
    const kind = f ? kindOf(f) : 'other';
    if (e.type === 'keydown' && !streamKey(e, f, kind)) return;
    const now = performance.now();
    typing.lastKeyAt = now;
    mem.lastKeyAt = Date.now();
    if (!mem.firstKeyAt) mem.firstKeyAt = mem.lastKeyAt;
    mem.ever = true;
    if (f) {
      typing.burst.add(f);
      if (typing.field !== f || now - typing.zoneAt > 500 || !typing.zone) {
        typing.field = f; typing.zone = zoneOf(f); typing.zoneAt = now;
        sink.hidden = hiddenField(f);
      }
      // keys into a hidden field: what changes right after them tells the editor that draws them
      if (sink.hidden) { sink.f = f; sink.at = now; sink.looks = 0; } else if (sink.f === f) sink.f = null;
      if (e.type === 'beforeinput' || e.type === 'input' || e.type === 'compositionend' || e.type === 'compositionupdate') {
        remember(e, f, kind);
        fieldText.seen.set(f, f.localName === 'input' || f.localName === 'textarea' ? f.value : PERSON);
        // (v2.7) an editable element (or an editor's key sink) the person types into is a draft
        if (recordTyped && e.type !== 'beforeinput') { const R = draftRoot(f); if (R) draftTouch(R); }
      }
    }
    if (memFullNow()) return;
    announce();
    scheduleRelease();
    // the page may write what was typed into its address right after the key
    if (started && !stopped && !addrSoon) addrSoon = setTimeout(() => { addrSoon = 0; if (started && !stopped) checkAddress(); }, 30);
  }, 'typing');
  let addrSoon = 0;

  // ------------------------------------------------------------------ text the page put into fields
  // What a field for free text holds that the person did not type counts as typed text, judged by
  // the narrower test (memStart): the value it held when the script first saw it, if it differs
  // from the page's own default (typed while the page loaded, restored by the browser), the text of
  // an editable element, and a value a script writes into such a field later (a draft restored
  // after load) -- where the person could have typed it (shown, enabled, not read-only; a field the
  // page fills for copying is the page's own). The fields are looked at again before every batch is
  // sent. This text is bounded per document: more than EDITOR_CHARS characters of it make the
  // document an editor, which is not read; nothing of it is remembered then and the tab is not
  // charged (the first values are taken in only after the first search for fields has counted them
  // all). Below the bound it costs at most START_KEYS keys.
  const EDITOR_CHARS = 100000;
  const START_KEYS = 250000;
  const PERSON = {};                 // seen value of an editable element the person typed into
  const fieldText = { chars: 0, editor: false, queue: [], seen: new WeakMap(), ce: new Set(), shadow: new Set(),
    added: false, ceAt: 0, timer: 0 };
  const startKind = (k) => k === 'start' || k === 'startSearch';
  // the free text of a field (null: not a field for free text); an editable element counts at its root
  function pageValue(el) {
    if (el.localName === 'textarea' || (el.localName === 'input' && !NOT_TEXT.test(el.type) && !secretField(el))) return el.value || '';
    if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return el.textContent || '';
    return null;
  }
  const usableField = (el) => !el.matches(':disabled') && !el.readOnly && fieldShown(el);
  function noteStartValue(el) {
    if (typing.noted.has(el)) return false;
    typing.noted.add(el);
    neverStanding(el);                               // (Brepper)
    const v = pageValue(el);
    if (v === null) return false;
    const plain = el.localName === 'input' || el.localName === 'textarea';
    if (!plain) fieldText.ce.add(el);
    else if (el.getRootNode() !== document) fieldText.shadow.add(el);
    fieldText.seen.set(el, v);
    if (plain && (el.readOnly || el.disabled)) return false;   // not editable: the page's own text
    if (!v.trim() || (plain && v === el.defaultValue)) return false;
    return queueStart(el, v, true);
  }
  // A value the page put into a field: counted, then taken into the memory in shares of a task.
  function queueStart(el, v, first) {
    if (fieldText.editor) return false;
    fieldText.chars += v.length;
    if (fieldText.chars > EDITOR_CHARS) { editorDoc(); return false; }
    // (at the start the field is judged when it is taken in: a long list of editable blocks is
    // counted first, without a look at the layout)
    if (!first && !usableField(el)) return false;
    fieldText.queue.push({ el: new WeakRef(el), v, first });
    startWorkSoon();
    return true;
  }
  function startWorkSoon() { if (!fieldText.timer && !fieldSearch) fieldText.timer = setTimeout(startWork, 0); }
  const startWork = timed(function startSlice() {
    fieldText.timer = 0;
    if (stopped || fieldText.editor || fieldSearch) return;
    const t0 = performance.now();
    while (fieldText.queue.length && performance.now() - t0 < SLICE_SHARE) {
      const q = fieldText.queue.shift();
      const el = q.el.deref();
      if (!el || (q.first && !usableField(el))) continue;
      const kind = kindOf(el) === 'search' ? 'startSearch' : 'start';
      memText(q.v, kind);
      if (el.localName === 'input' || el.localName === 'textarea') valueKeys(q.v, kind);
      else if (q.v.length <= 2000) valueKeys(el.innerText || q.v, kind);
      if (startTooBig()) return;
    }
    if (fieldText.queue.length) { fieldText.timer = setTimeout(startWork, 0); return; }
    if (memFullNow()) return;
    rejudgeUnsent();
    if (outCount()) sendTyped();
  }, 'typing');
  function startTooBig() {
    if (memStart.size + memStartSearch.size <= START_KEYS) return false;
    editorDoc();
    return true;
  }
  // The document is an editor: not read; nothing of the page's text in fields is remembered, and
  // what of it was not sent yet is dropped.
  function editorDoc() {
    if (fieldText.editor) return;
    fieldText.editor = true;
    fieldText.queue.length = 0;
    for (let i = memJobs.length - 1; i >= 0; i--) if (startKind(memJobs[i].kind)) memJobs.splice(i, 1);
    for (const k of ['start', 'startSearch']) {
      const m = MEMS[k];
      for (const kind of T.KINDS) m[kind].clear();
      m.size = 0;
      OUTS[k] = T.delta();
    }
    // (v2.7) typed text recorded: the document is read on (nothing of it is held back as typed)
    if (started && !stopped && !markTyped) pauseFor('editor');
  }
  // Before a batch is sent: fields whose value changed without the person typing (bounded).
  const WATCH_FIELDS = 2000;
  function watchFields() {
    if (fieldText.editor || stopped) return false;
    const t0 = performance.now();
    let n = 0;
    let found = false;
    const look = (f) => {
      neverStanding(f);                              // (Brepper)
      if (!typing.noted.has(f)) { if (noteStartValue(f)) found = true; return; }
      const was = fieldText.seen.get(f);
      if (was === PERSON && document.activeElement && flatContains(f, deepActive())) return;
      const v = pageValue(f);
      if (v === null || v === was) return;
      fieldText.seen.set(f, v);
      if (v.trim() && queueStart(f, v, false)) found = true;
    };
    for (const tag of ['textarea', 'input']) {
      for (const f of document.getElementsByTagName(tag)) {
        if (++n > WATCH_FIELDS || performance.now() - t0 > 4) return found;
        look(f);
      }
    }
    for (const set of [fieldText.shadow, fieldText.ce]) {
      for (const f of set) {
        if (!f.isConnected) { set.delete(f); continue; }
        if (++n > WATCH_FIELDS || performance.now() - t0 > 4) return found;
        look(f);
      }
    }
    // editable elements that came later are looked for at most every two seconds
    if (fieldText.added && Date.now() - fieldText.ceAt > 2000 && document.body) {
      fieldText.added = false;
      fieldText.ceAt = Date.now();
      for (const f of document.body.querySelectorAll('[contenteditable]:not([contenteditable="false" i])')) {
        if (++n > WATCH_FIELDS || performance.now() - t0 > 8) break;
        if (!typing.noted.has(f)) look(f);
      }
    }
    return found;
  }
  const bursting = () => memJobs.length > 0 || Date.now() - Math.max(mem.lastKeyAt, mem.tabKeyAt) < BURST_END_MS;
  // The copy test for text that stands here since ts (Date.now). What was typed here: the full test
  // (search text without the test for whole values, which is for the other kind), for text that
  // appeared or changed after the first key; what fields held at the start: the narrower one,
  // without the test for whole values held among other words (an example the page wrote into a
  // field holds lines such as "time": the word alone does not make a block a copy).
  // (Text typed in other frames or documents of the tab is judged by the background.)
  function isCopyText(t, ts) {
    if (!memOther.size && !memSearch.size && !memStart.size && !memStartSearch.size) return false;
    const b = T.canon(t);
    if (mem.firstKeyAt && (ts === undefined || ts >= mem.firstKeyAt)
        && (T.isCopy(memOther, t, b) || T.isCopy(memSearch, t, b, null, false))) return true;
    return T.isCopyWhole(memStart, t, b, null, false) || T.isCopyWhole(memStartSearch, t, b, null, false);
  }
  const typedOut = (parts) => { for (const t of parts) typing.typedHashes.add(hashText(t)); };
  // An editor's container: never read from now on; what was read there and not sent is dropped.
  function editorZone(Z) {
    editorZones.add(Z);
    exclCache = new Map();
    // (v2.7) the box that draws what the person types into the hidden field is a draft of its own
    if (recordTyped && sink.f) { zoneOfSink.set(sink.f, Z); draftTouch(Z); }
    for (const r of [...recs.values()]) {
      if (r.sent || r.typed === 'field' || r.typed === 'draft') continue;
      const el = r.el && r.el.deref();
      if (el && flatContains(Z, el)) dropRecord(r);
    }
    for (const B of [...typing.held.keys()]) if (flatContains(Z, B)) typing.held.delete(B);
  }
  // Blocks held while the user types are let go when the typing stops (in this frame or another).
  function scheduleRelease() {
    if (typing.releaseTimer) return;
    const wait = Math.max(20, Math.max(mem.lastKeyAt, mem.tabKeyAt) + BURST_END_MS - Date.now() + 20);
    typing.releaseTimer = setTimeout(timed(release, 'typing'), wait);
  }
  function release() {
    typing.releaseTimer = 0;
    if (bursting()) { scheduleRelease(); return; }
    // the values of the fields typed into join the memory before anything held is judged
    noteValues();
    if (outCount()) sendTyped();
    burstAnnounced = false;
    if (memFullNow()) return;
    // a field whose value could be read: what its editor drew is judged by the copy test
    const f = typing.field;
    const ent = f && typing.fields.get(f);
    const readable = !!ent && ent.read;
    for (const [B, h] of typing.held) {
      // what came and went while the user typed is not recorded
      if (!B.isConnected) continue;
      if (h.why === 'zone' && !readable) { typing.typedEls.add(B); if (!markTyped) continue; }
      queueBlock(B, 'released');
    }
    typing.held.clear();
    if (dirtyRecs.size) scheduleFlush();
    if (hasWork()) schedulePump();
  }
  // The document goes away: what was held while the tab typed is judged and sent now (holding back
  // never loses text), within a share of the task.
  let leaving = false;
  function leave() {
    // a document with a card field that goes away takes the field with it: the tab may read again
    if (cardTold && !stopped) { cardTold = false; tellFields(false); }
    if (stopped || !started) return;
    leaving = true;
    if (recordTyped) { typedAtEnd(); sendTypedNow(); }
    noteValues();
    if (outCount()) sendTyped();
    const f = typing.field;
    const ent = f && typing.fields.get(f);
    const readable = !!ent && ent.read;
    const t0 = performance.now();
    if (!paused) {
      newSlice();
      for (const [B, h] of typing.held) {
        if (performance.now() - t0 > TASK_SHARE) break;
        if (!B.isConnected) continue;
        if (h.why === 'zone' && !readable) { if (!markTyped) continue; typing.typedEls.add(B); }
        processBlock(B, 'released', null);
      }
    }
    typing.held.clear();
    flush(true);
  }
  function hold(B, why) {
    typing.held.set(B, { why });
    if (typing.held.size > 4000) for (const k of [...typing.held.keys()]) if (!k.isConnected) typing.held.delete(k);
    scheduleRelease();
  }
  // The tab types (in this frame or another; the background tells every frame of the tab). Records
  // read after the key and before this frame knew of it are held like the others.
  function onTabTyping(at) {
    const t = Math.min(Number(at) || 0, Date.now());
    if (!(t > mem.tabKeyAt)) return;
    const was = bursting();
    mem.tabKeyAt = t;
    if (!started || stopped || paused) return;
    if (!was) holdRecent(t - ZONE_MS);
    scheduleRelease();
  }
  // Records not sent yet whose text appeared since `since`: taken back, their elements unread.
  function dropSince(since) {
    for (const r of [...recs.values()]) {
      if (r.text === null || !dirtyRecs.has(r.id) || (r.changedAt || r.loadedAt) < since) continue;
      const el = r.el && r.el.deref();
      dirtyRecs.delete(r.id);
      if (r.sent) recs.set(r.id, { id: r.id, key: keyOf(r), sent: true, text: null, el: null, order: '' });
      else dropRecord(r);
      if (el && el.isConnected) bornBlocked(el);
    }
  }
  function holdRecent(since) {
    for (const r of [...recs.values()]) {
      if (r.text === null || !dirtyRecs.has(r.id) || (r.changedAt || r.loadedAt) < since) continue;
      if (r.typed === 'field' || r.typed === 'draft') continue;      // (v2.7) the person's own: not held
      const el = r.el && r.el.deref();
      dirtyRecs.delete(r.id);
      // a record sent before keeps what it sent; its new text waits like the others
      if (r.sent) recs.set(r.id, { id: r.id, key: keyOf(r), sent: true, text: null, el: null, order: '' });
      else dropRecord(r);
      if (el && el.isConnected) hold(el, 'hold');
    }
  }
  // How a block read now stands with typed text: 'ok', 'hold' (decide when typing stops), 'zone'
  // or 'typed'.
  function typedCheck(B, parts, changedAt) {
    if (!mem.ever && !mem.tabKeyAt && !memStart.size && !memStartSearch.size && !memJobs.length) return 'ok';
    if (typing.typedEls.has(B)) return 'typed';
    for (const t of parts) if (typing.typedHashes.has(hashText(t))) return 'typed';
    if (bursting() && !leaving) {
      if (changedAt && changedAt - typing.lastKeyAt >= -5 && changedAt - typing.lastKeyAt <= ZONE_MS
          && typing.zone && flatContains(typing.zone, B)) return 'zone';
      return 'hold';
    }
    const now = Date.now();
    if (parts.some((t) => isCopyText(t, now))) return 'typed';
    return 'ok';
  }
  // Records read before the memory learned a value (a field's start value found late): judged again.
  function rejudgeUnsent() {
    for (const r of [...recs.values()]) {
      if (r.sent || r.text === null) continue;
      if (markTyped) {
        // (v2.7) marked, not dropped
        if (!r.typed && !memOff && isCopyText(r.text, r.changedAt)) { typing.typedHashes.add(hashText(r.text)); r.typed = 'copy'; }
        continue;
      }
      if (isCopyText(r.text, r.changedAt)) { typing.typedHashes.add(hashText(r.text)); dropRecord(r); }
    }
  }

  // ------------------------------------------------------------------ typed text recorded (v2.7)
  // When the owner keeps "record typed text" on (the default), what the person types belongs to the
  // record: nothing is dropped, cut or held blind because it was typed (see markTyped above), and
  // two kinds of records are added:
  // - drafts: the text of an editable element the person typed into (its editing host, the body of
  //   a document in design mode, or the box that draws what an editor takes through a hidden field),
  //   `typed: 'draft'`. Not every state: a state when the typing has paused for DRAFT_MS, and the
  //   state when the element loses focus, is emptied or taken out, or the page is hidden. Before the
  //   page can empty it (a press of a pointer, Enter) the text of a small one is read and kept, so
  //   that the state before is recorded. A draft that only grows stays one record.
  // - fields: the value of a form field the person changed in this document (a trusted input or
  //   change event on it), when it is committed: its change event, Enter in a single-line field, the
  //   submit of its form, and the page going away or being hidden. `typed: 'field'`, text
  //   "<label>: <value>", `fieldLabel`. Never: password fields (also one that was a password field
  //   at any moment in this document), secret autocomplete tokens (current-password, new-password,
  //   one-time-code, cc-…), a value that is a payment-card number, hidden and file inputs, fields of
  //   a sign-in box, fields the eye cannot read (an editor's key sink: its box is a draft).
  // Listeners are capture listeners that do O(1) work per key; the text of an element is read only
  // at the moments above.
  let memOff = false;               // the memory of typed text overflowed while marking: no more keys, no marks
  let memOffTold = false;
  // (v2.7) The memory overflowed while typed text is marked: it is emptied and takes nothing more;
  // the background is told once (it stops marking for the tab). The document is read on.
  function stopMarking() {
    memOff = true;
    memJobs.length = 0;
    for (const k of Object.keys(MEMS)) {
      const m = MEMS[k];
      for (const kind of T.KINDS) m[kind].clear();
      m.size = 0; m.full = false; m.max = 0;
      OUTS[k] = T.delta();
    }
    unconfirmed.clear();
    sendTyped();
  }
  const DRAFT_MS = 5000;            // a pause in typing this long records the state of a draft
  const DRAFT_SMALL = 20000;        // a draft up to this size is read before the page may empty it
  const DRAFT_MAX = 5 * CAP;        // characters of a draft recorded (in records of CAP)
  const drafts = new Map();         // root -> { at: last input, recAt: last record, last: text read last, done: text recorded last, size, ids, order, link, kind }
  const zoneOfSink = new WeakMap(); // hidden field -> the box that draws what it takes
  let draftTimer = 0;
  let draftSoonTimer = 0;
  // the draft root of field f the person typed into, or null
  function draftRoot(f) {
    if (!f || f.nodeType !== 1) return null;
    if (f.localName === 'input' || f.localName === 'textarea') return zoneOfSink.get(f) || null;
    if (document.designMode === 'on') return document.body || null;
    if (!f.isContentEditable) return null;
    let r = f;
    for (let d = 0; d < 256 && r.parentElement && r.parentElement.isContentEditable; d++) r = r.parentElement;
    return r;
  }
  const FORMAT_CHARS = /[\u00ad\u200b-\u200d\u2060\ufeff]/g;
  const normDraft = (t) => String(t || '').replace(FORMAT_CHARS, '').replace(/\r\n?/g, '\n').replace(/[ \t\f\v\u00a0]+/g, ' ')
    .replace(/ ?\n ?/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  // the text of a draft root (null: taken out of the page); the line breaks a reader sees when small
  function draftText(root, d) {
    if (!root.isConnected) return null;
    let t = root.textContent || '';
    if (t.length <= DRAFT_SMALL) { try { const it = root.innerText; if (typeof it === 'string') t = it; } catch (e) { /* as text */ } }
    if (d) d.size = t.length;
    return normDraft(t.length > DRAFT_MAX * 2 ? t.slice(0, DRAFT_MAX * 2) : t).slice(0, DRAFT_MAX);
  }
  const canRecordTyped = () => recordTyped && started && !stopped && !paused && !!key;
  function draftTouch(root) {
    if (!recordTyped || !root) return;
    let d = drafts.get(root);
    if (!d) {
      d = { at: 0, recAt: 0, last: '', done: null, size: -1, ids: [], order: '', link: null, kind: null };
      drafts.set(root, d);
      if (drafts.size > 200) for (const [r0, d0] of drafts) if (!r0.isConnected && d0.recAt >= d0.at) drafts.delete(r0);
    }
    d.at = Date.now();
    if (!draftTimer) draftTimer = setTimeout(draftTick, DRAFT_MS + 50);
    armLeaving();
  }
  const pendingDraft = (d) => d.at > d.recAt;
  // the state now (or, when the root was emptied or taken out, the state read before) is recorded
  function draftNow(root, d) {
    const t = draftText(root, d);
    if (t) d.last = t;
    const text = t || d.last;
    if (text && text !== d.done) commitDraft(root, d, text);
    d.recAt = Date.now();
    if (!root.isConnected) drafts.delete(root);
    disarmLeaving();
  }
  const draftTick = timed(function draftTick() {
    draftTimer = 0;
    if (!recordTyped || stopped) return;
    const now = Date.now();
    let next = Infinity;
    for (const [root, d] of [...drafts]) {
      if (!pendingDraft(d)) continue;
      const wait = d.at + DRAFT_MS - now;
      if (wait > 0) { next = Math.min(next, wait); continue; }
      if (canRecordTyped()) draftNow(root, d); else d.recAt = now;
    }
    if (next < Infinity) draftTimer = setTimeout(draftTick, next + 50);
  }, 'typing');
  // A press of a pointer or Enter may make the page empty or take out a draft: the text of a small
  // one is read now, and looked at again a moment later.
  function draftBefore(onlyRoot) {
    if (!drafts.size || !canRecordTyped()) return;
    let any = false;
    for (const [root, d] of drafts) {
      if (!pendingDraft(d) || (onlyRoot && root !== onlyRoot) || d.size > DRAFT_SMALL) continue;
      const t = draftText(root, d);
      if (t) { d.last = t; any = true; }
    }
    if (any && !draftSoonTimer) draftSoonTimer = setTimeout(draftAfter, 400);
  }
  const draftAfter = timed(function draftAfter() {
    draftSoonTimer = 0;
    if (!canRecordTyped()) return;
    for (const [root, d] of [...drafts]) {
      if (!pendingDraft(d) || !d.last) continue;
      // emptied or taken out by the page: the state before is recorded
      if (!root.isConnected || !draftText(root, d)) draftNow(root, d);
    }
  }, 'typing');
  // the records of a draft's state: a growing text stays one record; another text is a new record
  // under the same order key (a text is never overwritten)
  function commitDraft(root, d, text) {
    if (!canRecordTyped()) return;
    if (neverAny && neverCopy(text)) return;
    const now = Date.now();
    if (root.isConnected) {
      newSlice();
      let r = NO_LINK;
      try { r = resolve(root); } catch (e) { failed('link', e); r = NO_LINK; }
      d.link = r.pending ? null : r.link || null; d.kind = d.link ? r.kind : null;
      if (!d.order) { try { d.order = orderFor(root, false); } catch (e) { failed('read', e); } }
    }
    if (!d.order) { d.order = nextKey(maxOrder); if (d.order > maxOrder) maxOrder = d.order; }
    const ids = [];
    for (let i = 0, k = 0; i < text.length; i += CAP, k++) {
      const part = text.slice(i, i + CAP);
      const cur = d.ids[k] !== undefined ? recs.get(d.ids[k]) : null;
      if (cur && cur.text === part && cur.link === d.link) { ids.push(cur.id); continue; }
      if (cur && cur.text !== null && cur.at === curAt && cur.link === d.link && part.startsWith(cur.text)) {
        cur.text = part; cur.hash = hashText(part); cur.changedAt = now; markDirty(cur, true); ids.push(cur.id); continue;
      }
      const id = key + '.' + (++recCounter);
      const rec = { id, text: part, hash: hashText(part), at: curAt, link: d.link, linkKind: d.link ? d.kind : null, seen: true, seenAt: now,
        loadedAt: now, changedAt: now, order: k === 0 ? d.order : partOrder(d.order, k), sent: false, el: new WeakRef(root), changing: false, sentAt: 0, typed: 'draft' };
      recs.set(id, rec);
      markDirty(rec);
      ids.push(id);
    }
    d.ids = ids;
    d.done = text;
    if (root.isConnected) elRec.set(root, ids);
    scheduleFlush();
    sendTypedSoon();
  }

  // ---- form fields
  const FIELD_TYPES = new Set(['text', 'search', 'email', 'tel', 'url', 'number', 'date', 'time', 'datetime-local', 'month', 'week']);
  const SECRET_AC = /(^|\s)(current-password|new-password|one-time-code|cc-[a-z-]*)(\s|$)/i;
  const CARD_CODE = /(^|[^a-z])(cvc|cvv|cvn|csc|cvc2|cvv2)([^a-z]|$)/i;
  const wasPassword = new WeakSet();   // fields that were password fields at some moment in this document
  const touched = new Map();          // field -> { serial, order, dirty } (changed by the person)
  const fieldIds = new Set();         // ids of field records made (the same value again is no new record)
  let fieldSerial = 0;
  function fieldKind(f) {
    if (!f || f.nodeType !== 1) return null;
    const ln = f.localName;
    if (ln === 'textarea') return 'text';
    if (ln === 'select') return 'select';
    if (ln !== 'input') return null;
    const t = f.type;
    if (t === 'checkbox') return 'check';
    if (t === 'radio') return 'radio';
    return FIELD_TYPES.has(t) ? 'text' : null;
  }
  // a payment-card number: 13 to 19 digits (spaces or hyphens between) that pass the Luhn check
  function cardNumber(v) {
    const s = String(v).trim();
    if (!/^[\d][\d \-]{11,24}[\d]$/.test(s)) return false;
    const d = s.replace(/[ \-]/g, '');
    if (d.length < 13 || d.length > 19) return false;
    let sum = 0;
    for (let i = 0; i < d.length; i++) {
      let x = d.charCodeAt(d.length - 1 - i) - 48;
      if (i & 1) { x *= 2; if (x > 9) x -= 9; }
      sum += x;
    }
    return sum % 10 === 0;
  }
  // (Brepper) Also secret like a password: a one-time code, a PIN or a card number by what the field is called,
  // a box for one character of it, a number that is a card's, and what the browser draws as dots.
  const CODE_NAME = new RegExp('(^|[^a-z])(otp|totp|2fa|mfa|pin|cvv|cvc|(m|i|push|photo|sms|chip)?tan)([^a-z]|$)|(one[-_ ]?time|einmal)[-_ ]?(code|pass|pin|kenn)|passcode'
    + '|(verif[a-z]*|security|sicherheits|best(ä|ae)tigungs|sms|auth[a-z]*|login)[-_ ]?code|(card|karten|cc)[-_ ]?(no|nr|num|number|nummer)([^a-z]|$)|kreditkarte|credit[-_ ]?card', 'i');
  const codeNames = new WeakMap();
  function isCode(f) {
    if (f.localName !== 'input' || NOT_TEXT.test(f.type)) return false;
    if (f.maxLength === 1 || SECRET_AC.test(f.getAttribute('autocomplete') || '') || cardNumber(f.value)) return true;
    if ((getComputedStyle(f).webkitTextSecurity || 'none') !== 'none') return true;
    if (f.value.length > 24) return false;
    if (!codeNames.has(f)) codeNames.set(f, [f.name, f.id, fieldLabel(f).slice(0, 60)].some((s) => CODE_NAME.test(String(s || '').replace(/([a-z])([A-Z])/g, '$1 $2'))));
    return codeNames.get(f);
  }
  // the boxes of one code, a character each, are one value
  function secretValue(f) {
    if (f.maxLength !== 1) return f.value;
    const boxes = (p) => [...p.querySelectorAll('input[maxlength="1"]')];
    let p = f.parentElement;
    for (let i = 0; p && i < 4 && boxes(p).length < 3; i++) p = p.parentElement;
    return p ? boxes(p).slice(0, 12).map((x) => x.value).join('') : f.value;
  }
  function neverField(f) {
    if (f.localName === 'input' && (f.type === 'password' || f.type === 'hidden' || f.type === 'file')) return true;
    if (wasPassword.has(f) || sensitive.has(f)) return true;
    const ac = f.getAttribute('autocomplete') || '';
    if ((ac && SECRET_AC.test(ac)) || isCode(f)) return true;
    if (CARD_CODE.test(`${f.getAttribute('name') || ''} ${f.getAttribute('id') || ''}`)) return true;
    return signInBoxes.length > 0 && signInBoxes.some((b) => flatContains(b, f));
  }
  // the text of a label, without what fields inside it hold
  function labelText(el) {
    const out = [];
    const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let n = 0;
    for (let t = w.nextNode(); t && n < 200; t = w.nextNode(), n++) {
      const p = t.parentElement;
      if (p && p !== el && p.closest('select,textarea,option,datalist,script,style,template,button') && el.contains(p.closest('select,textarea,option,datalist,script,style,template,button'))) continue;
      out.push(t.data);
      if (out.join('').length > 400) break;
    }
    return out.join(' ');
  }
  const cutLabel = (s) => String(s || '').replace(/\s+/g, ' ').trim().replace(/\s*[:：*]+$/, '').trim().slice(0, 120);
  // the label of a field: its label element, aria-labelledby, aria-label, placeholder, title,
  // name -- the first that gives text, at most 120 characters
  function fieldLabel(f) {
    try {
      if (f.labels) for (const l of f.labels) { const t = cutLabel(labelText(l)); if (t) return t; }
      const ids = (f.getAttribute('aria-labelledby') || '').trim();
      if (ids) {
        const root = f.getRootNode();
        const t = cutLabel(ids.split(/\s+/).slice(0, 8).map((id) => { const e = root.getElementById ? root.getElementById(id) : document.getElementById(id); return e ? labelText(e) : ''; }).join(' '));
        if (t) return t;
      }
      for (const a of ['aria-label', 'placeholder', 'title', 'name']) { const t = cutLabel(f.getAttribute(a)); if (t) return t; }
    } catch (e) { failed('field', e); }
    return '';
  }
  function fieldValue(f, kind) {
    if (kind === 'text') return String(f.value || '').trim();
    if (kind === 'select') return Array.from(f.selectedOptions || []).map((o) => String(o.label || o.text || '').replace(/\s+/g, ' ').trim()).filter(Boolean).join(', ');
    if (kind === 'check') return f.checked ? '[x]' : '[ ]';
    if (kind === 'radio') return f.checked ? '[x]' : '';
    return '';
  }
  // the field the event is about (fields in closed shadow roots: the focused one)
  function fieldOf(e) {
    const path = e.composedPath ? e.composedPath() : [];
    const t = path[0] || e.target;
    if (fieldKind(t)) return t;
    const a = deepActive();
    return fieldKind(a) ? a : null;
  }
  function touchField(f) {
    if (!f || !fieldKind(f)) return;
    if (f.type === 'password') { wasPassword.add(f); return; }
    let ent = touched.get(f);
    if (!ent) {
      ent = { serial: ++fieldSerial, order: '', dirty: true };
      touched.set(f, ent);
      if (touched.size > 2000) for (const [g, x] of touched) if (!g.isConnected && !x.dirty) touched.delete(g);
    }
    ent.dirty = true;
    armLeaving();
  }
  function commitField(f) {
    const ent = touched.get(f);
    if (!ent || !ent.dirty) return;
    ent.dirty = false;
    if (!canRecordTyped()) return;
    const kind = fieldKind(f);
    if (!kind || neverField(f)) return;
    if (kind === 'text' && f.isConnected && hiddenField(f)) return;    // an editor's key sink: its box is a draft
    const v = fieldValue(f, kind);
    if (!v || (kind === 'text' && cardNumber(v))) return;
    const label = fieldLabel(f);
    let text;
    if (kind === 'check' || kind === 'radio') text = `${v} ${label || cutLabel(f.value) || ''}`.trim();
    else text = label ? `${label}: ${v}` : v;
    text = text.slice(0, CAP);
    if (neverAny && (neverCopy(v) || neverCopy(text))) return;
    const hash = hashText(text);
    const id = `${key}.f${ent.serial}.${hash}`;
    if (fieldIds.has(id)) return;
    fieldIds.add(id);
    if (fieldIds.size > 5000) fieldIds.delete(fieldIds.values().next().value);
    newSlice();
    let r = NO_LINK;
    if (f.isConnected) { try { r = resolve(f); } catch (e) { failed('link', e); r = NO_LINK; } }
    if (r.pending) r = NO_LINK;
    if (!ent.order) {
      try { if (f.isConnected) ent.order = orderFor(f, false); } catch (e) { failed('read', e); }
      if (!ent.order) { ent.order = nextKey(maxOrder); if (ent.order > maxOrder) maxOrder = ent.order; }
    }
    const now = Date.now();
    const rec = { id, text, hash, at: curAt, link: r.link || null, linkKind: r.link ? r.kind : null, seen: true, seenAt: now, loadedAt: now,
      changedAt: now, order: ent.order, sent: false, el: new WeakRef(f), changing: false, sentAt: 0, typed: 'field' };
    if (label) rec.fieldLabel = label;
    recs.set(id, rec);
    markDirty(rec);
    scheduleFlush();
    sendTypedSoon();
  }
  function commitFields(pred) {
    for (const [f, ent] of [...touched]) if (ent.dirty && (!pred || pred(f))) commitField(f);
    disarmLeaving();
  }
  // everything typed that is not recorded yet: the page goes away or is hidden
  function typedAtEnd() {
    if (!canRecordTyped()) return;
    try {
      commitFields(null);
      for (const [root, d] of [...drafts]) if (pendingDraft(d)) draftNow(root, d);
    } catch (e) { failed('typed', e); }
  }
  function typedSwitchedOff() {
    recordTyped = false;
    clearTimeout(draftTimer); draftTimer = 0;
    clearTimeout(draftSoonTimer); draftSoonTimer = 0;
    drafts.clear(); touched.clear();
    disarmLeaving();
    for (const r of [...recs.values()]) if (!r.sent && (r.typed === 'field' || r.typed === 'draft')) dropRecord(r);
  }
  // the listeners (capture, on the window; installed at start when typed text is recorded)
  const onFieldInput = timed(function fieldInput(e) {
    if (!recordTyped || !e.isTrusted) return;
    const f = fieldOf(e);
    if (!f) return;
    if (e.type === 'input' && !personInput(e)) return;
    touchField(f);
    if (e.type === 'change') { commitField(f); disarmLeaving(); }
  }, 'typing');
  const onFieldKey = timed(function fieldKey(e) {
    if (!recordTyped || !e.isTrusted || e.key !== 'Enter' || e.isComposing) return;
    const f = fieldOf(e);
    if (f && f.localName === 'input' && fieldKind(f) === 'text') { commitField(f); disarmLeaving(); return; }
    // Enter in a draft may send and empty it: its text is read before the page acts
    if (!e.shiftKey && drafts.size) { const R = draftRoot(fieldOfEvent(e)); if (R) draftBefore(R); }
  }, 'typing');
  const onFieldSubmit = timed(function fieldSubmit(e) {
    if (!recordTyped) return;
    const form = e.composedPath ? e.composedPath()[0] : e.target;
    if (!form || form.nodeType !== 1) return;
    commitFields((f) => f.form === form || form.contains(f));
  }, 'typing');
  const onDraftPress = timed(function draftPress(e) {
    if (!recordTyped || !e.isTrusted || !drafts.size) return;
    draftBefore(null);
  }, 'typing');
  const onDraftBlur = timed(function draftBlur(e) {
    if (!recordTyped || !drafts.size) return;
    const path = e.composedPath ? e.composedPath() : [];
    const t = path[0] || e.target;
    const R = t && t.nodeType === 1 ? (draftRoot(t) || (drafts.has(t) ? t : null)) : null;
    const d = R && drafts.get(R);
    if (d && pendingDraft(d) && canRecordTyped()) draftNow(R, d);
  }, 'typing');
  const onFocusPassword = (e) => {
    const t = e.composedPath ? e.composedPath()[0] : e.target;
    if (t && t.localName === 'input' && t.type === 'password') wasPassword.add(t);
  };
  function listenTyped() {
    const opts = { capture: true, passive: true };
    addEventListener('input', onFieldInput, opts);
    addEventListener('change', onFieldInput, opts);
    addEventListener('keydown', onFieldKey, opts);
    addEventListener('submit', onFieldSubmit, opts);
    addEventListener('pointerdown', onDraftPress, opts);
    addEventListener('focusout', onDraftBlur, opts);
    addEventListener('focusin', onFocusPassword, opts);
  }
  // Field and draft records leave at once when they are made, at the end of the event that made
  // them (a microtask: before the event's default action, which may send a form and navigate). A
  // commit is a rare event, and after a navigation begins the timer of the usual flush never fires
  // while its waits may still hold (they serve the judging of copies and start values, nothing a
  // typed record needs). Kept are the waits that protect something: the password and card fields of
  // the document must be known (changes and scans waiting are worked off now, for at most
  // TYPED_SCAN_MS; beyond that the record waits for the usual flush and the beforeunload listener
  // stays), a field that changed is looked at first (it may make the document unread and drop the
  // record), and a paused document sends what flush would send. The never rules hold: a field or
  // draft holding a copy of a secret is never made (commitField, commitDraft).
  const TYPED_SCAN_MS = 30;
  const isTypedRec = (r) => r.typed === 'field' || r.typed === 'draft';
  let typedSendQueued = false;
  function sendTypedSoon() {
    if (typedSendQueued) return;
    typedSendQueued = true;
    queueMicrotask(() => { typedSendQueued = false; sendTypedNow(); });
  }
  function typedWaiting() {
    for (const id of dirtyRecs) { const r = recs.get(id); if (r && r.text !== null && isTypedRec(r)) return true; }
    return false;
  }
  const sendTypedNow = timed(function sendTyped() {
    if (stopped || !started || !recordTyped || !typedWaiting()) return;
    if (moLists.length) { if (moFrame) { cancelAnimationFrame(moFrame); moFrame = 0; } workMutations(); }
    const deadline = performance.now() + TYPED_SCAN_MS;
    for (let k = 0; k < 16 && scans.length && !stopped && performance.now() < deadline; k++) runScans();
    if (stopped || fieldSearch || scans.length) return;
    if (fieldsDirty && !paused) checkFields();
    if (paused && paused !== 'field' && paused !== 'settings' && paused !== 'memory' && paused !== 'tab') return;
    const { recs: out } = takeBatch(true, SEND_CHARS, isTypedRec);
    if (!out.length) return;
    lastStatusSent = Date.now();
    send(message(out, false));
    disarmLeaving();
  }, 'sending');

  // Before the page goes, while it is still the tab's document: at pagehide a document that gives
  // way to another site can no longer reach the background (what it sends then is lost). The
  // listener is there only while a field or a draft waits to be recorded: a page with a
  // beforeunload listener makes the browser wait for it before it navigates away.
  let leavingArmed = false;
  function armLeaving() {
    if (leavingArmed || !recordTyped) return;
    leavingArmed = true;
    addEventListener('beforeunload', onLeaving, { capture: true, passive: true });
  }
  function disarmLeaving() {
    if (!leavingArmed) return;
    for (const ent of touched.values()) if (ent.dirty) return;
    for (const d of drafts.values()) if (pendingDraft(d)) return;
    if (typedWaiting()) return;
    leavingArmed = false;
    removeEventListener('beforeunload', onLeaving, { capture: true });
  }
  const onLeaving = timed(function leaving() {
    if (!canRecordTyped()) return;
    typedAtEnd();
    sendTypedNow();
    flush(true);
    disarmLeaving();
  }, 'sending');

  // ------------------------------------------------------------------ never: what is typed into secret fields
  // (v2.7) What the person types into a password or card field (or one that was a password field)
  // is never recorded, whatever the settings: a block that is a copy of it is not read (a page that
  // shows the password after "show", or repeats it after sending), no field or draft record holds it,
  // and the background drops such copies in every document of the tab and cuts such parts out of
  // addresses. Kept as keys (typed.js: whole values, states and runs of 20, no text): the current
  // value of every secret field the person typed into (replaced at each input), and for good, and
  // sent to the background, at the moments a value is final (the field changes or loses focus,
  // Enter, a form is sent, a press of the pointer, the page goes or is hidden). Values shorter than
  // four characters are not kept.
  const NEVER_MAX = 20000;
  const memNever = T.memory(NEVER_MAX);
  let neverOut = T.delta();
  const neverLive = new Map();       // secret field -> memory of its current value
  let neverAny = false;
  let neverFull = false;
  function neverKeys(m, v, out) {
    for (const ln of String(v || '').slice(0, 1000).split('\n')) {
      const cs = T.canonStarts(ln);
      if (cs.c.length < 4) continue;
      T.addState(m, cs.c, cs.st, 0, out);
      T.addValue(m, ln, out);
    }
  }
  // (Brepper) What it held on the way there is known for a while too, here and at once to the background, for
  // the other frames of the tab: a page may repeat it late, or in another frame than the field's. So are, where
  // typed text is not recorded, the first letters typed anywhere.
  let trail = [];
  let neverTimer = 0;
  function noteTrail(v) {
    const now = T.trailOf(v, Date.now());
    if (!now.length) return;
    trail = T.trailOn(trail, now);
    neverAny = true;
    try { const p = chrome.runtime.sendMessage({ t: 'secret', trail: now }); if (p && p.catch) p.catch(() => {}); } catch (e) { /* gone */ }
  }
  function neverInput(f) {
    const m = T.memory(4000), v = secretValue(f);
    noteTrail(v);
    neverKeys(m, v, null);
    if (!m.size) return;             // emptied: the value before stays known
    neverLive.set(f, m);
    clearTimeout(neverTimer);
    neverTimer = setTimeout(neverCommitAll, 5000);
    if (neverLive.size > 64) for (const g of [...neverLive.keys()]) if (!g.isConnected) { neverCommit(g); neverLive.delete(g); }
  }
  // (Brepper) What stands in a secret field without a key pressed here: typed before this script came (Recall was
  // switched on, the extension loaded again), or put there by the page (a password it proposes).
  const neverStood = new WeakMap();  // field -> key of the value looked at last
  function neverStanding(f) {
    if (f.localName !== 'input' || f.type === 'hidden' || !f.value || f.value.length > 200) return;
    const k = T.key(f.value);
    if (neverStood.get(f) === k) return;
    neverStood.set(f, k);
    if (neverField(f)) neverInput(f);
  }
  const neverCopy = (t) => {
    const b = T.canon(t);
    if (!b) return false;
    if (neverFull || T.isCopy(memNever, t, b) || T.onTrail(trail, t, Date.now())) return true;
    for (const m of neverLive.values()) if (T.isCopy(m, t, b)) return true;
    return false;
  };
  function neverCommit(f) {
    const m = neverLive.get(f);
    if (!m) return;
    for (const kind of T.KINDS) for (const k of m[kind]) { if (!memNever[kind].has(k)) { if (memNever.size >= memNever.max) { memNever.full = true; break; } memNever[kind].add(k); memNever.size++; neverOut[kind].push(k); neverOut.n++; } }
    if (memNever.full && !neverFull) {
      // more secrets than the memory holds: this document follows the rules of v2.2 from now on
      neverFull = true;
      fieldsDirty = true;
      laterFields();
    }
  }
  function neverCommitAll() {
    if (!neverLive.size) return;
    for (const f of neverLive.keys()) neverCommit(f);
    if (!neverOut.n || stopped) return;
    const d = neverOut;
    neverOut = T.delta();
    postTyped({ t: 'typed', at: 0, first: 0, full: false, never: d });
  }
  const onNeverMoment = timed(function neverMoment(e) {
    if (!neverLive.size) return;
    if (e.type === 'keydown' && e.key !== 'Enter') return;
    if (e.type === 'visibilitychange' && document.visibilityState !== 'hidden') return;
    neverCommitAll();
  }, 'typing');
  function listenSecret() {
    const opts = { capture: true, passive: true };
    // (no beforeunload: a page with such a listener makes the browser wait for it before it navigates
    // away, which stalls the navigation while the document is busy)
    for (const ev of ['change', 'focusout', 'keydown', 'submit', 'pointerdown', 'pagehide']) addEventListener(ev, onNeverMoment, opts);
    document.addEventListener('visibilitychange', onNeverMoment, opts);
  }

  // ------------------------------------------------------------------ password and card fields
  // A document is not read at all while it shows a password field (one that is shown, see
  // fieldShown: a sign-in form folded away in a menu or a sign-up window waiting invisibly does
  // not count) or holds a payment-card field (autocomplete "cc-…", rendered or not); a card field
  // in any frame keeps every frame of the tab unread (the background is told). Exceptions:
  // password fields that all sit in one dialog laid over the page, together with a name field,
  // leave out that dialog only; and sign-in boxes on an otherwise public page (a forum thread with
  // a login box in its side column) leave out only the boxes, when every shown password field
  // stands in a box of its own: one that can be typed into and is not for a new password, with a
  // usable name field; the box is the field's form, or without a form the smallest element that
  // holds both fields, and besides them, check boxes and buttons it holds no field to type in or
  // choose from and no more than 300 characters of shown text. Anything else keeps the whole
  // document unread, and so do more than twenty password fields (without a search for boxes).
  const SENSITIVE_SEL = 'input[type="password" i],[autocomplete*="cc-" i]';
  // a name field: type e-mail, autocomplete username or email, or a name, id or label that reads
  // user, login, logon, sign-in, e-mail, Benutzer, Kennung, ident, OpenID or nick ("name",
  // "display name", "account", "member", "network" alone are not enough); never a search field
  const NAME_FIELD = 'input[type="email" i],input:not([type]),input[type="text" i],input[type="tel" i]';
  const NAME_WORDS = /user|login|log-?on|sign[-_ ]?in|e-?mail|benutzer|kennung|ident|openid|nick/i;
  function isNameField(f) {
    if ((f.getAttribute('type') || '').toLowerCase() === 'email') return true;
    if (/(^|\s)(username|email)(\s|$)/i.test(f.getAttribute('autocomplete') || '')) return true;
    if (kindOf(f) === 'search' || (f.getAttribute('role') || '').toLowerCase() === 'combobox') return false;
    let words = `${f.getAttribute('name') || ''} ${f.getAttribute('id') || ''} ${f.getAttribute('aria-label') || ''}`;
    if (f.labels) for (const l of f.labels) words += ' ' + (l.textContent || '').slice(0, 80);
    return NAME_WORDS.test(words);
  }
  // a name field makes a sign-in box only when it is shown and can be typed into (forms that change
  // a password carry a hidden user-name field)
  const nameFieldUsable = (f) => !f.matches(':disabled') && !f.readOnly && fieldShown(f) && isNameField(f) && !newValueField(f);
  // a field for a new address or name ("New e-mail", new_email, "neue E-Mail") belongs to a form that
  // changes the account of someone signed in, not to a sign-in box
  const NEW_WORD = /(?:^|[^a-z])(?:new|neue[nrs]?)(?:[^a-z]|$)|^new[A-Z]/;
  function newValueField(f) {
    let w = `${f.getAttribute('name') || ''} ${f.getAttribute('id') || ''} ${f.getAttribute('aria-label') || ''} ${f.getAttribute('placeholder') || ''}`;
    if (f.labels) for (const l of f.labels) w += ' ' + (l.textContent || '').slice(0, 80);
    return NEW_WORD.test(w) || NEW_WORD.test(w.toLowerCase());
  }
  const SEND_SEL = 'button,input[type="submit" i],input[type="image" i],[role="button"]';
  const sensitive = new Set();
  let signInBoxes = [];
  function isSensitive(el) {
    if (el.localName === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'password') return true;
    const ac = el.getAttribute('autocomplete');
    return !!ac && /(^|\s)cc-/i.test(ac);
  }
  function noteSensitiveIn(root) {
    const had = sensitive.size;
    if (root.nodeType === 1 && isSensitive(root)) sensitive.add(root);
    if (root.querySelectorAll) for (const el of root.querySelectorAll(SENSITIVE_SEL)) if (isSensitive(el)) sensitive.add(el);
    if (sensitive.size > had) for (const el of sensitive) if (isPassword(el)) wasPassword.add(el);
    if (sensitive.size > had && !cardTold && !fieldSearch && !readSecret) for (const el of sensitive) if (!isPassword(el)) { tellFields(true); break; }
    return sensitive.size > had;
  }
  const isPassword = (el) => el.localName === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'password';
  // The background learns, once the first search for fields is done, whether this document holds a
  // card field, and again when one comes later: a card field in any frame keeps the tab unread.
  let cardTold = false;
  let cardGone = false;             // the card field of this document went: see resume
  function tellFields(card) {
    if (card && readSecret && !neverFull) card = false;   // (v2.7) a card field keeps the tab unread no more
    if (card) cardTold = true;
    try { const p = chrome.runtime.sendMessage({ t: 'fields', card: !!card }); if (p && p.catch) p.catch(() => {}); } catch (e) { /* gone */ }
  }
  // The sign-in box of password field p, or null (see above).
  const OTHER_FIELD = 'input,textarea,select,[contenteditable]';
  const NOT_A_FIELD = /^(hidden|checkbox|submit|button|reset|image)$/;
  function signInBoxOf(p) {
    const named = (A) => {
      for (const f of A.querySelectorAll(NAME_FIELD)) if (f !== p && nameFieldUsable(f)) return f;
      return null;
    };
    let box = null;
    let name = null;
    if (p.form) { box = p.form; name = named(box); }
    else {
      for (let A = flatParent(p), d = 0; A && A.nodeType === 1 && d < 12 && !hardStop(A); A = flatParent(A), d++) {
        name = named(A);
        if (name) { box = A; break; }
      }
    }
    if (!box || !name) return null;
    boxName.set(box, name);
    for (const f of box.querySelectorAll(OTHER_FIELD)) {
      if (f === p || f === name) continue;
      if (f.localName === 'input' && NOT_A_FIELD.test((f.getAttribute('type') || '').toLowerCase())) continue;
      if (f.localName !== 'input' && f.localName !== 'textarea' && f.localName !== 'select' && !f.isContentEditable) continue;
      if (fieldShown(f)) return null;                 // another field to type in or choose from
    }
    return shownTextOver(box, 300) ? null : box;
  }
  const boxName = new WeakMap();      // sign-in box -> its name field
  // A page that knows the person shows no sign-in box: a password field there asks again for the
  // password of someone signed in (to change the e-mail address, to confirm an order), and the
  // document stays unread while it is there. The page knows the person when (a) the document holds
  // a way to sign out, shown or not: a link or button whose text, label or address says sign out,
  // log out, log off, abmelden or ausloggen, or (b) a name field of the box holds at the start a
  // value the page itself wrote (its value attribute; what the browser fills in is no attribute).
  const SIGN_OUT_TEXT = /\b(?:sign|log)[\s_-]?(?:out|off)\b|\b(?:abmelden|ausloggen)\b/i;
  const SIGN_OUT_ADDR = /(?:sign|log)[_-]?(?:out|off)(?![a-z])|abmelden|ausloggen/i;
  const SIGN_OUT_SEL = 'a,button,[role="button" i],[role="menuitem" i],input[type="submit" i],input[type="button" i],form[action]';
  let signOutSeen = { at: -1e9, yes: false };
  function signOutIn(root, budget) {
    for (const e of root.querySelectorAll(SIGN_OUT_SEL)) {
      if (--budget.n < 0) return false;
      const addr = e.getAttribute(e.localName === 'form' ? 'action' : 'href');
      if (addr && SIGN_OUT_ADDR.test(addr)) return true;
      if (e.localName === 'form') continue;
      const words = `${e.getAttribute('aria-label') || ''} ${e.getAttribute('title') || ''} ${e.localName === 'input' ? e.value : ''}`;
      if (SIGN_OUT_TEXT.test(words)) return true;
      const t = e.textContent;
      if (t && t.length <= 80 && SIGN_OUT_TEXT.test(t)) return true;
    }
    return false;
  }
  function signOutWay() {
    const now = performance.now();
    if (now - signOutSeen.at < 1000) return signOutSeen.yes;
    const budget = { n: 20000 };
    let yes = signOutIn(document, budget);
    if (!yes) for (const r of liveRoots()) { if (budget.n < 0 || (yes = signOutIn(r, budget))) break; }
    signOutSeen = { at: now, yes };
    return yes;
  }
  const pageWroteName = (box) => {
    const names = boxName.has(box) ? [boxName.get(box)] : [...box.querySelectorAll(NAME_FIELD)].filter(nameFieldUsable);
    return names.some((f) => NONBLANK.test(f.getAttribute('value') || ''));
  };
  const knowsPerson = (boxes) => boxes.some(pageWroteName) || signOutWay();
  // Does box hold more than limit characters of shown text? (bounded: a long box answers yes)
  function shownTextOver(box, limit) {
    const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    let n = 0, k = 0;
    for (let t = w.nextNode(); t; t = w.nextNode()) {
      if (++k > 3000) return true;
      if (!NONBLANK.test(t.data)) continue;
      const pe = t.parentElement;
      if (!pe || SKIP.has(pe.localName) || !pe.checkVisibility(VIS_OPTS)) continue;
      n += t.data.replace(/\s+/g, ' ').trim().length;
      if (n > limit) return true;
    }
    return false;
  }
  // A field is shown when it has a box and its computed visibility is visible (a sign-up window
  // waiting invisibly in the page does not count); a shown field counts also when it is disabled,
  // read-only or inert: it may show a masked secret.
  function fieldShown(el) {
    return el.getClientRects().length > 0 && getComputedStyle(el).visibility === 'visible';
  }
  // The dialog that holds element el (a dialog element, role dialog or alertdialog, aria-modal, a
  // popover), or null.
  function dialogOf(el) {
    for (let e = flatParent(el), d = 0; e && e.nodeType === 1 && d < 64; e = flatParent(e), d++) {
      const role = (e.getAttribute('role') || '').toLowerCase();
      if (e.localName === 'dialog' || role === 'dialog' || role === 'alertdialog' || e.getAttribute('aria-modal') === 'true'
        || e.hasAttribute('popover')) return e;
    }
    return null;
  }
  // Is dialog D laid over the page: in the top layer (a modal dialog, an open popover), or drawn
  // fixed or absolute, itself or by an element close around it?
  function laidOver(D) {
    try { if (D.matches(':modal') || D.matches(':popover-open')) return true; } catch (e) { /* older browser */ }
    for (let e = D, d = 0; e && e.nodeType === 1 && d < 6; e = flatParent(e), d++) {
      const pos = getComputedStyle(e).position;
      if (pos === 'fixed' || pos === 'absolute') return true;
    }
    return false;
  }
  // What the fields shown now allow: { doc: true } (the document is not read), or { box } (read all
  // but that box; null when there is none). A card field keeps the document unread, shown or not.
  // Password fields that all sit in one dialog laid over the page, with a name or e-mail field
  // there, leave out that dialog only (a sign-in or sign-up window): the page beneath is read as
  // it would be without it. Otherwise one password field with a name field beside it is a sign-in
  // box, left out alone; anything else keeps the document unread.
  const MAX_PASSWORDS = 20;
  function fieldState() {
    if (!sensitive.size) return { doc: false, boxes: [] };
    // (v2.7) documents with secret fields read: only the fields themselves stay out (input values are
    // never read as text; no field record, see neverField)
    if (readSecret && !neverFull) {
      for (const el of sensitive) if (!el.isConnected) sensitive.delete(el);
      return { doc: false, boxes: [] };
    }
    let passwords = 0;
    for (const el of sensitive) {
      if (!el.isConnected) { sensitive.delete(el); continue; }
      const password = el.localName === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'password';
      if (!password) return { doc: true };                 // a card field, shown or not
      passwords++;
    }
    if (passwords > MAX_PASSWORDS) return { doc: true };   // no search for boxes
    const act = deepActive();
    const on = [];
    for (const el of sensitive) if (el === act || fieldShown(el)) on.push(el);
    if (!on.length) return { doc: false, boxes: [] };
    const D = dialogOf(on[0]);
    if (D && on.every((el) => dialogOf(el) === D) && laidOver(D)) {
      for (const f of D.querySelectorAll(NAME_FIELD)) if (nameFieldUsable(f)) return knowsPerson([D]) ? { doc: true } : { doc: false, boxes: [D] };
    }
    // every shown password field must stand in a sign-in box of its own
    const boxes = [];
    for (const p of on) {
      if (p.readOnly || p.matches(':disabled') || /new-password/i.test(p.getAttribute('autocomplete') || '')) return { doc: true };
      const box = signInBoxOf(p);
      if (!box) return { doc: true };
      boxes.push(box);
    }
    if (boxes.length > 1) {
      for (const b of boxes) {
        let n = 0;
        for (const p of on) if (flatContains(b, p)) n++;
        if (n !== 1) return { doc: true };                // two password fields in one box
      }
    }
    if (knowsPerson(boxes)) return { doc: true };
    return { doc: false, boxes };
  }
  function setSignInBoxes(boxes) {
    const old = signInBoxes;
    if (boxes.length === old.length && boxes.every((b) => old.indexOf(b) >= 0)) return;
    signInBoxes = boxes;
    exclCache = new Map();
    // text read inside a new box before its password field appeared is dropped unsent
    const added = boxes.filter((b) => old.indexOf(b) < 0);
    if (added.length) {
      for (const r of [...recs.values()]) {
        if (r.sent) continue;
        const el = r.el && r.el.deref();
        if (el && added.some((b) => flatContains(b, el))) dropRecord(r);
      }
    }
    // text of a former box is read now
    for (const b of old) if (boxes.indexOf(b) < 0 && b.isConnected && !paused) subtreeQueue.push(makeWalk(b));
  }
  let fieldsDirty = false;           // a change may have shown or hidden a known field
  let fieldsLate = false;
  // A change of attributes looks at the known fields again at most every FIELD_EVERY_MS; until
  // then nothing is read or sent (true: wait).
  const FIELD_EVERY_MS = 250;
  let lastFieldCheck = -1e9;
  let fieldTimer = 0;
  const fieldsDue = timed(function fieldsDue() {
    fieldTimer = 0;
    if (stopped) return;
    if (fieldsDirty) checkFields();
    if (hasWork()) schedulePump();
    if (dirtyRecs.size) scheduleFlush();
  }, 'fields');
  function fieldsNow() {
    if (!fieldsDirty) return false;
    const wait = lastFieldCheck + FIELD_EVERY_MS - performance.now();
    if (wait > 0) {
      if (!fieldTimer) fieldTimer = setTimeout(fieldsDue, wait + 1);
      return true;
    }
    return checkFields();
  }
  function laterFields() {
    if (fieldsLate) return;
    fieldsLate = true;
    later(() => { fieldsLate = false; fieldsNow(); });
  }
  function checkFields() {
    fieldsDirty = false;
    lastFieldCheck = performance.now();
    const st = fieldState();
    // the card field this document reported is gone: the background lets the tab read again
    if (cardTold) {
      let card = false;
      for (const el of sensitive) if (el.isConnected && !isPassword(el)) { card = true; break; }
      if (!card) { cardTold = false; cardGone = true; tellFields(false); }
    }
    if (st.doc) {
      if (paused !== 'field' && !stopped && started) pauseFor('field');
      return true;
    }
    setSignInBoxes(st.boxes);
    if (paused === 'field') resume();
    return false;
  }

  // ------------------------------------------------------------------ work queue
  const blockQueue = new Map();     // block -> time of the change that queued it (null: not a change)
  const subtreeQueue = [];          // added subtrees to search for blocks
  const linkRecheck = new Set();    // recorded blocks whose link may have changed
  const textJobs = new Map();       // block -> unfinished text job (very long blocks)
  let firstPass = null;
  let firstPassDone = false;
  let firstPassStartedAt = 0;

  // Changed nodes whose block is found later: in a large batch of changes the page's styles are
  // not yet worked out, and asking for them there would make the page's own task long.
  const nodeQueue = new Map();      // node -> time of the change
  const queueNode = (n, changedAt) => { if (n) nodeQueue.set(n, changedAt); };
  function takeNodes() {
    for (const [n, at] of nodeQueue) {
      nodeQueue.delete(n);
      if (n.isConnected) queueBlock(n.nodeType === 1 ? blockOf(n) : boxAncestor(n), at);
    }
  }
  function queueBlock(B, changedAt) {
    if (!B || B.nodeType !== 1) return;
    const had = blockQueue.get(B);
    blockQueue.set(B, changedAt === undefined ? (had === undefined ? null : had) : changedAt);
  }

  // One odd element must not stop the reading: a failure is counted and costs that block's link
  // (never a wrong one) or, at worst, that block.
  function processBlock(B, how, changedAt) {
    if (paused || stopped) return;
    try {
      if (!B.isConnected) { fromPool(B); textJobs.delete(B); return; }
      if (excludedFlat(B) || isBornBlocked(B)) { fromPool(B); return; }
      if (!B.checkVisibility(VIS_OPTS) || getComputedStyle(B).contentVisibility === 'hidden') { toPool(B, [B]); return; }
      if (revealCheck && revealedWhileBlocked(B)) { bornBlocked(B); blockedBornAny = true; fromPool(B); return; }
      let job = textJobs.get(B);
      if (!job || how !== 'job') job = newTextJob(B);
      if (!stepText(job, 6000)) { textJobs.set(B, job); return; }   // a very long block: goes on later
      textJobs.delete(B);
      // a hidden part shown now may be a block of its own (a head line drawn as a flex box once
      // the page is scrolled): its text is not B's, it is searched for blocks
      const was = pool.get(B);
      if (was) for (const p of was) if (p !== B && p.isConnected && job.hidden.indexOf(p) < 0) subtreeQueue.push(makeWalk(p));
      if (job.hidden.length) toPool(B, job.hidden); else fromPool(B);
      const parts = job.parts;
      if (!parts.length) return;
      if (job.struck.length) struckOf.set(B, job.struck); else struckOf.delete(B);
      if (neverAny && parts.some(neverCopy)) return;     // (v2.7) what was typed into a secret field
      const tc = typedCheck(B, parts, how === 'released' ? null : changedAt);
      let mark;
      if (tc === 'typed') {
        typedOut(parts);
        if (!markTyped) return;
        // (v2.7) recorded, marked as a copy (no mark once the memory overflowed)
        if (!memOff) mark = 'copy';
      }
      if (tc === 'zone' || tc === 'hold') { hold(B, tc); return; }
      let r = NO_LINK;
      try { r = resolve(B); } catch (e) { failed('link', e); r = NO_LINK; }
      if (r.pending) { linkRecheck.add(B); r = NO_LINK; }
      commit(B, parts, r.link, r.kind, how === 'first', mark);
    } catch (e) { failed('read', e); }
  }

  // Flat walk over a subtree; calls onBlock once for every block that holds a non-blank text node.
  function makeWalk(root) {
    return { root, stack: [[root.nodeType === 1 ? [root] : Array.from(root.childNodes), 0]], done: new Set() };
  }
  // a walk over the nodes a change added under parent (each with what is below it)
  const makeWalkOver = (parent, nodes) => ({ root: parent, stack: [[nodes, 0]], done: new Set() });
  function stepWalk(w, deadline, onBlock) {
    if (w.root.nodeType === 1 && !w.root.isConnected) return true;
    if (w.root.nodeType === 11 && !(w.root.host && w.root.host.isConnected)) return true;
    const stack = w.stack;
    let n = 0;
    while (stack.length) {
      if ((++n & 31) === 0 && performance.now() > deadline) return false;
      const top = stack[stack.length - 1];
      if (top[1] >= top[0].length) { stack.pop(); continue; }
      const node = top[0][top[1]++];
      if (node.nodeType === 3) {
        if (!NONBLANK.test(node.data)) continue;
        const B = boxAncestor(node);
        if (B && !w.done.has(B)) {
          w.done.add(B); onBlock(B);
          if (paused || stopped) return true;
          // one block can take long (the first look at a large unit around it): the time is
          // checked after every block, not only every few nodes
          if (performance.now() > deadline) return false;
        }
      } else if (node.nodeType === 1) {
        const ln = node.localName;
        if (ln === 'input' && isSensitive(node)) { sensitive.add(node); if (checkFields()) return true; }
        if (excludedSelf(node)) continue;
        if (ln.indexOf('-') > 0 && !node.matches(':defined')) noteUndefined(node);
        if (stack.length < FLAT_DEPTH) stack.push([flatChildren(node), 0]);
      }
    }
    return true;
  }

  let pumpScheduled = false;
  let pumping = false;
  const hasWork = () => unitQueue.length > 0 || blockQueue.size > 0 || nodeQueue.size > 0 || subtreeQueue.length > 0
    || linkRecheck.size > 0 || textJobs.size > 0 || firstPass !== null;

  // One slice of work. Changed blocks first (a recycling list may replace a row a frame later),
  // then added subtrees and long blocks; the first pass always gets its share of every idle slice;
  // link rechecks get a bounded share.
  function pump(budgetMs, idle) {
    if (pumping || stopped || scans.length) return;
    if (fieldsNow() || paused) return;
    pumping = true;
    const t0 = performance.now();
    const deadline = t0 + budgetMs;
    newSlice();
    try {
      takeUnits(deadline);
      takeNodes();
      if (idle && firstPass) runFirstPass(t0 + budgetMs * 0.5);
      for (const [B, at] of blockQueue) {
        blockQueue.delete(B);
        processBlock(B, at === 'released' ? 'released' : 'change', typeof at === 'number' ? at : null);
        if (performance.now() > deadline || paused) break;
      }
      // (in idle time only: there the page's layout is fresh, and asking for places costs nothing)
      if (idle && subtreeQueue.length > windowSortedAt + 64) windowFirst();
      else if (subtreeQueue.length < windowSortedAt) windowSortedAt = subtreeQueue.length;
      while (subtreeQueue.length && performance.now() < deadline && !paused) {
        if (!stepWalk(subtreeQueue[0], deadline, (B) => processBlock(B, 'change', performance.now()))) break;
        subtreeQueue.shift();
      }
      for (const B of textJobs.keys()) {
        if (performance.now() > deadline || paused) break;
        processBlock(B, 'job', null);
      }
      if (idle) {
        const linkDeadline = Math.min(deadline, performance.now() + budgetMs * 0.25);
        for (const B of linkRecheck) {
          if (performance.now() > linkDeadline || paused) break;
          linkRecheck.delete(B);
          if (B.isConnected && elRec.has(B)) processBlock(B, 'recheck', null);
        }
        if (firstPass && performance.now() < deadline) runFirstPass(deadline);
      }
    } finally {
      pumping = false;
    }
    if (dirtyRecs.size) scheduleFlush();
    if (hasWork()) schedulePump();
  }
  // Text in or near the window first: of a long run of added subtrees (a list put in at once), the
  // ones on the screen and a screen around it go to the front of the queue. The roots stand in
  // document order, which is mostly the order down the page: a binary search finds the first one
  // that reaches into the window (a wrong guess on a page of columns costs only the order).
  let windowSortedAt = 0;
  function windowFirst() {
    const q = subtreeQueue;
    const H = innerHeight || 800;
    const rect = (w) => (w.root.nodeType === 1 && w.root.isConnected ? w.root.getBoundingClientRect() : null);
    let lo = 0, hi = q.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      const r = rect(q[mid]);
      if (!r || r.bottom < -H) lo = mid + 1; else hi = mid;
    }
    if (lo > 0) {
      let end = lo;
      while (end < q.length && end - lo < 400) {
        const r = rect(q[end]);
        if (r && r.top > 2 * H) break;
        end++;
      }
      if (end > lo) q.unshift(...q.splice(lo, end - lo));
    }
    windowSortedAt = q.length;
  }
  function runFirstPass(deadline) {
    if (!firstPass || paused) return;
    if (!stepWalk(firstPass, deadline, (B) => processBlock(B, 'first', null))) return;
    if (paused) return;
    firstPass = null;
    firstPassDone = true;
    revealCheck = false;
    stats.firstPassMs = Math.round(performance.now() - firstPassStartedAt);
    scheduleFlush(0);
    scheduleSweep(1500);
  }

  const idle = (cb) => (typeof requestIdleCallback === 'function'
    ? requestIdleCallback(cb, { timeout: 200 }) : setTimeout(() => cb(null), 16));
  // The capture's share of the page's thread: over any stretch of time its tasks take at most
  // half of it. A slice of reading waits until the capture's work since the last slice began (the
  // reading and all else it did meanwhile) is at most SHARE of the time since then; the pace of
  // reading follows from that and from the cost of a block.
  const SHARE = 0.4;
  let sliceAt = 0;                 // when the last slice of reading began
  let sliceBusy = 0;               // stats.totalMs then
  function shareWait() {
    if (!sliceAt) return 0;
    const wait = (stats.totalMs - sliceBusy) / SHARE - (performance.now() - sliceAt);
    return wait > 1 ? Math.min(wait, 2000) : 0;
  }
  function schedulePump() {
    if (pumpScheduled || stopped || paused) return;
    pumpScheduled = true;
    idle(timed(function slice(dl) {
      pumpScheduled = false;
      const wait = shareWait();
      if (wait > 0) {
        pumpScheduled = true;
        setTimeout(() => { pumpScheduled = false; schedulePump(); }, wait);
        return;
      }
      sliceAt = performance.now();
      sliceBusy = stats.totalMs;
      if (restyled) {
        // the page's styles are being worked out anew: the slice waits for the next frame
        const t = performance.now();
        if (!restyleWaitSince) restyleWaitSince = t;
        if (t - restyleWaitSince < RESTYLE_WAIT) {
          if (!restyleWaiting) { restyleWaiting = true; setTimeout(restyleDrawnLate, RESTYLE_WAIT); }
          return;
        }
      }
      restyleWaitSince = 0;
      const left = dl && dl.timeRemaining ? dl.timeRemaining() : 8;
      pump(Math.max(5, Math.min(12, left)), true);
    }, 'reading'));
  }

  // ------------------------------------------------------------------ changes
  const MO_OPTIONS = {
    childList: true, subtree: true, characterData: true, attributes: true,
    attributeFilter: ['class', 'style', 'hidden', 'open', 'aria-hidden', 'aria-expanded', 'href', 'datetime',
      'title', 'aria-label', 'slot', 'contenteditable', 'role', 'id', 'type', 'autocomplete', 'disabled', 'readonly',
      'inert'],
  };
  const LINK_ATTRS = new Set(['href', 'datetime', 'title', 'aria-label', 'role', 'id']);
  let lastRemovalAt = 0;          // time of the last removal of elements (content being replaced)
  // A style sheet put in, taken out or changed, or a new class or style on the page's root or body,
  // makes the browser work out the styles and the layout of the whole page before it can answer a
  // question about a place or a style; whoever asks first pays for it. Until the page has drawn its
  // next frame, nothing is read (see schedulePump): on a large page that work would fall into the
  // capture's task. The wait is bounded, for a page that restyles itself frame after frame.
  const RESTYLE_WAIT = 400;       // ms reading waits at most for the page to draw a style change
  let restyled = false;
  let restyleWaiting = false;     // a slice of reading gave way and waits for the frame
  let restyleWaitSince = 0;
  function noteRestyle() {
    if (restyled) return;
    restyled = true;
    requestAnimationFrame(() => setTimeout(restyleDrawn, 0));
  }
  function restyleDrawn() {
    restyled = false;
    if (restyleWaiting) { restyleWaiting = false; schedulePump(); }
  }
  // (no frame comes in a tab in the background: reading goes on after the bounded wait)
  function restyleDrawnLate() {
    if (restyleWaiting) { restyleWaiting = false; schedulePump(); }
  }
  const sheetNode = (n) => n.nodeType === 1 && (n.localName === 'style'
    || (n.localName === 'link' && /stylesheet/i.test(n.getAttribute('rel') || '')));
  // (in the observer's callback, right after the page's change, before any task of the capture;
  // a very long batch is the parser's or a rendering's and is not looked through)
  function lookForRestyle(records) {
    if (restyled || records.length > 512) return;
    const root = document.documentElement, body = document.body;
    for (const m of records) {
      const t = m.target;
      if (m.type === 'attributes') {
        if ((t === root || t === body) && (m.attributeName === 'class' || m.attributeName === 'style')) { noteRestyle(); return; }
      } else if (m.type === 'characterData') {
        if (t.parentNode && t.parentNode.localName === 'style') { noteRestyle(); return; }
      } else {
        if (t.localName === 'style') { noteRestyle(); return; }
        const add = m.addedNodes, rem = m.removedNodes;
        for (let i = 0; i < add.length && i < 8; i++) if (sheetNode(add[i])) { noteRestyle(); return; }
        for (let i = 0; i < rem.length && i < 8; i++) if (sheetNode(rem[i])) { noteRestyle(); return; }
      }
    }
  }

  // A change at node n: units around it forget what they worked out; when the change can alter a
  // link (links added, removed or changed; a link shown or hidden), the blocks whose walk went
  // through those units read their link again.
  function unitsChanged(n, linkRelevant, styleEl) {
    for (let p = n && n.nodeType === 1 ? n : n && flatParent(n), d = 0; p && p.nodeType === 1 && d < 80; p = flatParent(p), d++) {
      stampMemo.delete(p);
      entryMemo.delete(p);
      threadMemo.delete(p);
      liftMemo.delete(p);
      tokenMemo.delete(p);
      const m = unitMemo.get(p);
      if (m) {
        let relevant = linkRelevant;
        if (!relevant && styleEl && m.done) relevant = m.hiddenLinks || (m.anchors || []).some((a) => a === styleEl || styleEl.contains(a));
        if (!styleEl || relevant) unitMemo.delete(p);
        if (relevant) {
          const s = walkedBy.get(p);
          if (s) { for (const B of s) if (B.isConnected) linkRecheck.add(B); walkedBy.delete(p); }
        }
      }
      if (hardStop(p)) break;
    }
  }
  const holdsLink = (n) => n.nodeType === 1 && (n.localName === 'a' || !!n.querySelector('a[href]'));
  // Units around changed nodes, for a large batch of changes: their cached findings are dropped in
  // the next slice of work, before any block is read again, not in the change callback itself.
  const unitQueue = [];
  function takeUnits(deadline) {
    let i = 0;
    while (i < unitQueue.length) {
      const [n, linky, styleEl] = unitQueue[i++];
      unitsChanged(n, linky, styleEl);
      if ((i & 15) === 0 && performance.now() > deadline) break;
    }
    unitQueue.splice(0, i);
  }

  const SMALL_BATCH = 64;           // change records read at once; a larger batch is a page rendering
                                    // a new part, read in idle time
  // The observer's callback runs inside the page's own task: it only checks the address and notes
  // the change lists; the work happens in a task of its own, posted right after, or in the
  // browser's next frame callback when that comes first (a change made in a scroll handler is
  // then read in the same frame, before a recycling list reuses the row).
  let moLists = [];
  let moPosted = false;
  let moFrame = 0;
  const moChan = new MessageChannel();
  function markBlocked(records) {
    // what appears while the address is blocked belongs to it, also after a move back
    for (const m of records) {
      if (m.type === 'childList') for (const n of m.addedNodes) bornBlocked(n.nodeType === 1 || n.nodeType === 3 ? n : m.target);
      else if (m.type === 'characterData') bornBlocked(m.target);
    }
  }
  function onMutations(records) {
    if (stopped || !started) return;
    checkAddress();
    if (paused === 'address' || paused === 'denied') { markBlocked(records); return; }
    // what appears while a card field is in the tab (in this document or in another frame) stays
    // unread when the field is gone, as text shown under a blocked address does. A frame taken out
    // of this document may have been the card's: what comes with it and after it waits for the
    // background's answer, asked at once (read if the field went with that frame).
    if (paused === 'field' && cardTold) markBlocked(records);
    else if (paused === 'tab') {
      const cut = cardPending ? 0 : frameLeft(records);
      if (cut < 0) markBlocked(records);
      else {
        if (!cardPending) { markBlocked(records.slice(0, cut)); cardPending = []; cardAsked = 0; askAgainSoon(0); }
        keepPending(records.slice(cut));
      }
    }
    if (!moLists.length) moAt = Date.now();
    moLists.push(records);
    lookForRestyle(records);
    fieldText.added = true;
    if (!moPosted) { moPosted = true; moChan.port2.postMessage(0); }
    if (!moFrame) moFrame = requestAnimationFrame(onMoFrame);
  }
  let moAt = 0;                   // when the oldest change waiting to be worked through came
  function onMoFrame() { moFrame = 0; if (moLists.length) workMutations(); }
  moChan.port1.onmessage = () => {
    moPosted = false;
    if (moFrame) { cancelAnimationFrame(moFrame); moFrame = 0; }
    if (moLists.length) workMutations();
  };
  const workMutations = timed(function mutations() {
    const lists = moLists;
    moLists = [];
    if (stopped || !started || !lists.length) return;
    const records = lists.length === 1 ? lists[0] : [].concat(...lists);
    checkAddress();
    if (paused === 'address' || paused === 'denied') { markBlocked(records); return; }
    // fields first: a password or card field that arrives stops the reading before anything
    // that arrived with it is read. The look goes in slices of elements; until it is done nothing
    // is read or sent (see pump and flush).
    scans.push({ records, i: 0, j: 0, changed: false, at: moAt });
    if (scans.length === 1) runScans();
  }, 'changes');
  const scans = [];
  const runScansLate = () => runScans();
  function runScans() {
    const deadline = performance.now() + SLICE_SHARE;
    while (scans.length) {
      const sc = scans[0];
      if (!scanFields(sc, deadline)) { later(runScansLate); return; }
      scans.shift();
      afterScan(sc);
      if (stopped || paused) { if (paused !== 'field') scans.length = 0; }
      if (scans.length && performance.now() > deadline) { later(runScansLate); return; }
    }
  }
  function scanFields(sc, deadline) {
    const list = sc.records;
    for (; sc.i < list.length; sc.i++, sc.j = 0) {
      const m = list[sc.i];
      if (m.type === 'childList') {
        const added = m.addedNodes;
        if (added.length > 64) {
          // many elements at once: one search below their parent
          if (sc.j === 0 && m.target.querySelectorAll && noteSensitiveIn(m.target)) sc.changed = true;
          if (sc.j === 0) for (const n of added) if (frameIn(n)) { frameAddedAt = sc.at; break; }
          sc.j = 1;
        } else {
          for (; sc.j < added.length; sc.j++) {
            const n = added[sc.j];
            if (n.nodeType === 1 && (isSensitive(n) || (n.firstElementChild && n.querySelector(SENSITIVE_SEL)))) { noteSensitiveIn(n); sc.changed = true; }
            if (frameIn(n)) frameAddedAt = sc.at;
          }
        }
      } else if (m.type === 'attributes' && (m.attributeName === 'type' || m.attributeName === 'autocomplete')) {
        if (isSensitive(m.target)) { sensitive.add(m.target); if (isPassword(m.target)) wasPassword.add(m.target); }
        sc.changed = true;
      } else if (m.type === 'attributes' && sensitive.size) fieldsDirty = true;
      if ((sc.i & 15) === 15 && performance.now() > deadline) { sc.i++; sc.j = 0; return sc.i >= list.length; }
    }
    return true;
  }
  // A frame put into the document: until it has said whether it holds a card field, what this
  // document reads waits for it as text at load waits for the page's frames (the background holds
  // a batch that names the time; see onBatch there).
  let frameAddedAt = 0;
  const FRAME_WAIT = 1500;        // ms, the limit at load in the background
  const frameIn = (n) => n.nodeType === 1 && (n.localName === 'iframe' || n.localName === 'frame'
    || (!!n.firstElementChild && !!n.querySelector('iframe,frame')));
  function afterScan(sc) {
    const records = sc.records;
    if (stopped) return;
    // a known field that left the page, or a change of class or style that may show or hide one:
    // looked at before the next block is read (see pump), not here, where asking for styles would
    // make the page's own task long
    if (!fieldsDirty && sensitive.size) for (const el of sensitive) if (!el.isConnected) { fieldsDirty = true; break; }
    if (sc.changed) { if (checkFields()) return; }
    if (paused === 'field') { if (fieldsDirty) laterFields(); return; }
    if (paused) return;
    lookForEcho(records);
    if (taskBusy() || lateJobs.length) { later(readMutations, records); return; }
    readMutations(records);
  }
  function readMutations(records) {
    if (stopped || paused) return;
    const now = performance.now();
    const seenTargets = new Set();
    let many = false;               // a change that put in or took out very many elements
    const changed = records.length > SMALL_BATCH ? (n, linky, styleEl) => { unitQueue.push([n, linky, styleEl]); } : unitsChanged;
    for (let i = 0; i < records.length; i++) {
      // a long batch is read in shares: the rest after a share goes on in a task of its own
      if ((i & 63) === 63 && i + 1 < records.length && performance.now() - now > SLICE_SHARE) { later(readMutations, records.slice(i)); break; }
      const m = records[i];
      const t = m.target;
      if (m.type === 'characterData') {
        queueNode(t, now);
        // text changed after a blocked phase ended is read (see readAfterBlock)
        if (revealCheck && t.parentElement) { addedAfter.add(t.parentElement); const b = blockOf(t.parentElement); if (b) addedAfter.add(b); }
        const inLink = t.parentElement && t.parentElement.closest('a');
        if (!seenTargets.has(t.parentNode) || inLink) { seenTargets.add(t.parentNode); changed(t, !!inLink, null); }
      } else if (m.type === 'childList') {
        if (t.nodeType === 1) queueNode(t, now);
        else if (t.nodeType === 11 && t.host) queueNode(t.host, now);
        let linky = false;
        const added = m.addedNodes;
        if (revealCheck) for (const n of added) addedAfter.add(n);
        if (added.length > 64) {
          // many elements at once (a list put in by one call): one walk over all of them, the
          // question for links asked once
          subtreeQueue.push(makeWalkOver(t, Array.from(added)));
          linky = !!(t.querySelector && t.querySelector('a[href]'));
          many = true;
        } else {
          for (const n of added) {
            if (n.nodeType === 3) { if (NONBLANK.test(n.data)) queueNode(n, now); }
            else if (n.nodeType === 1) { subtreeQueue.push(makeWalk(n)); if (!linky && holdsLink(n)) linky = true; }
          }
        }
        const removed = m.removedNodes;
        if (removed.length > 64) { lastRemovalAt = Date.now(); linky = true; many = true; }
        else for (const n of removed) {
          if (n.nodeType === 1) { lastRemovalAt = Date.now(); if (!linky && holdsLink(n)) linky = true; }
        }
        const tt = t.nodeType === 11 ? t.host : t;
        if (tt && (linky || !seenTargets.has(tt))) { seenTargets.add(tt); changed(tt, linky, null); }
      } else if (m.type === 'attributes' && t.nodeType === 1) {
        const a = m.attributeName;
        if (a === 'class' || a === 'id' || a === 'role') shapeCache.delete(t);
        if (LINK_ATTRS.has(a)) { changed(t, true, null); continue; }
        if (a === 'type' || a === 'autocomplete' || a === 'disabled' || a === 'readonly' || a === 'inert') continue;
        if (a === 'slot') { const s = assignedSlotOf(t); if (s) queueBlock(boxAncestor(s), now); continue; }
        if (a === 'contenteditable' || a === 'aria-hidden' || a === 'open') {
          subtreeQueue.push(makeWalk(t));
          queueNode(t, now);
          continue;
        }
        // class, style, hidden, aria-expanded: may reveal text that was hidden, or show or hide a link
        poolTouch(t, a !== 'style');
        if (!seenTargets.has(t)) { seenTargets.add(t); changed(t, false, t); }
      }
    }
    // Small changes are read at once, while the changed state is on screen (a recycling list may
    // replace it a frame later); larger ones, and any change while the page's styles are being
    // worked out anew (see noteRestyle), go on in idle time, once the page has drawn them (a style
    // asked for before that would make the browser work out the styles of every new element
    // inside the capture's task).
    if (records.length <= SMALL_BATCH && !many && !restyled && (nodeQueue.size || blockQueue.size || subtreeQueue.length) && !taskBusy() && !fieldsDirty) pump(4, false);
    if (hasWork()) schedulePump();
  }

  const onSlotChangeTimed = timed(function slotChange(e) {
    if (stopped || paused) return;
    const s = e.target;
    if (!s || s.localName !== 'slot') return;
    for (const n of indexSlot(s)) {
      if (n.nodeType === 1) subtreeQueue.push(makeWalk(n));
      else if (n.nodeType === 3) queueBlock(boxAncestor(n), performance.now());
    }
    queueBlock(boxAncestor(s), performance.now());
    unitsChanged(s, true, null);
    schedulePump();
  }, 'slot change');

  // ------------------------------------------------------------------ shadow roots attached later
  // Without any script in the page's world, a shadow root attached later is found when its host is
  // added (the walk of the added subtree), when an undefined custom element becomes defined (a
  // quick check while such elements exist), when a host comes into view, and by the sweep.
  const undefinedHosts = new Set();
  let undefTimer = 0;
  let undefIdle = 0;
  function noteUndefined(el) {
    if (undefinedHosts.size >= 4000) return;
    undefinedHosts.add(el);
    if (!undefTimer && !stopped) undefTimer = setTimeout(timed(checkUndefined, 'custom elements'), 250);
  }
  function checkUndefined() {
    undefTimer = 0;
    if (stopped) return;
    let found = false;
    for (const el of undefinedHosts) {
      if (!el.isConnected) { undefinedHosts.delete(el); continue; }
      if (!el.matches(':defined')) continue;
      undefinedHosts.delete(el);
      if (hostFound(el)) found = true; else watchHost(el);
    }
    undefIdle = found ? 0 : undefIdle + 1;
    if (undefinedHosts.size && !stopped) undefTimer = setTimeout(timed(checkUndefined, 'custom elements'), undefIdle > 8 ? 2000 : 250);
    if (hasWork()) schedulePump();
  }
  function hostFound(el) {
    const had = hostRoot.get(el);
    const r = rootOf(el);
    if (r && r !== had) {
      if (!paused) { subtreeQueue.push(makeWalk(r)); queueBlock(blockOf(el), performance.now()); unitsChanged(el, true, null); }
      return true;
    }
    return false;
  }
  let hostIO = null;
  let hostWatched = 0;
  function watchHost(el) {
    if (!hostIO || hostWatched > 2000 || hostRoot.has(el)) return;
    hostWatched++;
    hostIO.observe(el);
  }
  const onHostInView = timed(function hostInView(entries) {
    for (const e of entries) {
      if (!e.isIntersecting) continue;
      hostIO.unobserve(e.target);
      hostWatched--;
      hostFound(e.target);
    }
    if (hasWork()) schedulePump();
  }, 'shadow host in view');

  // ------------------------------------------------------------------ the sweep
  // A slow walk over the whole flat tree in idle slices: finds shadow roots attached without any
  // other change, slots that changed, and text that became visible without a change to the page
  // (hover, animation, CSS-only toggles out of view); lets go of what left the page.
  let sweep = null;
  let sweepDelay = 1500;
  let sweepFound = false;
  let sweepTimer = 0;
  function scheduleSweep(ms) {
    clearTimeout(sweepTimer);
    if (stopped) return;
    sweepTimer = setTimeout(() => idle(timed(runSweep, 'sweep')), ms === undefined ? sweepDelay : ms);
  }
  function runSweep(dl) {
    if (stopped) return;
    if (paused || firstPass) { scheduleSweep(); return; }
    if (!sweep) { sweep = { stack: [document.documentElement], pool: null }; sweepFound = false; }
    newSlice();
    const left = dl && dl.timeRemaining ? dl.timeRemaining() : 6;
    const deadline = performance.now() + Math.max(3, Math.min(8, left));
    const st = sweep.stack;
    let n = 0;
    while (st.length) {
      if ((++n & 63) === 0 && performance.now() > deadline) { idle(timed(runSweep, 'sweep')); return; }
      const node = st.pop();
      if (!node) continue;
      if (node.nextElementSibling) st.push(node.nextElementSibling);
      const ln = node.localName;
      if (SKIP.has(ln)) { if (ln === 'input' && isSensitive(node)) sensitive.add(node); continue; }
      if (canHost(node)) {
        if (!hostRoot.has(node) && hostFound(node)) sweepFound = true;
        const r = hostRoot.get(node);
        if (r && r.firstElementChild) st.push(r.firstElementChild);
      }
      if (ln === 'slot') {
        const before = nodesOfSlot.get(node);
        const now = indexSlot(node);
        if (before && (before.length !== now.length || now.some((x, i) => x !== before[i]))) {
          sweepFound = true; subtreeQueue.push(makeWalk(node));
        }
      }
      if (node.firstElementChild) st.push(node.firstElementChild);
    }
    // the hidden pool, all of it, in slices
    if (!sweep.pool) sweep.pool = [...pool.keys()];
    while (sweep.pool.length) {
      if (performance.now() > deadline) { idle(timed(runSweep, 'sweep')); return; }
      const B = sweep.pool.pop();
      if (!B.isConnected) { fromPool(B); continue; }
      if (pool.has(B) && poolChanged(B)) { queueBlock(B); sweepFound = true; }
    }
    sweep = null;
    pruneRoots();
    releaseText();
    checkFields();
    sweepDelay = sweepFound ? 1500 : Math.min(sweepDelay * 1.6, 10000);
    if (hasWork()) schedulePump();
    scheduleSweep();
  }
  // Records already sent whose element left the page or shows another text now are not compared
  // with anything again: of each only its key of fixed size is kept (the background knows the same
  // text with the same link under the same address as one block when it comes again). Looked at
  // in slices, going on where the last look stopped; only the newest GONE_KEEP of these keys are
  // kept.
  const GONE_KEEP = 3000;
  let releaseIt = null;
  let goneCount = 0;
  function releaseText() {
    if (!releaseIt) { releaseIt = recs.values(); goneCount = 0; }
    const t0 = performance.now();
    for (let k = 1; ; k++) {
      const x = releaseIt.next();
      if (x.done) { releaseIt = null; break; }
      const r = x.value;
      if (r.text === null) { goneCount++; continue; }
      if (!r.sent || dirtyRecs.has(r.id)) continue;
      // gone: its element left the page, or shows another text now
      const el = r.el && r.el.deref();
      const ids = el && el.isConnected ? elRec.get(el) : null;
      if (!ids || ids.indexOf(r.id) < 0) { recs.set(r.id, { id: r.id, key: keyOf(r), sent: true, text: null, el: null, order: '' }); goneCount++; }
      if ((k & 255) === 0 && performance.now() - t0 > SLICE_SHARE) return;
    }
    if (goneCount > GONE_KEEP) {
      let drop = goneCount - GONE_KEEP;
      for (const r of recs.values()) {
        if (r.text !== null || dirtyRecs.has(r.id)) continue;
        dropRecord(r);
        if (--drop <= 0) break;
      }
    }
  }

  // Interactions and finished transitions may reveal text without any change to the page: the
  // hidden blocks in view are checked (only the parts that hide their text).
  let lastNudge = 0;
  const nudge = timed(function nudge(e) {
    if (stopped || paused) { if (paused === 'field') { fieldsDirty = true; laterFields(); } return; }
    if (e && (e.type === 'keyup' || e.type === 'keydown') && fieldOfEvent(e)) return;   // typing reveals nothing
    if (e && (e.type === 'click' || e.type === 'keydown')) inputs++;
    if (e && (e.type === 'click' || e.type === 'focusin')) checkFields();
    // a transition or animation (a fade-in) may reveal hidden text below the element that moves, in
    // view or not: looked at a moment after it starts (its text is then no longer transparent) and
    // when it ends
    if (e && FADE_EVENTS.includes(e.type)) {
      const el = e.composedPath ? e.composedPath()[0] : e.target;
      if (el && el.nodeType === 1) poolTouch(el, false);
    }
    // a new size of the viewport (a frame laid out only after its first look, a layout for another
    // width) may have revealed hidden text anywhere: all of the hidden blocks are checked
    if (e && e.type === 'resize') { poolTouch(document.documentElement, false); return; }
    if (taskBusy()) { if (!nudgeLate) { nudgeLate = true; later(nudgeRest, e && e.type); } return; }
    nudgeRest(e && e.type);
  }, 'interaction');
  let nudgeLate = false;
  function nudgeRest(type) {
    nudgeLate = false;
    if (stopped || paused) return;
    const t = performance.now();
    if (t - lastNudge < 100 && type && type !== 'click') return;
    lastNudge = t;
    if ((type === 'click' || type === 'scrollend' || type === 'keyup') && sweepDelay > 1500) { sweepDelay = 1500; scheduleSweep(); }
    newSlice();
    for (const B of poolInView) if (B.isConnected && poolChanged(B)) queueBlock(B);
    if (blockQueue.size) schedulePump();
  }

  // ------------------------------------------------------------------ address
  // The page address a block is rendered under. Noticed without any script in the page's world:
  // the Navigation API where there is one, back/forward events, and a look at location on every
  // batch of changes and once a second.
  let lastHref = location.href;
  // The top document tells the background how it reads its own bare fragment (a route or a place on
  // the page): only the document knows its elements, and the frames follow it.
  function tellRoute(href) {
    if (!IS_TOP) return;
    const i = href.indexOf('#');
    if (i < 0 || !/^[a-z][\w.-]*(?:[/?]|$)/i.test(href.slice(i + 1))) return;
    try { const p = chrome.runtime.sendMessage({ t: 'route', href, blocked: isBlockedUrl(href) }); if (p && p.catch) p.catch(() => {}); } catch (e) { /* gone */ }
  }
  // What the page writes into its own address while the person types (a draft in the query, the
  // search in the fragment, a path built from a typed title) is typed text from then on: its query
  // values, path segments and fragment that are new join the memory, so that they are cut out of
  // every address later, also after the typing. A part whose every word already stood in the
  // address before (the route's own `slug` out of `slug-new`) holds no new text: it is the page's
  // route, cut from the tab's address while the person types, not remembered as typed.
  function addressWhileTyping(prev, href) {
    if (!started || !(mem.ever || mem.tabKeyAt) || !bursting()) return;
    let u, p;
    try { u = new URL(href); p = new URL(prev); } catch (e) { return; }
    const known = new Set();
    for (const a of [p, loadAddr]) {
      if (!a) continue;
      for (const g of a.pathname.split('/')) for (const w of T.words(decoded(g))) known.add(w);
      for (const [k, v] of a.searchParams) for (const w of T.words(k + ' ' + v.slice(0, 500))) known.add(w);
      for (const w of T.words(decoded(a.hash.slice(1)).slice(0, 500))) known.add(w);
    }
    const isNew = (v) => { const ws = T.words(v); return ws.length > 0 && !ws.every((w) => known.has(w)); };
    let any = false;
    for (const [k, v] of u.searchParams) {
      if (p.searchParams.getAll(k).includes(v) || (loadAddr && loadAddr.searchParams.getAll(k).includes(v)) || !v || !isNew(v)) continue;
      memText(v.slice(0, 4000), 'other'); valueKeys(v.slice(0, 4000), 'other'); any = true;
    }
    const before = new Set([...p.pathname.split('/'), ...(loadAddr ? loadAddr.pathname.split('/') : [])]);
    for (const g of u.pathname.split('/')) {
      if (!g || before.has(g)) continue;
      const v = decoded(g).slice(0, 4000);
      if (!isNew(v)) continue;
      memText(v, 'other'); valueKeys(v, 'other'); any = true;
    }
    if (u.hash.length > 1 && u.hash !== p.hash && !(loadAddr && u.hash === loadAddr.hash)) {
      const f = decoded(u.hash.slice(1)).slice(0, 4000);
      if (isNew(f)) { memText(f, 'other'); valueKeys(f, 'other'); any = true; }
    }
    if (any && !memFullNow()) announce();
  }
  function checkAddress() {
    if (stopped) return false;                       // (Brepper) switched off: the address is not told any more
    const href = location.href;
    const now = noHash(href);
    if (href !== lastHref) { tellRoute(href); addressWhileTyping(lastHref, href); }
    if (now === curAt) {
      if (href === lastHref) return false;
      // the fragment alone changed: it is checked like any change of address
      lastHref = href;
      if (isBlockedUrl(href)) { if (paused !== 'address') enterBlocked(Date.now()); return true; }
      if (paused === 'address') resume();
      return false;
    }
    lastHref = href;
    const T = Date.now();
    const prev = curAt;
    curAt = now;
    pageNoHash = now;
    mySite = pageSite();
    if (isBlockedUrl(href)) { enterBlocked(T); return true; }
    // render first, then change the address: blocks rendered within the grace period before a
    // change that replaced the page's content take the new address
    if (T - lastRemovalAt <= GRACE_MS + 250) {
      for (const r of recs.values()) {
        if (!r.sent && r.at === prev && r.loadedAt >= T - GRACE_MS && r.typed !== 'field' && r.typed !== 'draft') {
          const same = byKey.get(keyFor(r.hash, r.link, now));
          if (same !== undefined && same !== r.id) continue;
          rekey(r, (x) => { x.at = now; });
        }
      }
    }
    if (paused === 'address' || paused === 'denied') resume();
    return true;
  }
  // The move to a blocked address: blocks rendered just before it belong to it and are dropped
  // unsent; they and everything that appears while the address is blocked are never read, also
  // when the address changes back while that text is still shown.
  function enterBlocked(T) {
    for (const r of [...recs.values()]) {
      if (r.sent || r.loadedAt < T - GRACE_MS) continue;
      const el = r.el && r.el.deref();
      if (el) bornBlocked(el);
      dropRecord(r);
    }
    pauseFor('address');
  }
  const blockedBorn = new WeakSet();
  let blockedBornAny = false;
  // After a move back from a blocked address, until the first pass is through: a block shown now
  // that was not read before and was not added since became shown while the address was blocked
  // (added, changed, or revealed by an attribute or a class) and belongs to it.
  let revealCheck = false;
  let addedAfter = new WeakSet();
  function revealedWhileBlocked(B) {
    if (elRec.has(B)) return false;
    for (let e = B, d = 0; e && d < FLAT_DEPTH; e = flatParent(e), d++) if (addedAfter.has(e)) return false;
    return true;
  }
  function bornBlocked(n) {
    const el = n.nodeType === 1 ? n : n.parentElement;
    if (!el) return;
    blockedBorn.add(el);
    blockedBornAny = true;
  }
  function isBornBlocked(B) {
    if (!blockedBornAny) return false;
    for (let e = B, d = 0; e && e.nodeType === 1 && d < FLAT_DEPTH; e = flatParent(e), d++) if (blockedBorn.has(e)) return true;
    return false;
  }
  function dropRecord(r) {
    const k = keyOf(r);
    if (byKey.get(k) === r.id) byKey.delete(k);
    recs.delete(r.id);
    dirtyRecs.delete(r.id);
  }

  // ------------------------------------------------------------------ sending
  let flushTimer = 0;
  let lastStatusSent = 0;
  function markDirty(r, changing) {
    dirtyRecs.add(r.id);
    if (changing) r.changing = true;
  }
  function scheduleFlush(ms) {
    if (flushTimer || stopped) return;
    flushTimer = setTimeout(() => { flushTimer = 0; flush(); }, ms === undefined ? 400 : ms);
  }
  function statusNow() {
    return {
      firstPassDone, pending: blockQueue.size + subtreeQueue.length + linkRecheck.size + textJobs.size,
      hidden: pool.size, roots: liveRoots().length, blocks: recs.size, paused, held: typing.held.size, listBroken,
      stats: { tasks: stats.tasks, totalMs: Math.round(stats.totalMs * 10) / 10,
        maxMs: Math.round(stats.maxMs * 10) / 10, maxWhat: stats.maxWhat, over50: stats.over50 + (taskSum > 50 ? 1 : 0),
        longestCallMs: Math.round(stats.longestCallMs * 10) / 10, longestCallWhat: stats.longestCallWhat || '',
        firstPassMs: stats.firstPassMs, errors: stats.errors, lastError: stats.lastError || null },
    };
  }
  const SEND_CHARS = 1e6;           // characters per message (at most 50 full records)
  // Takes the records to send now: new records wait GRACE_MS (see above); a text that keeps
  // changing in place is sent at most every 2.5 seconds; `all` (tests, page hide) sends everything.
  function takeBatch(all, maxChars, only) {
    const out = [];
    const now = Date.now();
    let held = false;
    let chars = 0;
    for (const id of dirtyRecs) {
      const r = recs.get(id);
      if (!r || r.text === null) { dirtyRecs.delete(id); continue; }
      if (only && !only(r)) continue;
      // a record whose address is blocked is dropped, never sent under another address
      if (IS_TOP && isBlockedUrl(r.at)) { dropRecord(r); continue; }
      if (neverAny && neverCopy(r.text)) { dropRecord(r); continue; }        // (Brepper) read before the field was
      if (!all && !r.sent && now - r.loadedAt < GRACE_MS) { held = true; continue; }
      if (!all && r.changing && r.sentAt && now - r.sentAt < 2500) { held = true; continue; }
      if (out.length && chars + r.text.length > maxChars) { held = true; break; }
      dirtyRecs.delete(id);
      r.sentAt = now; r.changing = false; r.sent = true;
      chars += r.text.length;
      // (v2.7) with typed text marked, addresses and links keep what was typed
      const typedLink = !markTyped && linkTyped(r.link);
      const o = { id: r.id, text: r.text, hash: r.hash, at: IS_TOP ? (markTyped ? r.at : cutTyped(r.at, true)) : null, link: typedLink ? null : r.link, linkKind: typedLink ? null : r.linkKind,
        seen: r.seen, seenAt: r.seenAt, loadedAt: r.loadedAt, ts: r.changedAt || r.loadedAt, order: r.order };
      if (r.typed) o.typed = r.typed;
      if (r.fieldLabel) o.fieldLabel = r.fieldLabel;
      const struck = struckIn(r.el && r.el.deref(), r.text);
      if (struck.length) o.struck = struck;
      out.push(o);
      if (out.length >= 1500) { held = true; break; }
    }
    return { recs: out, held };
  }
  // The title follows the copy test of typed text: a title that is a copy is not sent (the title
  // from before stays), nor one that changed while the user types. A part of an address (a query
  // value or key, a path segment, the fragment) is typed text when it holds a whole typed value of
  // four or more characters or a run of 20 typed characters (typed.js inAddress); in the page's own
  // address also a query value or the fragment that changed since the page loaded while the user
  // types (it may hold a part of a word not judged yet), and so is a path segment. A query value or
  // the fragment is taken out;
  // a path segment together with everything after it. A block's own link is never shortened: a
  // link that holds typed text is no own link.
  let lastTitle = null;
  function titleNow() {
    const t = String(document.title || '').slice(0, 500);
    if (!markTyped && (mem.ever || memStart.size || memStartSearch.size) && t !== lastTitle && (bursting() || isCopyText(t, Date.now()))) return lastTitle;
    lastTitle = t;
    return t;
  }
  const loadAddr = (() => { try { return new URL(location.href); } catch (e) { return null; } })();
  // (what a field held at some moment while the person typed counts for typed text, not for start values)
  const addrTyped = (v) => T.inAddress(memOther, v, true) || T.inAddress(memSearch, v, true) || T.inAddress(memStart, v) || T.inAddress(memStartSearch, v);
  const decoded = (x) => { try { return decodeURIComponent(x); } catch (e) { return x; } };
  function cutTyped(addr, own) {
    if (!addr || (!memOther.size && !memSearch.size && !(own && bursting()))) return addr;
    let u;
    try { u = new URL(addr); } catch (e) { return addr; }
    const strict = own && loadAddr && bursting();
    let cut = false;
    for (const [k, v] of [...u.searchParams]) {
      const atLoad = own && loadAddr && loadAddr.searchParams.getAll(k).includes(v);
      if (atLoad) continue;                                    // there when the page loaded
      if (strict || addrTyped(v) || addrTyped(k)) { u.searchParams.delete(k); cut = true; }
    }
    const loadSegs = own && loadAddr ? new Set(loadAddr.pathname.split('/')) : null;
    const segs = u.pathname.split('/');
    for (let i = 1; i < segs.length; i++) {
      const g = segs[i];
      if (!g || (loadSegs && loadSegs.has(g))) continue;
      if (strict || addrTyped(decoded(g))) { u.pathname = segs.slice(0, i).join('/') + '/'; cut = true; break; }
    }
    if (u.hash.length > 1 && (!own || !loadAddr || u.hash !== loadAddr.hash)) {
      if (strict || addrTyped(decoded(u.hash.slice(1)))) { u.hash = ''; cut = true; }
    }
    return cut ? u.href : addr;
  }
  const linkTyped = (link) => !!link && cutTyped(link, false) !== link;
  function message(recsOut, more) {
    return { t: 'batch', title: IS_TOP ? titleNow() : null, startedAt,
      recs: recsOut, more: !!more, status: statusNow(),
      frameAt: frameAddedAt && Date.now() - frameAddedAt <= FRAME_WAIT ? frameAddedAt : 0 };
  }
  function send(msg) {
    try {
      const p = chrome.runtime.sendMessage(msg);
      // the background refused the document (its frame, an ancestor or the tab moved to a blocked
      // address): reading pauses until this document's own address changes
      if (p && p.then) p.then((reply) => { if (reply && reply.deny && !paused) pauseFor('denied'); }, () => {});
    } catch (e) { stopForGood(); }    // the extension was reloaded or removed
  }
  const flush = timed(function flush(all) {
    if (stopped || !started) return;
    if (fieldSearch || scans.length) { scheduleFlush(100); return; }   // nothing leaves before the fields are known
    if (!paused && watchFields()) { scheduleFlush(100); return; }       // a value the page put into a field is taken in first
    if (fieldText.queue.length || memJobs.some((j) => startKind(j.kind))) { scheduleFlush(100); return; }
    if (!paused && fieldsNow() && !paused) { scheduleFlush(FIELD_EVERY_MS); return; }   // a field that changed is looked at first
    if (paused && paused !== 'field' && paused !== 'settings' && paused !== 'memory' && paused !== 'tab') return;
    const { recs: out, held } = takeBatch(all === true, SEND_CHARS);
    if (out.length || Date.now() - lastStatusSent > 1500) {
      lastStatusSent = Date.now();
      send(message(out, held));
    }
    if (held || dirtyRecs.size) scheduleFlush(held ? 300 : 400);
  }, 'sending');

  // ------------------------------------------------------------------ the first search for fields
  // Before anything is sent, the whole document is searched for password and card fields: the
  // light tree and every shadow root, open or closed (a sign-up form inside a web component). The
  // search is done in shares of a task; reading goes on meanwhile, sending waits for it.
  let fieldSearch = null;
  function startFieldSearch() {
    fieldSearch = { roots: [document], walker: null, seen: new WeakSet() };
    runFieldSearch();
  }
  const runFieldSearch = timed(function fieldSearchStep() {
    const fsr = fieldSearch;
    if (!fsr || stopped) return;
    const t0 = performance.now();
    let k = 0;
    while (fsr.roots.length || fsr.walker) {
      if (!fsr.walker) {
        const r = fsr.roots.shift();
        noteSensitiveIn(r);
        fsr.walker = document.createTreeWalker(r, NodeFilter.SHOW_ELEMENT);
      }
      const w = fsr.walker;
      for (let el = w.nextNode(); el; el = w.nextNode()) {
        if ((el.localName === 'input' || el.localName === 'textarea' || el.hasAttribute('contenteditable')) && noteStartValue(el)) fsr.typed = true;
        if (canHost(el)) {
          const r = rootOf(el);
          if (r && !fsr.seen.has(r)) { fsr.seen.add(r); fsr.roots.push(r); }
        }
        if ((++k & 255) === 0 && performance.now() - t0 > SLICE_SHARE) { setTimeout(runFieldSearch, 0); return; }
      }
      fsr.walker = null;
    }
    fieldSearch = null;
    tellFields([...sensitive].some((el) => !isPassword(el)));
    rejudgeUnsent(); startWorkSoon();
    if (sensitive.size) checkFields();
    scheduleFlush(0);
  }, 'fields');

  // ------------------------------------------------------------------ pausing and starting
  function clearWork() {
    unitQueue.length = 0; blockQueue.clear(); nodeQueue.clear(); subtreeQueue.length = 0; linkRecheck.clear(); textJobs.clear();
    firstPass = null;
  }
  function pauseFor(why) {
    if (stopped) return;
    paused = why;                                    // the status sent below says why
    if (why === 'field' || why === 'memory' || why === 'tab' || why === 'editor') {
      // the rule applies from now on: text read and not sent yet is dropped, not sent
      for (const r of [...recs.values()]) if (!r.sent) dropRecord(r);
      dirtyRecs.clear();
      flush(true);                                   // the status (nothing of the text)
    } else if (why === 'settings') flush(true);      // what was read before reading was paused stays
    else if (why === 'address') {
      // the current address was added to the list: its unsent text is dropped
      for (const r of [...recs.values()]) if (!r.sent && isBlockedUrl(r.at)) dropRecord(r);
    }
    clearWork();
  }
  function resume() {
    if (stopped || paused === 'memory' || paused === 'tab' || paused === 'editor') return;
    const was = paused;
    paused = null;
    if (was === 'address' || was === 'denied' || (was === 'field' && cardGone)) readAfterBlock();
    cardGone = false;
    startPass();
  }
  // After a card field is gone and after a move back from a blocked address, read is what is added
  // or changed from now on: a block that stood unread meanwhile, or appeared, stays unread.
  function readAfterBlock() { revealCheck = true; addedAfter = new WeakSet(); }
  function resumeAfterCard() {
    paused = null;
    readAfterBlock();
    pendingAfter();     // what came after a frame left, while the answer was awaited
    startPass();
  }
  // records that came with or after a frame taken out of this document while it was kept unread
  // for a card field, until the background answers whether the field is gone (null: none awaited)
  // (the browser may not know at once that a frame of another site went: asked again for a second)
  let cardPending = null;
  let cardAsked = 0;
  // the index of the first change record that takes a frame out of the document, or -1
  function frameLeft(records) {
    for (let i = 0; i < records.length; i++) {
      const m = records[i];
      if (m.type !== 'childList') continue;
      for (const n of m.removedNodes) if (n.nodeType === 1 && (n.localName === 'iframe' || n.localName === 'frame' || n.querySelector('iframe,frame'))) return i;
    }
    return -1;
  }
  function keepPending(records) {
    if (cardPending.length < 20000) cardPending.push(...records);
    else markBlocked(records);
  }
  function pendingAfter() {
    if (cardPending) for (const m of cardPending) {
      if (m.type === 'childList') for (const n of m.addedNodes) addedAfter.add(n);
      else if (m.target.parentElement) addedAfter.add(m.target.parentElement);
    }
    cardPending = null;
  }
  // A document kept unread for a card field before it started watches for a frame taken out of it
  // (the card's, maybe): it asks at once, and what came with and after it counts as come after
  // the field was gone if the answer is yes.
  let waitObserver = null;
  function watchWhileCard() {
    if (waitObserver || started || stopped || typeof MutationObserver !== 'function') return;
    waitObserver = new MutationObserver(timed(function cardWait(records) {
      if (started || stopped) return;
      if (cardPending) { keepPending(records); return; }
      const cut = frameLeft(records);
      if (cut < 0) return;
      cardPending = []; cardAsked = 0;
      keepPending(records.slice(cut));
      clearTimeout(helloTimer); helloTimer = 0;
      hello();
    }, 'changes'));
    waitObserver.observe(document, { childList: true, subtree: true, characterData: true });
  }
  function cardStillThere() {
    if (cardPending && ++cardAsked < 5) return askAgainSoon(250);
    if (cardPending) markBlocked(cardPending);
    cardPending = null;
    askAgainSoon();
  }
  function stopForGood() {
    if (stopped) return;
    stopped = true;
    clearWork();
    if (observer) observer.disconnect();
    if (seenIO) seenIO.disconnect();
    if (revealIO) revealIO.disconnect();
    if (hostIO) hostIO.disconnect();
    clearTimeout(sweepTimer); clearTimeout(flushTimer); clearTimeout(poolTimer); clearTimeout(undefTimer);
    recs = new Map(); byKey = new Map(); dirtyRecs.clear(); pool.clear();
    drafts.clear(); touched.clear(); neverLive.clear(); fieldText.seen = new WeakMap();      // (Brepper) nothing is kept
  }
  function startPass() {
    if (stopped || paused) return;
    firstPassDone = false;
    firstPassStartedAt = performance.now();
    firstPass = makeWalk(document);
    schedulePump();
    scheduleFlush(0);
  }

  // Tests: does a finite animation still run on a hidden block, inside it or around it?
  function fading() {
    if (!pool.size || typeof document.getAnimations !== 'function') return false;
    for (const a of document.getAnimations()) {
      if (a.playState !== 'running') continue;
      const t = a.effect && a.effect.getComputedTiming ? a.effect.getComputedTiming() : null;
      const el = a.effect && a.effect.target;
      if (!t || !el || typeof t.endTime !== 'number' || !isFinite(t.endTime) || !(t.endTime > (Number(a.currentTime) || 0))) continue;
      for (const B of pool.keys()) if (B === el || el.contains(B) || B.contains(el)) return true;
    }
    return false;
  }

  // ------------------------------------------------------------------ messages from the background
  chrome.runtime.onMessage.addListener((msg, sender, reply) => {
    if (!msg || typeof msg !== 'object' || sender.id !== chrome.runtime.id || sender.tab) return false;
    if (msg.t === 'config') { applyConfig(msg); return false; }
    if (msg.t === 'stop') { stopForGood(); return false; }
    if (msg.t === 'typing') { onTabTyping(msg.at); return false; }
    // a card field in another frame of the tab: nothing of this document is read or sent from now on
    if (msg.t === 'deny') {
      if (started && !stopped && paused !== 'tab' && !cardTold) {
        // what is not sent yet and came while the field was there (since the background says it
        // was, or with a frame put in just before) stays unread
        const since = Math.min(typeof msg.since === 'number' ? msg.since : Infinity, frameAddedAt || Infinity);
        if (since < Infinity) dropSince(since);
        pauseFor('tab'); askAgainSoon();
      }
      return false;
    }
    // the card field is gone, or the tab's page gave the verdict a frame waited for: a document
    // kept unread for it reads now (one that has not started asks again)
    if (msg.t === 'undeny' || msg.t === 'again') {
      if (started && !stopped && paused === 'tab') resumeAfterCard(); else if (!started && !stopped) hello();
      return false;
    }
    if (!testHooks) return false;
    if (msg.t === 'drain') {
      // tests: wait until everything found so far is read, then send it all
      const until = Date.now() + Math.min(Number(msg.timeoutMs) || 20000, 300000);
      const tick = () => {
        if (started && !stopped && !paused) fieldsNow();
        if (stopped || paused || !started) { reply({ t: 'batch', stopped: true, recs: [], status: started ? statusNow() : null }); return; }
        // a pending check of hidden text (after a transition, an animation, a new size) is work too,
        // and so is hidden text whose fade or slide-in is still running: it is read when it ends
        if ((hasWork() || lateJobs.length || moLists.length || scans.length || fieldTimer || fieldSearch || typing.held.size || memJobs.length || poolTimer || fading()) && Date.now() < until) { schedulePump(); setTimeout(tick, 40); return; }
        const { recs: out, held } = takeBatch(true, 4e6);
        reply(message(out, held));
      };
      tick();
      return true;
    }
    if (msg.t === 'mark') {
      // tests only: tag each element with the record it shows now, so the bench can score the own
      // link per element instead of per text (the attribute is not observed)
      const out = {};
      if (stopped || paused || !started) { reply({ t: 'marked', recs: out }); return false; }
      const tag = (el) => {
        const ids = elRec.get(el);
        if (!ids || !ids.length) return;
        const r = recs.get(ids[0]);
        if (!r) return;
        el.setAttribute('data-mitlesen-rec', r.id);
        for (const id of ids) { const x = recs.get(id); if (x) out[id] = x.link || null; }
      };
      for (const el of document.querySelectorAll('*')) tag(el);
      for (const root of liveRoots()) for (const el of root.querySelectorAll('*')) tag(el);
      reply({ t: 'marked', recs: out });
      return false;
    }
    if (msg.t === 'explain') {
      // tests only: how the own link of the element tagged with this record id was decided
      const sel = `[data-mitlesen-rec="${CSS.escape(String(msg.id))}"]`;
      const el = document.querySelector(sel) || liveRoots().map((r) => r.querySelector(sel)).find(Boolean);
      if (!el) return false;
      newSlice(); unitMemo = new WeakMap(); stampMemo = new WeakMap(); entryMemo = new WeakMap(); threadMemo = new WeakMap(); liftMemo = new WeakMap(); tokenMemo = new WeakMap();
      const trace = [];
      let r = resolve(el, trace);
      for (let i = 0; r.pending && i < 200; i++) r = resolve(el, trace);
      reply({ t: 'explained', trace, link: r.link || null, kind: r.kind || null });
      return false;
    }
    return false;
  });

  function applyConfig(c) {
    if (!started) { if (waitingForSettings && c.paused === false) hello(); return; }
    if (c.blocklist) { blockedSeen = new Map(); blocklist = compileList(c.blocklist); }
    if (typeof c.listBroken === 'number') listBroken = c.listBroken;
    if (typeof c.testHooks === 'boolean') testHooks = c.testHooks;
    // (v2.7) switched off: from now on nothing typed is recorded in this document (switched on, it
    // holds for documents loaded afterwards)
    if (c.recordTyped === false && recordTyped) typedSwitchedOff();
    if (stopped) return;
    if (c.paused === true && paused !== 'settings') pauseFor('settings');
    else if (c.paused === false && paused === 'settings') resume();
    if (isBlockedUrl(location.href) && paused !== 'address') pauseFor('address');
  }

  // ------------------------------------------------------------------ start
  function start() {
    started = true;
    if (waitObserver) { waitObserver.disconnect(); waitObserver = null; }
    lastTitle = String(document.title || '').slice(0, 500);
    // (values typed while the page loaded, or restored by the browser, are found by the first
    // search for fields)
    if (document.designMode === 'on' && document.body) noteStartValue(document.body);
    seenIO = new IntersectionObserver(onSeen, { threshold: 0 });
    revealIO = new IntersectionObserver(onReveal, { threshold: 0 });
    hostIO = new IntersectionObserver(onHostInView, { threshold: 0 });
    observer = new MutationObserver(onMutations);
    observer.observe(document, MO_OPTIONS);
    startFieldSearch();
    const opts = { capture: true, passive: true };
    for (const ev of ['click', 'change', 'toggle', ...FADE_EVENTS, 'keyup', 'scrollend', 'focusin', 'resize']) {
      addEventListener(ev, nudge, opts);
    }
    for (const ev of ['keydown', 'beforeinput', 'input', 'compositionupdate', 'compositionend', 'paste', 'drop', 'cut']) {
      addEventListener(ev, onKey, opts);
    }
    addEventListener('keydown', () => { inputs++; }, opts);
    if (recordTyped) listenTyped();
    listenSecret();
    addEventListener('scroll', () => { scrolls++; }, opts);
    let lastOver = 0;
    addEventListener('pointerover', () => {
      const t = Date.now();
      if (t - lastOver > 400) { lastOver = t; setTimeout(nudge, 120); }
    }, opts);
    document.addEventListener('visibilitychange', timed(function visibility() {
      if (stopped) return;
      if (document.visibilityState === 'visible') {
        const now = Date.now();
        for (const B of inViewHidden) { markSeen(B, now); seenIO.unobserve(B); }
        inViewHidden.clear();
        scheduleFlush();
      } else { if (recordTyped) typedAtEnd(); flush(true); }
    }, 'visibility'));
    addEventListener('pagehide', timed(leave, 'sending'));
    addEventListener('pageshow', (e) => {                       // back from the browser's page cache
      leaving = false;
      // (Brepper) it heard nothing there: Recall may have been paused, switched off or on again meanwhile
      if (e.persisted && !stopped) {
        chrome.runtime.sendMessage({ t: 'hello' }).then((r) => {
          if (r && r.paused) { if (paused !== 'settings') pauseFor('settings'); } else if (r && r.read && paused === 'settings') resume();
        }, () => {});
      }
      if (!readSecret) for (const el of sensitive) if (el.isConnected && !isPassword(el)) { tellFields(true); break; }
    });
    const addr = timed(checkAddress, 'address');
    if (typeof navigation === 'object' && navigation && navigation.addEventListener) {
      navigation.addEventListener('currententrychange', addr);
    }
    addEventListener('popstate', addr);
    addEventListener('hashchange', addr);
    setInterval(addr, 1000);
    tellRoute(location.href);
    if (isBlockedUrl(location.href)) { paused = 'address'; return; }
    const fs = fieldState();
    // a document that is not read still reports its status (its error count among it)
    if (fs.doc) { paused = 'field'; scheduleFlush(0); return; }
    signInBoxes = fs.boxes;
    // a document kept unread for a card field in the tab: what stood here meanwhile stays unread
    if (cardWaited) { readAfterBlock(); pendingAfter(); }
    startPass();
  }

  // The background decides from what the browser tells it about this document (its address, its
  // frames, the page that opened it) whether it may be read, and gives the record id prefix and the
  // settings this script needs. A page that is being prerendered is not read before it is shown.
  let waitingForSettings = false;   // reading is paused in the settings: ask again when that changes
  // A document kept unread for a card field in the tab, or for a verdict of the tab's page that did
  // not come in time, asks again from time to time (the background may have stopped meanwhile and
  // not told it): every two seconds while the card field is there, for two minutes for a verdict.
  let helloTimer = 0;
  let helloTries = 0;
  function helloLater(card) {
    if (helloTimer || started || stopped || (!card && ++helloTries > 60)) return;
    helloTimer = setTimeout(() => { helloTimer = 0; hello(); }, 2000);
  }
  let askTimer = 0;
  function askAgainSoon(ms = 2000) {
    if (stopped) return;
    if (askTimer) { if (ms >= 2000) return; clearTimeout(askTimer); }
    askTimer = setTimeout(() => {
      askTimer = 0;
      if (stopped || paused !== 'tab') return;
      chrome.runtime.sendMessage({ t: 'hello' }).then((r) => {
        if (stopped || paused !== 'tab') return;
        if (r && r.read) resumeAfterCard(); else cardStillThere();
      }, () => cardStillThere());
    }, ms);
  }
  let cardsWatched = false;
  let cardWaited = false;           // kept unread for a card field in the tab before it started
  function hello() {
    if (started || stopped) return;
    chrome.runtime.sendMessage({ t: 'hello' }).then((r) => {
      if (started || stopped) return;
      waitingForSettings = !!(r && r.paused);
      if (r && r.read === false && !r.paused && !cardsWatched) { cardsWatched = true; watchCards(); }
      if (r && r.read === false && r.card) {
        cardWaited = true;
        watchWhileCard();
        if (cardPending && ++cardAsked < 5) { clearTimeout(helloTimer); helloTimer = setTimeout(() => { helloTimer = 0; hello(); }, 250); }
        else { cardPending = null; helloLater(true); }
      } else if (r && r.read === false && r.later) helloLater(false);
      if (!r || !r.read || !r.key) return;
      key = r.key;
      testHooks = !!r.testHooks;
      recordTyped = r.recordTyped !== false;
      markTyped = recordTyped;
      readSecret = r.readSecretPages !== false;
      blockedSeen = new Map(); blocklist = compileList(r.blocklist);
      if (typeof r.listBroken === 'number') listBroken = r.listBroken;
      start();
    }, () => {});
  }
  // A document that is not read (its address is blocked) still tells the background when it holds a
  // card field (a payment frame on a page): it looks for the field only, never at any text.
  // (it tells again when the field goes, so that the tab is read again)
  function watchCards() {
    let had = null;
    let timer = 0;
    const look = () => {
      timer = 0;
      if (started || stopped) { obs.disconnect(); return; }
      let card = false;
      try { card = !!document.querySelector('[autocomplete*="cc-" i]'); } catch (e) { card = false; }
      if (card !== had) { had = card; tellFields(card); }
    };
    const obs = new MutationObserver(() => { if (!timer) timer = setTimeout(look, 500); });
    try { obs.observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ['autocomplete'] }); } catch (e) { /* nothing to watch */ }
    look();
  }
  if (document.prerendering) document.addEventListener('prerenderingchange', hello, { once: true });
  else hello();
})();
