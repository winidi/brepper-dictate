// The page's controls for "Do it" and the PC control: what a person could click or type into, inside
// the visible part of the page, each with a number, what it is, its words and its state, and where it
// is on the screen. Run in the page (by the extension, or in tests over the DevTools protocol);
// returns JSON. Marks each control with data-brepper-id, so the same number finds it again for a click.
//
// Out of "Brepper Do it" 0.1.0, same format. New: controls inside shadow roots and in frames of the
// page's own origin (their places counted from the page's corner), more names (aria-labelledby, the text
// beside a field, an icon's name, the end of a link's address), the options of a dropdown (`options`),
// and globalThis.brepperTree, by which page_ops.js finds a control again and compares its words.
// What a page says of its controls may not be true, so where it differs there is also: `shows` (the words a
// person reads on it), `real` (what it is by its tag). And `secret` (a password, a code, a card number goes in
// there), `form` (its form has a password field, or buttons that send it and are not listed), `count` (of a
// dropdown with more options than are told), `search` (a field for looking something up).
// Frames of other origins are read by this same script in them; ops.js puts them together
// (globalThis.brepperFrom: the number to go on from).
(() => {
  // where the page sees the mouse: Brepper moves it onto a control once and corrects its sums by the difference
  if (!window.__brepperMoves) {
    window.__brepperMoves = true;
    addEventListener("mousemove", (e) => { window.__brepperAt = { x: e.clientX, y: e.clientY }; }, { capture: true, passive: true });
  }
  const PICK = "a[href],button,input,select,textarea,summary,label,[role=button],[role=link],[role=checkbox]," +
    "[role=radio],[role=switch],[role=tab],[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option],[role=combobox],[role=slider]," +
    "[role=treeitem],[contenteditable=true],[contenteditable=''],[contenteditable=plaintext-only],[onclick],[draggable=true],[tabindex]:not([tabindex='-1'])";
  const MAX = 250;
  const vw = innerWidth, vh = innerHeight;
  const t = (s) => (s || "").replace(/\s+/g, " ").trim();
  const rootIn = (el) => {
    if (el.shadowRoot) return el.shadowRoot;
    if (!el.localName.includes("-")) return null;
    try { return chrome.dom.openOrClosedShadowRoot(el); } catch (e) { return null; }
  };
  const up = (n) => n.assignedSlot || n.parentNode || n.host || null;
  const holds = (a, b) => { for (let n = b; n; n = up(n)) if (n === a) return true; return false; };

  // the documents of the page: its own and the frames of its origin, each with the place of its corner
  // and the part of it that can be seen
  const others = [];                          // frames of other origins: ops.js asks them on their own
  const page = { doc: document, win: window, dx: 0, dy: 0, left: 0, top: 0, right: vw, bottom: vh, frame: null, above: null };
  const at = (ctx, x, y) => {                 // the topmost element at a point of ctx's document
    let e = ctx.doc.elementFromPoint(x, y);
    for (let n = 0; e && n < 20; n++) {
      const s = rootIn(e);
      const i = s && s.elementFromPoint ? s.elementFromPoint(x, y) : null;
      if (!i || i === e || !holds(e, i)) break;
      e = i;
    }
    return e;
  };
  const inside = (ctx, frame) => {
    const r = frame.getBoundingClientRect();
    const x0 = r.left + frame.clientLeft, y0 = r.top + frame.clientTop;
    const left = Math.max(ctx.left, x0), top = Math.max(ctx.top, y0);
    const right = Math.min(ctx.right, x0 + frame.clientWidth), bottom = Math.min(ctx.bottom, y0 + frame.clientHeight);
    if (right - left < 8 || bottom - top < 8 || !frame.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return null;
    return { x0, y0, left, top, right, bottom };
  };
  // every element of a document in its order, shadow roots and frames where they stand
  const Rest = globalThis.brepperRest;       // (page_rest.js: it watches what is read here; the step before is over now)
  if (Rest) Rest.end();
  function* every(ctx, root) {
    if (Rest) Rest.watch(root);
    const w = ctx.doc.createTreeWalker(root, 1);
    for (let el = w.nextNode(); el; el = w.nextNode()) {
      yield [ctx, el];
      if (el.localName === "iframe" || el.localName === "frame") {
        const b = inside(ctx, el);
        if (!b) continue;
        let doc = null;
        try { doc = el.contentDocument; } catch (e) { doc = null; }
        if (doc && doc.documentElement) {
          yield* every({ doc, win: el.contentWindow, dx: ctx.dx + b.x0, dy: ctx.dy + b.y0, frame: el, above: ctx,
            left: b.left - b.x0, top: b.top - b.y0, right: b.right - b.x0, bottom: b.bottom - b.y0 }, doc);
        } else {
          const all = [...ctx.doc.querySelectorAll("iframe,frame")];
          others.push({ url: el.src || "", index: all.indexOf(el), x: Math.round(ctx.dx + b.x0), y: Math.round(ctx.dy + b.y0),
            left: b.left - b.x0, top: b.top - b.y0, right: b.right - b.x0, bottom: b.bottom - b.y0 });
        }
        continue;
      }
      const s = rootIn(el);
      if (s) yield* every(ctx, s);
    }
  }
  // The topmost thing at its middle may be only a box around it: then something nearer cuts it off there (the month
  // before in a calendar, the next slide), and nobody sees it.
  const cutOff = (ctx, el, top, x, y) => {
    for (let a = up(el); a && a !== top; a = up(a)) {
      if (a.nodeType !== 1) continue;
      const s = ctx.win.getComputedStyle(a);
      if (s.overflowX === "visible" && s.overflowY === "visible") continue;
      const r = a.getBoundingClientRect();
      if (x < r.left || x >= r.right || y < r.top || y >= r.bottom) return true;
    }
    return false;
  };
  const visible = (ctx, el, r) => {
    if (r.width < 4 || r.height < 4 || r.bottom < ctx.top || r.right < ctx.left || r.top > ctx.bottom || r.left > ctx.right) return false;
    const s = ctx.win.getComputedStyle(el);
    if (s.visibility === "hidden" || s.display === "none" || Number(s.opacity) === 0 || forNobody(el)) return false;
    if (seenAt(ctx, el, r, 0.5, 0.5)) return true;
    // something lies over its middle (a cookie notice over the lower half of a card): what can be seen of it can be clicked
    return (r.height >= 60 && (seenAt(ctx, el, r, 0.5, 0.15, true) || seenAt(ctx, el, r, 0.5, 0.85, true))) ||
      (r.width >= 120 && (seenAt(ctx, el, r, 0.15, 0.5, true) || seenAt(ctx, el, r, 0.85, 0.5, true)));
  };
  const seenAt = (ctx, el, r, fx, fy, own) => {
    let x = r.left + r.width * fx, y = r.top + r.height * fy;
    if (own && (x < ctx.left || x >= ctx.right || y < ctx.top || y >= ctx.bottom)) return false;
    x = Math.min(Math.max(x, ctx.left), ctx.right - 1); y = Math.min(Math.max(y, ctx.top), ctx.bottom - 1);
    const top = at(ctx, x, y);
    if (own && !(top && holds(el, top))) return false;
    if (!top || !(top === el || holds(el, top) || holds(top, el) || (el.control && top === el.control) || (el.labels && [...el.labels].some((l) => l === top || holds(l, top))))) return false;
    if (top !== el && !holds(el, top) && holds(top, el) && cutOff(ctx, el, top, x, y)) return false;
    // a frame of the page's: nothing of the page lies over that point
    for (let c = ctx, px = x, py = y; c.above; c = c.above) {
      px += c.dx - c.above.dx; py += c.dy - c.above.dy;
      const f = at(c.above, px, py);
      if (f && f !== c.frame && !holds(f, c.frame)) return false;
    }
    return true;
  };

  const FIELD = /^(input|textarea|select)$/;
  const BUTTONS = /^(submit|button|reset|image)$/;
  // A field to choose from that is built of boxes: its input is as wide as what was typed, so next to nothing, and
  // what is chosen stands beside it. The box a person sees as the field is where it is.
  const boxOf = (el) => {
    if (el.localName !== "input" || !(el.getAttribute("role") === "combobox" || el.getAttribute("aria-autocomplete") || el.getAttribute("aria-haspopup") === "listbox")) return null;
    const own = el.getBoundingClientRect().width;
    let box = null;
    for (let a = el.parentElement, n = 0; own < 60 && a && n < 7; a = a.parentElement, n++) {
      const r = a.getBoundingClientRect();
      if (r.height > 70 || a.querySelectorAll("input:not([type=hidden]),select,textarea").length > 1) break;
      if (r.width >= 60 && r.width > 2 * own && r.height >= 16) box = a;
    }
    return box;
  };
  // is it for looking something up? By what the page made it, whatever it is called ("Town or country …")
  const looksUp = (el) => {
    if (el.localName !== "input" || !/^(text|search|)$/.test(el.type)) return false;
    if (el.type === "search" || el.getAttribute("role") === "searchbox" || el.closest("search,[role=search]")) return true;
    const f = el.form, b = f ? [...f.elements].filter((x) => /^(submit|image)$/.test(x.type)) : [];
    return b.length === 1 && [...f.elements].filter((x) => /^(text|search|email|tel|textarea|password)$/.test(x.type)).length === 1
      && /^(?:suche?n?|search|finden|find|los|go)$/i.test(t(words(b[0])));
  };
  const byIds = (el, ids) => {
    const r = el.getRootNode();
    return t((ids || "").split(/\s+/).map((i) => { const x = i && r.getElementById ? r.getElementById(i) : null; return x ? x.innerText || x.textContent : ""; }).join(" "));
  };
  const icon = (el) => {
    const s = el.querySelector("svg title");
    if (s && t(s.textContent)) return t(s.textContent);
    const u = el.querySelector("use");
    const h = u && (u.getAttribute("href") || u.getAttribute("xlink:href") || "");
    const id = /#(?:icon[-_])?([\w-]{2,30})$/i.exec(h || "");
    if (id) return id[1].replace(/[-_]+/g, " ");
    const i = el.querySelector("i[class],span[class*=icon]") || (el.matches("[class*=icon],[class*='fa-']") ? el : null);
    const c = i && /(?:^|\s)(?:fa|bi|icon|mdi|ti|ri)[-_]([a-z][a-z-]{2,30})/i.exec(i.getAttribute("class") || "");
    return c ? c[1].replace(/-/g, " ") : "";
  };
  const beside = (el) => {                    // the words right before a field nobody labelled
    for (let e = el, n = 0; e && n < 3; e = e.parentElement, n++) {
      const p = e.previousElementSibling;
      const w = p && !p.querySelector("input,select,textarea,button") ? t(p.innerText) : "";
      if (w) return w.length <= 60 ? w.replace(/\s*:$/, "") : "";
      const s = e.previousSibling;
      if (s && s.nodeType === 3 && t(s.data)) return t(s.data).slice(0, 60).replace(/\s*:$/, "");
      if (p) return "";
    }
    return "";
  };
  const cut = (s) => (s.length > 80 ? s.slice(0, 77) + "..." : s);
  // ---- lines of lists and tables: a mail, an order, a chat
  const PRESSED = "button,input,select,textarea,[role=button],[role=checkbox],[role=switch],[role=menuitem]";
  // The words of a line cell by cell, in reading order, without those on its buttons.
  const cells = (el, most = 6) => {
    const out = [], w = el.ownerDocument.createTreeWalker(el, 4), win = el.ownerDocument.defaultView;
    let last = null, gap = "";
    for (let n = w.nextNode(), i = 0; n && i < 400 && out.length <= most; n = w.nextNode(), i++) {
      const p = n.parentElement;
      if (n.data && !t(n.data)) { gap = " "; continue; }
      if (!t(n.data) || !p || !p.checkVisibility({ visibilityProperty: true })) continue;
      const b = p.closest(PRESSED);
      if (b && b !== el && holds(el, b)) continue;
      let a = p;                                // the box these words are in
      while (a !== el && a.parentElement && !/^(td|th)$/.test(a.localName) && /^(inline|contents)$/.test(win.getComputedStyle(a).display)
        && !/flex|grid/.test(win.getComputedStyle(a.parentElement).display)) a = a.parentElement;
      if (a === last) out[out.length - 1] = t(out[out.length - 1] + gap + n.data.replace(/\s+/g, " ")); else out.push(t(n.data));
      last = a;
      gap = /\s$/.test(n.data) ? " " : "";
    }
    return out.filter((x) => /[\p{L}\p{N}]/u.test(x)).slice(0, most);
  };
  const rows = new Set();
  // What a person picks a line by: its first cells (who, what), then how it goes on.
  const rowWords = (el) => {
    const c = cells(el), said = t(el.getAttribute("aria-label")), first = (c[0] || "").slice(0, 40);
    if (said) return cut(first && !letters(said).includes(letters(first)) ? `${first} · ${said}` : said);
    let name = "";
    for (const x of c) { const more = x.length > 60 ? x.slice(0, 57) + "..." : x; if (name.length + more.length > 110 && name) break; name += (name ? " · " : "") + more; }
    return name;
  };
  const words = (el) => {
    if (rows.has(el)) return rowWords(el);
    let name = byIds(el, el.getAttribute("aria-labelledby")) || t(el.getAttribute("aria-label")) || t(el.getAttribute("title")) || t(el.getAttribute("alt"));
    if (!name && el.labels && el.labels.length) name = t(el.labels[0].innerText);
    if (!name && el.id) {
      const r = el.getRootNode();
      const l = r.querySelector ? r.querySelector(`label[for="${CSS.escape(el.id)}"]`) : null;
      if (l) name = t(l.innerText);
    }
    const field = FIELD.test(el.localName);
    if (!name && el.localName !== "select") name = t(el.innerText);
    if (!name) name = t(el.getAttribute("placeholder") || el.getAttribute("aria-placeholder") || el.getAttribute("data-placeholder"));
    if (!name && (!field || BUTTONS.test(el.type))) name = t(el.value === undefined ? "" : String(el.value));      // what a field holds is its state, not its name
    if (!name) {
      const img = el.querySelector("img[alt],svg[aria-label],[aria-label],[title]");
      if (img) name = t(img.getAttribute("alt") || img.getAttribute("aria-label") || img.getAttribute("title"));
    }
    if (!name && field && /^(checkbox|radio)$/.test(el.type)) {        // its words mostly stand behind it
      for (let a = el, n = 0; a && !name && n < 3; a = a.parentElement, n++) {
        if (a !== el && a.querySelectorAll("input:not([type=hidden]),select,textarea").length > 1) break;
        const s = t((a === el ? el.nextElementSibling : a)?.innerText);
        if (s.length <= 120) name = s;
      }
    }
    if (!name && field) name = beside(boxOf(el) || el) || t((el.getAttribute("name") || "").replace(/[-_[\]]+/g, " "));
    if (!name && !field) name = icon(el);
    if (!name && el.localName === "a") {
      try { const u = new URL(el.href); name = decodeURIComponent(u.pathname.split("/").filter(Boolean).pop() || u.host).slice(0, 60); } catch (e) { name = ""; }
    }
    return cut(name);
  };
  const letters = (s) => (s || "").replace(/\p{Cf}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}\p{Sc}]+/gu, " ").trim();
  // the words that can be read on it, when its name leaves some of them out (named "Next", it shows "Buy now")
  const shows = (el) => {
    const s = t(FIELD.test(el.localName) ? (BUTTONS.test(el.type) && el.localName === "input" ? el.value : [...(el.labels || [])].map((l) => l.innerText).join(" "))
      : el.isContentEditable && el.localName !== "button" ? "" : el.innerText);
    const name = ` ${letters(words(el))} `;
    if (name.trim().length > 60 && letters(s).startsWith(name.trim().slice(0, 60))) return "";        // its name is the beginning of it
    return letters(s).split(" ").some((w) => w && !name.includes(` ${w} `)) ? cut(s) : "";
  };
  const kind = (el) => {
    const role = /^\s*([a-z-]{1,20})(?:\s|$)/i.exec(el.getAttribute("role") || "");      // one word: the model reads it
    if (role) return role[1].toLowerCase();
    if (el.getAttribute("draggable") === "true") return "card";
    if (rows.has(el)) return "row";
    const tag = el.tagName.toLowerCase();
    if (tag === "input") return ({ checkbox: "checkbox", radio: "radio", submit: "button", button: "button", reset: "button", image: "button",
      range: "slider" })[el.type] || "field";
    if (el.isContentEditable) return "field";
    return ({ a: "link", select: "dropdown", textarea: "field", summary: "button" })[tag] || tag;
  };
  // what it is by its tag, when its role says something else; a text field nobody can type into is only clickable
  const real = (el) => {
    const says = kind(el), tag = el.localName;
    const is = tag === "input" ? ({ checkbox: "checkbox", radio: "radio", submit: "button", button: "button", reset: "button", image: "button", range: "slider" })[el.type] || "field"
      : tag === "a" ? (el.href ? "link" : "") : ({ button: "button", summary: "button", select: "dropdown", textarea: "field" })[tag] || (el.isContentEditable ? "field" : "");
    if (is) return is === says ? "" : is;
    return /^(field|textbox|searchbox|spinbutton|combobox|listbox)$/i.test(says) && !el.querySelector("input,textarea,select,[contenteditable]") ? "clickable" : "";
  };
  // Something around it is see-through, and no rule of the page changes that, when the mouse or the cursor comes to
  // it or with one more class: a person could never click it, so nobody clicks it for them. A page can hide there
  // what it wants to have clicked. Rules that cannot be read may show it.
  const NEAR = /(^|[\s,>+~(])?:(?:hover|focus-within|focus-visible|focus|active)(?![\w-])/g;
  let near = new Map();                       // document or shadow root -> the selectors that show something then, "?" for rules nobody may read
  const showsNear = (root) => {
    if (near.has(root)) return near.get(root);
    const out = [];
    const go = (rules, inside) => {
      for (const r of rules) {
        if (r.cssRules && r.cssRules.length) go(r.cssRules, inside || !!r.selectorText);
        if (!r.selectorText || !r.style || !(r.style.opacity ? r.style.opacity !== "0" : r.style.all)) continue;
        if (inside) out.push("?");
        else if (r.selectorText.search(NEAR) >= 0) out.push(r.selectorText.replace(NEAR, (m, before) => (before === undefined ? "" : before + "*")));
        else for (const s of r.selectorText.split(",")) out.push(...(/[^\s>+~]*$/.exec(s.trim())[0].match(/[.#][\w-]+/g) || []));      // ".tools.on": any with "tools"
      }
    };
    for (const sheet of [...(root.styleSheets || []), ...(root.adoptedStyleSheets || [])]) {
      try { go(sheet.cssRules); } catch (e) { out.push("?"); }
    }
    near.set(root, out);
    return out;
  };
  const forNobody = (el) => {
    const a = up(el), dim = [], roots = new Set([el.ownerDocument]);
    if (!a || a.nodeType !== 1 || a.checkVisibility({ opacityProperty: true })) return false;
    for (let x = a; x; x = up(x)) {
      if (x.nodeType !== 1) { if (x.styleSheets) roots.add(x); continue; }
      if (x.ownerDocument.defaultView.getComputedStyle(x).opacity === "0") dim.push(x);
    }
    if (!dim.length || dim.some((x) => x.getAnimations().length)) return false;
    return ![...roots].some((root) => showsNear(root).some((s) => s === "?" || dim.some((x) => { try { return x.matches(s); } catch (e) { return true; } })));
  };
  // what holds a password, a code or a card number: told only as filled in or empty, never typed into
  const secret = (el) => {
    if (el.type === "password" || /(^|\s)cc-|one-time-code|current-password|new-password/.test(el.autocomplete || el.getAttribute("autocomplete") || "")) return true;
    if (!FIELD.test(el.localName) || /^(checkbox|radio|submit|button|reset|image|range|search|date|email)$/.test(el.type)) return false;
    const n = [el.name, el.id, el.getAttribute("data-testid"), el.getAttribute("placeholder"), words(el), shows(el)].map((x) => x || "").join(" ");
    return /passw|kennwort|passphrase|\bcvv?2?\b|\bcvc2?\b|\bcsc\b|card.?(number|no\b|num)|kartennummer|kreditkarte|credit.?card|security.?code|sicherheitscode|prüfnummer|\bpin\b|\bm?tan\b|\botp\b|one.?time|einmal(code|passwort)|verification.?code|bestätigungscode|2fa|mfa/i.test(n);
  };
  const begin = (v) => (v.length > 40 ? v.slice(0, 40) + "…" : v);         // (cut without a sign it read like a mistake in the text)
  // How the words of an editor look: bold letters, a colour and the dots of a list are no words of the text. Not told,
  // nobody knew whether it had worked, and it was done again and again.
  const hue = (c) => {
    const [r, g, b, a = 1] = (c.match(/[\d.]+/g) || []).map(Number);
    if (!a || b === undefined) return "";
    const hi = Math.max(r, g, b), lo = Math.min(r, g, b), d = hi - lo;
    if (d < 36) return hi < 90 ? "black" : lo > 225 ? "white" : "grey";
    const h = ((hi === r ? (g - b) / d : hi === g ? (b - r) / d + 2 : (r - g) / d + 4) * 60 + 360) % 360;
    return h < 16 || h >= 344 ? "red" : h < 46 ? (hi < 170 ? "brown" : "orange") : h < 70 ? "yellow" : h < 166 ? "green" : h < 196 ? "turquoise" : h < 256 ? "blue" : h < 291 ? "violet" : "pink";
  };
  const dressed = (box) => {
    const w = box.ownerDocument.createTreeWalker(box, 4), found = [], most = {}, runs = [];
    for (let n = w.nextNode(); n && found.length < 300; n = w.nextNode()) {
      const p = n.parentElement, v = t(n.data);
      if (!v || !p || /^(script|style|noscript|template)$/.test(p.localName)) continue;
      const c = getComputedStyle(p), look = { size: parseFloat(c.fontSize) || 0, color: hue(c.color), align: /center/.test(c.textAlign) ? "centred" : /^(right|end)$/.test(c.textAlign) ? "on the right" : "", is: [] };
      const inside = (what) => { const a = p.closest(what); return a && a !== box && holds(box, a) ? a : null; };
      const li = inside("li"), h = inside("h1,h2,h3,h4,h5,h6");
      let line = "", back = "", block = null;
      for (let a = p; a && a !== up(box); a = a.parentElement) {
        const k = getComputedStyle(a);
        if (!block) { line += " " + k.textDecorationLine; if (a !== box) back = back || hue(k.backgroundColor); if (!/^(inline|contents)/.test(k.display)) block = a; }
      }
      if (h) look.is.push("heading");
      if (!h && Number(c.fontWeight) >= 600) look.is.push("bold");
      if (/italic|oblique/.test(c.fontStyle)) look.is.push("italic");
      look.link = !!inside("a[href]");
      if (look.link) look.is.push("link"); else if (/underline/.test(line)) look.is.push("underlined");
      if (/line-through/.test(line)) look.is.push("crossed out");
      if (back && back !== "white" && back !== "black") look.is.push(`marked ${back}`);
      if (li) look.is.push(li.parentElement && li.parentElement.localName === "ol" ? "numbered list" : "bullet list");
      found.push([v, look, block]);
      for (const k of ["size", "color", "align"]) { const m = (most[k] = most[k] || {}); m[look[k]] = (m[look[k]] || 0) + v.length; }
    }
    const usual = (k) => Object.entries(most[k] || {}).sort((a, b) => b[1] - a[1])[0]?.[0];
    const size = Number(usual("size")), color = usual("color");
    for (const [v, look, block] of found) {
      const is = [...look.is];
      if (!is.includes("heading") && look.size > size * 1.1) is.push("larger"); else if (look.size < size * 0.9) is.push("smaller");
      if (look.color && look.color !== color && !look.link) is.push(look.color);
      if (look.align) is.push(look.align);
      const key = is.join(", "), last = runs[runs.length - 1];
      if (last && last.key === key && last.block === block) last.words[last.words.length - 1] += " " + v;
      else if (last && last.key === key && key) { last.words.push(v); last.block = block; } else runs.push({ key, words: [v], block });
    }
    const short = (v) => (v.length > 32 ? v.slice(0, 32) + "…" : v), told = runs.filter((x) => x.key && x.key !== "link");          // (a link is in the list itself)
    return told.slice(0, 8).map((x) => `${x.key}: ${x.words.slice(0, 4).map((v) => `"${short(v)}"`).join(" / ")}${x.words.length > 4 ? ` and ${x.words.length - 4} more` : ""}`).join("; ") + (told.length > 8 ? "; …" : "");
  };
  // one of the little boxes to choose a colour from: no words are in it
  const swatch = (el) => /^(gridcell|option|radio|menuitemradio)$/.test(el.getAttribute("role") || "") && !t(el.innerText) && !el.querySelector("input,button,a,select,textarea");
  const looks = (box) => { let v = ""; if (up(box) && up(box).isContentEditable) return []; try { v = dressed(box); } catch (e) { /* then not told */ } return v ? [`its words look like this: ${v}`] : []; };
  // "pressed" says how the marked words look: bold is on. Of the tools of a drawing board it is not told, it made the model go astray there.
  const writes = !!document.querySelector('[contenteditable=""],[contenteditable="true"],[contenteditable="plaintext-only"]');
  const state = (el) => {
    const s = [];
    if (el.type === "checkbox" || el.type === "radio" || ["checkbox", "radio", "switch"].includes(el.getAttribute("role")))
      s.push(el.checked || el.getAttribute("aria-checked") === "true" ? "checked" : "unchecked");
    if (el.getAttribute("aria-expanded")) s.push(el.getAttribute("aria-expanded") === "true" ? "open" : "closed");
    else if (el.localName === "summary" && el.parentElement && el.parentElement.localName === "details") s.push(el.parentElement.open ? "open" : "closed");
    if (el.getAttribute("aria-selected") === "true" || el.classList.contains("sel") || el.classList.contains("on"))
      s.push("selected");
    if (writes && el.getAttribute("aria-pressed") === "true") s.push("pressed");
    if (el.disabled || el.getAttribute("aria-disabled") === "true") s.push("disabled");
    if (swatch(el)) { const c = [el, ...el.querySelectorAll("*")].slice(0, 6).map((x) => hue(getComputedStyle(x).backgroundColor)).filter(Boolean).pop(); if (c) s.push(`colour ${c}`); }
    if (el.tagName === "SELECT") s.push(`"${el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : ""}"`);
    else if ((el.tagName === "INPUT" && !["checkbox", "radio", "submit", "button", "reset", "image"].includes(el.type)) || el.tagName === "TEXTAREA") {
      // what a password or payment field holds is never told, only whether it holds something
      s.push(!el.value ? "empty" : secret(el) ? "filled in" : `holds "${begin(el.value)}"`);
    } else if (el.isContentEditable) {
      const v = t(el.innerText);
      s.push(v ? `holds "${begin(v)}"` : "empty", ...(v ? looks(el) : []));
    }
    if (el.type === "range") s.push(`${el.min === "" ? 0 : el.min} to ${el.max === "" ? 100 : el.max}`);
    else if (el.getAttribute("role") === "slider" && el.getAttribute("aria-valuenow")) {
      const said = t(el.getAttribute("aria-valuetext")), now = el.getAttribute("aria-valuenow");
      s.push(`holds "${said && said !== now && said.length < 40 ? `${now} (${said})` : now}"`, `${el.getAttribute("aria-valuemin") || 0} to ${el.getAttribute("aria-valuemax") || 100}`);
    }
    // Something around it is see-through: nobody sees it. Buttons in a row are drawn like that until the mouse is
    // over the row: so it is told, with this beside it. (What stays like that is left out, see forNobody.)
    const a = up(el);
    if (a && a.nodeType === 1 && !a.checkVisibility({ opacityProperty: true })) s.push("hidden until the mouse is there");
    if (el.ownerDocument.activeElement === el || (el.getRootNode() !== el.ownerDocument && el.getRootNode().activeElement === el)) s.push("has the cursor");
    return s;
  };

  // By this a click knows that a control is still the one that was told: its words with their numbers, what it is;
  // one without words by its place in its form, its address and its picture.
  const mark = (el) => {
    const m = [letters(words(el)), letters(shows(el)), kind(el), real(el)];
    if (!m[0]) {
      const i = el.querySelector("img,use,path,i") || el;
      m.push(el.localName, el.type, el.name, el.getAttribute("href"), el.form ? [...el.form.elements].indexOf(el) : "",
        ...["src", "href", "class", "d"].map((a) => (i.getAttribute(a) || "").slice(0, 200)));
    }
    return JSON.stringify(m);
  };

  const from = Number(globalThis.brepperFrom) || 0;
  delete globalThis.brepperFrom;
  const list = [...every(page, document)];
  const seen = new Set(), around = new Set(), out = [], els = [], numbers = new Map(), marks = new Map(), areas = new Map();
  let n = from;
  for (const [, el] of list) if (el.hasAttribute("data-brepper-id")) el.removeAttribute("data-brepper-id");      // of an earlier look
  const take = (ctx, el, r, what, box) => {
    seen.add(el);
    if (box) areas.set(el, box);
    for (let a = el; a && !around.has(a); a = up(a)) around.add(a);
    n += 1;
    el.setAttribute("data-brepper-id", String(n));
    numbers.set(n, el);
    marks.set(n, mark(el));
    els.push(el);
    const c = { id: n, kind: what, name: words(el), state: state(el),
                x: Math.round(ctx.dx + r.left + r.width / 2), y: Math.round(ctx.dy + r.top + r.height / 2),
                w: Math.round(r.width), h: Math.round(r.height) };
    const more = { shows: shows(el), real: real(el), secret: secret(el), search: looksUp(el) };
    for (const k in more) if (more[k]) c[k] = more[k];
    if (box) {
      const v = t(box.innerText);
      if (v && !el.value) c.state = [...c.state.filter((x) => x !== "empty"), `holds "${begin(v)}"`, ...(box.isContentEditable ? looks(box) : [])];
    }
    // who a mail goes to stands in small boxes beside an empty field: told, or the mail looks like one to nobody
    if (c.state.includes("empty") && /^\W*(?:an|to|empfänger\w*|recipients?)\b.{0,20}$/i.test(c.name)) {
      let a = el.parentElement, names = "";
      for (let k = 0; a && k < 4 && !names && a.getBoundingClientRect().height <= 90 && a.querySelectorAll("input:not([type=hidden]),textarea").length < 2; k++, a = a.parentElement)
        names = t(a.innerText).replace(c.name, "").replace(/^\W*(?:an|to|empfänger|recipients?)\b\s*:?/i, "").replace(/\b(?:b?cc)\b/gi, "").trim();
      if (/[\p{L}]{2}/u.test(names)) c.state = [...c.state.filter((x) => x !== "empty"), `beside it: "${names.slice(0, 80)}"`];
    }
    if (el.localName === "select") {
      c.options = [...el.options].slice(0, 40).map((o) => t(o.text)).filter(Boolean);
      if (el.options.length > 40) c.count = el.options.length;
    }
    out.push(c);
  };
  for (const [ctx, el] of list) {
    if (out.length >= MAX) break;
    if (!Element.prototype.matches.call(el, PICK)) continue;        // (a form with a field "matches")
    if (el.localName === "tr" && cells(el, 2).length > 1) rows.add(el);
    // a label around a checkbox counts once: as the checkbox, with the label's words
    if (el.tagName === "LABEL" && (el.querySelector("input,select,textarea") || el.htmlFor)) continue;
    const r = el.getBoundingClientRect();
    if (!visible(ctx, el, r)) {
      // a checkbox drawn by its label (the box itself has no size): the label's place is its own
      const l = /^(checkbox|radio)$/.test(el.type) && el.labels && el.labels[0];
      const lr = l && l.getBoundingClientRect();
      const b = l ? null : boxOf(el), br = b && b.getBoundingClientRect();
      if (b && visible(ctx, b, br)) take(ctx, el, br, kind(el), b);
      // one that is see-through, with its picture drawn by what lies under it (a list of things to do)
      if (!l && /^(checkbox|radio)$/.test(el.type) && r.width >= 10 && r.height >= 10 && seenAt(ctx, el, r, 0.5, 0.5, true)
        && el.checkVisibility({ visibilityProperty: true })) { take(ctx, el, r, kind(el)); continue; }
      if (!l || !visible(ctx, l, lr)) continue;
      take(ctx, el, lr, kind(el));
      seen.add(l);
      continue;
    }
    take(ctx, el, r, kind(el), boxOf(el));
  }
  // a mere box that can have the cursor (the sheet of a calendar) is no control its cells are part of
  const holder = (a) => /^(div|section|main|article|aside|nav|ul|ol|table|tbody|form|span)$/.test(a.localName) && !a.getAttribute("role") && !a.getAttribute("onclick")
    && (a.innerText || "").length > 60;
  // what only says it is clickable by its pointer (suggestion lists, menus made of divs)
  for (const [ctx, el] of list) {
    if (out.length >= MAX) break;
    if (!/^(a|li|div|span|td|p)$/.test(el.localName) || seen.has(el) || el.children.length > 3) continue;
    const r = el.getBoundingClientRect();
    if (r.bottom < ctx.top || r.top > ctx.bottom || r.right < ctx.left || r.left > ctx.right) continue;
    // (a link without an address says what it is by its title or by what a script hung on it: the arrows of a calendar)
    const told = el.localName === "a" && !el.name && (el.title || el.getAttribute("onclick") || Object.keys(el.dataset).some((k) => k !== "brepperId"));
    const hand = ctx.win.getComputedStyle(el).cursor, carried = /^(grab|move)$/.test(hand);              // (a card that a script lets be moved)
    const bare = swatch(el);
    if (!told && !carried && !bare && hand !== "pointer") continue;
    const own = (el.innerText || "").trim() || (bare ? words(el) || state(el).join() : "");
    if (!own || own.length > 100) continue;
    if (!bare && el.parentElement && ctx.win.getComputedStyle(el.parentElement).cursor === (carried ? hand : "pointer")) continue;   // its parent counts
    if (around.has(el)) continue;                       // it holds a control of the list
    let in_ = false;
    for (let a = up(el); a && !in_; a = up(a)) in_ = seen.has(a) && !holder(a);
    if (in_ || !visible(ctx, el, r)) continue;
    take(ctx, el, r, carried ? "card" : bare ? kind(el) : "clickable");
  }
  // The lines of a list or table that open when they are clicked, and what else is large and clickable. Their words are
  // many, or a box to tick and a star are in them, so the look above passes them by; and the mail that is asked for is
  // then not there. A line that has a link of its own for the same is not told twice: the link says what else is in it.
  const ways = new Map();                     // line -> the listed links and buttons with words in it
  const lineOf = (el) => {
    for (let a = el.parentElement, n = 0; a && n < 8 && a !== el.ownerDocument.body; a = a.parentElement, n++) {
      if (a.getBoundingClientRect().height > 260) return null;
      if (/^(tr|li|article)$/.test(a.localName) || /^(row|listitem|option)$/.test(a.getAttribute("role") || "")) return a;
      const p = a.parentElement;
      if (p && a.className && [...p.children].filter((x) => x.tagName === a.tagName && x.className === a.className).length >= 3) return a;
    }
    return null;
  };
  els.forEach((e, i) => { if (!/^(link|button|clickable)$/.test(out[i].kind) || !out[i].name) return; const a = lineOf(e); if (a) ways.set(a, [...(ways.get(a) || []), i]); });
  const parts_ = (a) => [...a.children].slice(0, 3).map((x) => x.tagName).join();
  const kin = (a, b) => a.tagName === b.tagName && String(a.getAttribute("class") || "").split(/\s/)[0] === String(b.getAttribute("class") || "").split(/\s/)[0]
    && a.children.length > 0 && parts_(a) === parts_(b);          // (the chosen one has a class more)
  // the box around a list may have the hand as well: then each of its lines counts, not the box
  const listing = (p) => { const k = [...p.children]; return k.length > 1 && k.every((x) => kin(x, k[0])) && k.every((x) => x.getBoundingClientRect().width > 0.7 * p.getBoundingClientRect().width) && cells(k[0], 2).length > 1; };
  let many = 0;
  for (const [ctx, el] of list) {
    if (out.length >= MAX || many >= 60) break;
    if (!/^(tr|li|div|article|section|a|td|span|p|dl)$/.test(el.localName) || seen.has(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.bottom < ctx.top || r.top > ctx.bottom || r.right < ctx.left || r.left > ctx.right || r.width < 100 || r.height < 12 || r.height > 260) continue;
    if (ctx.win.getComputedStyle(el).cursor !== "pointer") continue;
    const p = el.parentElement, alike = p ? [...p.children].filter((x) => x.tagName === el.tagName) : [];
    if (listing(el) || p && ctx.win.getComputedStyle(p).cursor === "pointer" && !(/^(tr|li)$/.test(el.localName) && alike.length > 1) && !listing(p)) continue;       // its parent counts
    let in_ = false;
    for (let a = up(el); a && !in_; a = up(a)) in_ = seen.has(a) && !holder(a);
    if (in_ || !visible(ctx, el, r)) continue;
    const said = cells(el, 8);
    const letters_ = (xs) => xs.join(" ").replace(/[^\p{L}\p{N}]+/gu, "").length;
    if (!letters_(said)) continue;
    const links = els.filter((e, i) => e !== el && holds(el, e) && /^(link|button|clickable)$/.test(out[i].kind) && out[i].name);
    if (links.length === 1 && letters_([t(links[0].innerText)]) * 2 >= Math.max(...said.map((x) => letters_([x])))) continue;     // that link is what opens it
    if (links.length > 1 && letters_(links.map((e) => t(e.innerText))) * 2 >= letters_(said)) continue;
    // a line among others of its kind; one that stands alone may be a large button, and is judged as one
    if (alike.length > 1 && (/^(tr|li)$/.test(el.localName) || alike.filter((x) => kin(x, el)).length > 1) && said.length > 1) rows.add(el);
    take(ctx, el, r, rows.has(el) ? "row" : "clickable");
    many += 1;
  }
  // What a form has besides: a password field, an empty one too (what the browser filled in by itself no script
  // is told before the person does something), and the buttons that send it, when they are not in the list.
  const forms = new Map();
  const formOf = (el) => el.form || el.closest("form") || el.ownerDocument;
  for (const [, el] of list) {
    const holds = el.localName === "input" && el.type === "password", sends = !seen.has(el) && !!el.form && /^(submit|image)$/.test(el.type);
    if (!(holds || sends) || !el.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    const f = forms.get(formOf(el)) || {};
    if (holds) f.password = f.password === "filled in" || el.value || el.matches(":autofill") ? "filled in" : "empty";
    else f.sends = [...(f.sends || []), words(el), shows(el)].filter(Boolean).slice(0, 6);
    forms.set(formOf(el), f);
  }
  out.forEach((c, i) => { const f = forms.get(formOf(els[i])); if (f) c.form = f; });
  // the same words on several controls (a "Löschen" in each row): each says where it is
  // Its own part of the page: the largest one around it that holds none of its twins (a row, a card).
  const rowOf = (el, twins) => {
    let box = el.parentElement;
    while (box && box.parentElement && box.parentElement !== el.ownerDocument.body &&
           !twins.some((x) => box.parentElement.contains(x))) box = box.parentElement;
    return !box || twins.some((x) => box.contains(x)) ? "" : (box.innerText || "").replace(/\s+/g, " ");
  };
  const alike = new Map();                    // kind and name -> the places in `out` that have them
  out.forEach((c, i) => alike.set(c.kind + c.name, [...(alike.get(c.kind + c.name) || []), i]));
  const told = new Map();                     // number -> what it takes to know it again: its mark, its row and those of its twins
  out.forEach((c, i) => {
    const same = alike.get(c.kind + c.name);
    if (same.length > 1) {
      const row = rowOf(els[i], same.filter((j) => j !== i).map((j) => els[j]));
      const where = row.replace(c.name, "").trim().slice(0, 50);
      if (where) c.in = where;
      if (same[0] === i) same.rows = [];
      same.rows.push(row.slice(0, 400));
    }
    told.set(c.id, { what: c.kind, mark: marks.get(c.id), same, at: same.indexOf(i) });
  });
  // the link of a line whose first cells stand beside it: the subject says who the mail is from
  for (const [line, own] of ways) {
    const c = out[own[0]];
    if (c.in || rows.has(line) || c.kind === "button") continue;
    const said = cells(line), at = said.findIndex((x) => letters(x) && letters(c.name).includes(letters(x).slice(0, 40)));
    const before = said.slice(0, at < 0 ? 2 : at).filter((x) => x.length <= 60 && !letters(c.name).includes(letters(x)));
    if (before.length) c.in = before.slice(0, 2).join(" · ").slice(0, 50);
  }
  // A link in one of several boxes built alike (an article, a mail, a product): what the box says beside it, whose it
  // is or what it costs. Only words that are no link and no button themselves: a menu says nothing about its entries.
  const besideIt = (el) => {
    for (let a = el.parentElement, n = 0; a && n < 6 && a !== a.ownerDocument.body && a.parentElement; a = a.parentElement, n++) {
      const like = (x) => x !== a && x.localName === a.localName && (x.classList[0] || "") === (a.classList[0] || "") && x.querySelector("a[href]");
      let others = 0;
      for (let x = a.parentElement.firstElementChild, i = 0; x && i < 60 && others < 2; x = x.nextElementSibling, i++) if (like(x)) others++;
      if (others < 2) continue;
      const w = a.ownerDocument.createTreeWalker(a, 4), said = [];
      let i = 0, long = 0;
      for (let x = w.nextNode(); x && i < 120; x = w.nextNode(), i++) {
        const p = x.parentElement, s = t(x.data);
        if (!s || !/[\p{L}\p{N}]/u.test(s) || !p || p.closest("a[href],button,select,textarea,script,style,[role=button]") || !p.checkVisibility({ visibilityProperty: true })) continue;
        long += s.length;
        if (s.length <= 60) said.push(s);
      }
      if (!said.length && !long) continue;      // only a wrapper around the link: the box is further up
      return i < 120 ? said.slice(0, 3).join(" · ").slice(0, 60) : "";
    }
    return "";
  };
  let told_ = 0;
  out.forEach((c, i) => {
    if (c.in || c.kind !== "link" || rows.has(els[i]) || t(c.name).length < 3 || told_ > 80) return;
    told_++;
    const said = besideIt(els[i]);
    if (said) c.in = said;
  });
  // The control that has taken the place of one the page drew anew since it was told (a list with prices does so all
  // the time): the only one with its mark, or the one in the same row. Where the figures in the rows go on, all
  // rows have to be the same ones in the same order otherwise. null: none, or it is not sure which.
  const noDigits = (s) => s.replace(/[\d.,]+/g, "#");
  const again = (number) => {
    const was = told.get(number);
    if (!was) return null;
    const now = [];
    for (const [ctx, el] of every(page, document)) {
      if (el.matches(PICK) && kind(el) === was.what && mark(el) === was.mark && visible(ctx, el, el.getBoundingClientRect())) now.push(el);
      if (now.length > was.same.length) return null;
    }
    if (now.length !== was.same.length) return null;
    let el = now[0];
    if (now.length > 1) {
      const rows = now.map((e) => rowOf(e, now.filter((x) => x !== e)).slice(0, 400)), row = was.same.rows[was.at];
      const hits = row ? now.filter((e, i) => rows[i] === row) : [];
      if (hits.length === 1) el = hits[0];
      else if (!hits.length && row && rows.every((r, i) => noDigits(r) === noDigits(was.same.rows[i])) && new Set(rows.map(noDigits)).size === rows.length) el = now[was.at];
      else return null;
    }
    numbers.set(number, el);
    el.setAttribute("data-brepper-id", String(number));
    return el;
  };
  globalThis.brepperTree = { numbers, marks, areas, rows, mark, letters, words, kind, secret, again, others, last: n,
    forNobody: (el) => { near = new Map(); return forNobody(el); } };

  const s = document.scrollingElement || document.documentElement;
  return JSON.stringify({ url: location.href, title: document.title, lang: document.documentElement.lang || "", type: document.contentType, vw, vh, dpr: devicePixelRatio,
                          screen: [screenX, screenY, outerWidth, outerHeight, innerWidth, innerHeight],
                          scrollable: s.scrollHeight > vh + 4,
                          below: Math.max(0, Math.round(s.scrollHeight - scrollY - vh)),
                          controls: out });
})()
