// What the extension's tests stand on: Playwright (found where it is installed), a copy of the extension that
// speaks to ports of the test alone, Chromium with a throw-away profile, and a stand-in for Brepper: the
// receiver (POST /ingest) and the bridge (WebSocket, RFC 6455, text frames).
import { createRequire } from 'node:module';
import { createHash, createHmac, randomBytes } from 'node:crypto';
import http from 'node:http';
import { cpSync, existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const here = dirname(fileURLToPath(import.meta.url));
export const EXTENSION = join(here, '..', '..', 'browser-extension');
export const ID = 'jnminmkbdigdimjghihcccpjokdkmpjc';
export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function playwright() {
  for (const dir of [process.env.BREPPER_PLAYWRIGHT, here, join(here, '..', '..', '..', 'brepper-recall')]) {
    if (!dir) continue;
    try { return createRequire(join(dir, 'x.js'))('playwright'); } catch (e) { /* the next place */ }
  }
  throw new Error('Playwright is missing: `npm install` in tests/extension, or set BREPPER_PLAYWRIGHT');
}
export const { chromium } = playwright();

export function chromeFile() {
  if (process.env.BREPPER_CHROMIUM) return process.env.BREPPER_CHROMIUM;
  const own = chromium.executablePath();
  if (existsSync(own)) return own;
  const base = join(process.env.LOCALAPPDATA || '', 'ms-playwright');
  const dirs = existsSync(base) ? readdirSync(base).filter((d) => /^chromium-\d+$/.test(d)).sort() : [];
  const exe = dirs.length ? join(base, dirs.pop(), 'chrome-win64', 'chrome.exe') : own;
  if (!existsSync(exe)) throw new Error('no Chromium: `npx playwright install chromium`, or set BREPPER_CHROMIUM');
  return exe;
}

export async function freePort() {
  const s = http.createServer();
  await new Promise((r) => s.listen(0, '127.0.0.1', r));
  const { port } = s.address();
  await new Promise((r) => s.close(r));
  return port;
}

// What Brepper and the extension prove to each other (docs/recall-and-pc.md, "Who is who"), here one for all tests
export const SECRET = randomBytes(32).toString('hex');
export const prove = (secret, data) => createHmac('sha256', Buffer.from(secret, 'hex')).update(data).digest('hex');

// The extension as it is, but for the two ports (a test never speaks to the Brepper of this computer) and with
// the pair.json Brepper puts beside it (secret null: none).
export function copyExtension(port, doItPort, change, secret = SECRET) {
  const dir = mkdtempSync(join(tmpdir(), 'brepper-ext-'));
  cpSync(EXTENSION, dir, { recursive: true });
  const edit = (file, f) => { const p = join(dir, file); writeFileSync(p, f(readFileSync(p, 'utf8'))); };
  edit('background.js', (s) => s.replace(/const DEFAULT_SINK_PORT = \d+;/, `const DEFAULT_SINK_PORT = ${port};`));
  edit('bridge.js', (s) => s.replace("'ws://127.0.0.1:8767/brepper-do'", `'ws://127.0.0.1:${doItPort}/brepper-do'`));
  if (!readFileSync(join(dir, 'bridge.js'), 'utf8').includes(`:${doItPort}/`) || !readFileSync(join(dir, 'background.js'), 'utf8').includes(`= ${port};`)) throw new Error('the ports of the copy could not be set');
  if (secret) writeFileSync(join(dir, 'pair.json'), JSON.stringify({ secret }));
  if (change) change({ dir, edit });
  return { dir, edit, remove: () => rmSync(dir, { recursive: true, force: true }) };
}

export async function launch({ dir, args = [], viewport = { width: 1280, height: 900 }, headless = true, profile = null, developer = false, ...rest } = {}) {
  const own = !profile;
  profile = profile || mkdtempSync(join(tmpdir(), 'brepper-profile-'));
  const ctx = await chromium.launchPersistentContext(profile, {
    executablePath: chromeFile(), headless, viewport, locale: 'de-DE', ...rest,
    args: [...(headless ? ['--headless=new'] : []), `--disable-extensions-except=${dir}`, `--load-extension=${dir}`,
      '--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable', ...args],
  });
  const worker = async () => ctx.serviceWorkers().find((w) => w.url().includes(ID)) || ctx.waitForEvent('serviceworker', { timeout: 20000 });
  const sw = await worker();
  if (developer) {
    // "Load unpacked" needs developer mode; without it the browser switches the extension off when it reloads itself
    const p = await ctx.newPage();
    await p.goto('chrome://extensions/');
    await p.evaluate(() => chrome.developerPrivate.updateProfileConfiguration({ inDeveloperMode: true }));
    await p.close();
  }
  return { ctx, sw, worker, profile, close: async () => { await ctx.close().catch(() => {}); if (own) rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } };
}

// ------------------------------------------------------------------ the stand-in for Brepper
const GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';
function frame(text) {
  const b = Buffer.from(text);
  const head = b.length < 126 ? Buffer.from([0x81, b.length])
    : b.length < 65536 ? Buffer.from([0x81, 126, b.length >> 8, b.length & 255])
      : (() => { const h = Buffer.alloc(10); h[0] = 0x81; h[1] = 127; h.writeBigUInt64BE(BigInt(b.length), 2); return h; })();
  return Buffer.concat([head, b]);
}
function reader(onText, onClose) {
  let buf = Buffer.alloc(0), parts = [];
  return (chunk) => {
    buf = Buffer.concat([buf, chunk]);
    for (;;) {
      if (buf.length < 2) return;
      const fin = buf[0] & 0x80, op = buf[0] & 15, masked = buf[1] & 0x80;
      let len = buf[1] & 127, at = 2;
      if (len === 126) { if (buf.length < 4) return; len = buf.readUInt16BE(2); at = 4; } else if (len === 127) { if (buf.length < 10) return; len = Number(buf.readBigUInt64BE(2)); at = 10; }
      const mask = masked ? buf.subarray(at, at + 4) : null;
      if (masked) at += 4;
      if (buf.length < at + len) return;
      const data = Buffer.from(buf.subarray(at, at + len));
      if (mask) for (let i = 0; i < data.length; i++) data[i] ^= mask[i & 3];
      buf = buf.subarray(at + len);
      if (op === 8) { onClose(); return; }
      if (op === 0 || op === 1) { parts.push(data); if (fin) { onText(Buffer.concat(parts).toString('utf8')); parts = []; } }
    }
  };
}
// secret null: something that holds the port and knows no secret; it asks all the same (self.settings, ask).
export async function brepper({ port = 0, path = '/bridge', settings = null, status = 204, secret = SECRET } = {}) {
  const lines = new Set();
  const heard = [];                 // hello, ping, focus
  const batches = [];
  const origins = [];
  const waiting = new Map();
  const raw = [];                   // every line and every request as it came
  const self = { raw, settings, status, heard, batches, origins, blocks: () => batches.flatMap((b) => b.blocks.map((x) => ({ ...x, page: b.session.url, title: b.session.title }))) };
  const server = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    raw.push(`${req.method} ${req.url} ${Buffer.concat(chunks)}`);
    if (req.method === 'POST' && req.url === '/ingest') {
      origins.push(req.headers.origin);
      if (secret && req.headers['x-brepper-proof'] !== prove(secret, Buffer.concat(chunks))) { self.unproven = (self.unproven || 0) + 1; res.writeHead(401); res.end(); return; }
      if (self.status === 204) batches.push(JSON.parse(Buffer.concat(chunks).toString('utf8')));
      res.writeHead(self.status); res.end(); return;
    }
    res.writeHead(404); res.end();
  });
  let seq = 0;
  server.on('upgrade', (req, socket) => {
    if (req.url !== path) { socket.destroy(); return; }
    origins.push(req.headers.origin);
    const key = createHash('sha1').update(req.headers['sec-websocket-key'] + GUID).digest('base64');
    socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${key}\r\n\r\n`);
    const line = { socket, hello: null };
    lines.add(line);
    const gone = () => { lines.delete(line); socket.destroy(); for (const [id, w] of waiting) if (w.line === line) { waiting.delete(id); w.reject(new Error('the line broke')); } };
    const known = () => { line.hello = line.said; heard.push(line.said); if (self.settings) self.call('settings', self.settings, 5000, line).catch(() => {}); };
    socket.on('data', reader((text) => {
      raw.push(text);
      const m = JSON.parse(text);
      if (path === '/bridge' && !line.hello) {
        if (m.hello) {
          line.said = m; line.nonce = randomBytes(32).toString('hex');
          if (!secret) { if (self.greet) for (const x of self.greet(m)) socket.write(frame(JSON.stringify(x))); return; }
          if (!m.nonce) { self.strangers = (self.strangers || 0) + 1; socket.end(Buffer.from([0x88, 2, 0x11, 0x31])); return; }     // 4401
          socket.write(frame(JSON.stringify({ nonce: line.nonce, proof: prove(secret, `brepper:${self.port}:${m.nonce}:${line.nonce}`) })));
        } else if (secret && line.said && m.proof === prove(secret, `extension:${self.port}:${line.said.nonce}:${line.nonce}`)) known();
        else if (secret) gone();
        return;
      }
      if (m.id !== undefined) { const w = waiting.get(m.id); waiting.delete(m.id); if (w) w.resolve(m); return; }
      heard.push(m);
      if (m.hello) line.hello = m;
    }, gone));
    socket.on('close', gone); socket.on('error', gone);
  });
  await new Promise((r, j) => { server.once('error', j); server.listen(port, '127.0.0.1', r); });
  self.port = server.address().port;
  self.connected = () => [...lines].some((l) => l.hello);
  self.hello = () => [...lines].map((l) => l.hello).find(Boolean);
  self.wait = async (ms = 20000) => { const end = Date.now() + ms; while (!self.connected()) { if (Date.now() > end) throw new Error('the extension did not connect'); await sleep(30); } return self.hello(); };
  // the raw answer, `error` included
  self.ask = (op, args = {}, ms = 40000, line = [...lines].filter((l) => l.hello).pop()) => new Promise((resolve, reject) => {
    if (!line) { reject(new Error('not connected')); return; }
    const id = ++seq;
    const t = setTimeout(() => { waiting.delete(id); reject(new Error(`no answer to ${op} within ${ms} ms`)); }, ms);
    waiting.set(id, { line, resolve: (m) => { clearTimeout(t); resolve(m); }, reject: (e) => { clearTimeout(t); reject(e); } });
    line.socket.write(frame(JSON.stringify({ id, op, ...args })));
  });
  self.call = async (op, args, ms, line) => { const r = await self.ask(op, args, ms, line); if (r.error) throw new Error(r.error); return r; };
  self.close = () => new Promise((r) => { for (const l of lines) l.socket.destroy(); server.closeAllConnections(); server.close(() => r()); });
  return self;
}

export async function pages(routes) {
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, 'http://x');
    const f = routes[url.pathname] ?? routes['*'];
    const out = typeof f === 'function' ? await f(url, req, res) : f;
    if (res.writableEnded || out === true) return;
    if (out === undefined || out === null) { res.writeHead(404, { 'content-type': 'text/html' }); res.end('<h1>404</h1><p>There is no such page.</p>'); return; }
    if (typeof out === 'object') { res.writeHead(out.status || 200, { 'content-type': 'text/html; charset=utf-8', ...(out.headers || {}) }); res.end(out.body || ''); return; }
    res.writeHead(200, { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'no-store' });
    res.end(out);
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  return { port, base: `http://127.0.0.1:${port}`, other: `http://localhost:${port}`, routes, close: () => new Promise((r) => { server.closeAllConnections(); server.close(() => r()); }) };
}
export async function until(f, ms = 5000, every = 40) {
  const end = Date.now() + ms;
  for (;;) { const v = await f(); if (v) return v; if (Date.now() > end) return v; await sleep(every); }
}
