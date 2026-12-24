// How long a page is really looked at (with the reader, only while Recall is on). A page counts while it is
// visible, its window is the one in front, and the person did something in it not long ago; a video that
// plays counts too. Nothing is noted of what they do, only that they are there. The background decides, as for
// every text, whether this page may be read at all, and passes the seconds on.
(() => {
  if (window.top !== window || globalThis.__brepperDwell) return;
  globalThis.__brepperDwell = true;
  const PDF = document.contentType === 'application/pdf';    // the browser's viewer: what happens in it is not heard here
  const TICK = 2000, SAY = 15000, STILL = PDF ? 600000 : 90000;
  const here = () => location.href.split('#')[0];
  let at = here(), ms = 0, last = performance.now(), moved = last, timer = 0;

  const alive = () => { try { return !!chrome.runtime.id; } catch (e) { return false; } };
  const playing = () => [...document.querySelectorAll('video')].some((v) => !v.paused && !v.ended && v.readyState > 2 && v.clientWidth > 200);
  function tell() {
    if (ms >= 1000) try { chrome.runtime.sendMessage({ t: 'dwell', at, ms: Math.round(ms), pdf: PDF, title: PDF ? String(document.title || '').slice(0, 300) : '' }).catch(() => {}); } catch (e) { end(); }
    ms = 0;
  }
  function tick() {
    const now = performance.now(), d = Math.min(now - last, 2 * TICK);
    last = now;
    // switched off (reading.js), or the extension was loaded again
    if (globalThis.__mitlesenRunning === false || !alive()) { end(); return; }
    if (document.visibilityState === 'visible' && document.hasFocus() && (now - moved < STILL || playing())) ms += d;
    if (here() !== at) { tell(); at = here(); }
    if (ms >= SAY) tell();
  }
  const run = () => { if (!timer) { last = moved = performance.now(); timer = setInterval(tick, TICK); } };
  const rest = () => { if (timer) { tick(); clearInterval(timer); timer = 0; } tell(); };
  const seen = () => { if (document.visibilityState === 'visible') run(); else rest(); };
  const alone = new AbortController();
  function end() { clearInterval(timer); timer = 0; ms = 0; alone.abort(); globalThis.__brepperDwell = false; }
  const quiet = { capture: true, passive: true, signal: alone.signal };
  for (const e of ['scroll', 'wheel', 'pointermove', 'pointerdown', 'keydown', 'touchmove']) addEventListener(e, () => { moved = performance.now(); }, quiet);
  document.addEventListener('visibilitychange', seen, quiet);
  addEventListener('pagehide', rest, quiet);
  addEventListener('pageshow', seen, quiet);
  seen();
})();
