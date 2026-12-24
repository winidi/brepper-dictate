# Recall and Do it: how the parts fit together

Two optional parts of Brepper, each with its own switch, both off until the person turns them on:

- **Recall** ("Where did I see that?"): a browser extension reads along, Brepper keeps the text in a database on this
  computer, a local model finds the place again, and Brepper opens the page and marks the passage.
- **Do it** ("Open …", "Do …"): what is said is done on this computer. Common commands run at once, without a model; the
  rest is worked out step by step by a local model that reads the real buttons and fields, and goes by a picture of the window
  where there are none.

Everything stays on this computer or in the person's own network (`local_model.is_own`), unless the person chooses a
cloud model with their own key ([cloud.md](cloud.md)): off at first, never a silent change, and shown while it works.

```
 browser extension ──ws/http 127.0.0.1:28791──► recall_server.py ──► recall_store.py (SQLite)
   (browser-extension/)       ▲                    │ Bridge                ▲
                              │                    │                       │
                              └── show / open / click … ◄── recall_show.py │
                                                   ▲            ▲          │
 circle (gui.py) ── "Recall" ── recall_agent.py ───┼────────────┴──────────┘
        │                              └── local_model.py ──► any OpenAI-compatible server of the person's own
        └────────── "Do it" ── 1. pc_commands.py (no model) ── pc_open.py, pc_windows.py
          (or do_key)    ├──── 2. pc_agent.py (model) ── win_controls.py, Bridge
                         └──── 3. pc_picture.py ── doer.py (planner that sees) ── screen_hand.py ── win_hand.py / x11_hand.py
                                                         └── dexter_bridge.py (optional, Linux/X11: shows a place, presses nothing)
                    all three ask pc_guard.py before every step
 assist_service.py starts and stops store, server and bridge as the settings say.
```

## Settings (core.DEFAULT_CONFIG)

| key | default | meaning |
|---|---|---|
| `recall_enabled` | `False` | Recall on: store, receiver, entry on the circle |
| `recall_paused` | `False` | nothing is read for now, what is there stays |
| `recall_typed` | `True` | also what the person typed (never passwords or card numbers) |
| `recall_secret_pages` | `True` | also pages that hold a password or card field (never the field) |
| `recall_categories` | `{}` | kinds of pages to read, over the extension's own defaults (`blocklist.json`) |
| `recall_blocklist` | `[]` | the person's own list of sites never read |
| `recall_days` | `-1` | how long it is kept; -1 = for good (notes always stay) |
| `recall_note_signs` | `True` | a small sign at the edge of pages the person made a note on |
| `pc_enabled` | `False` | Do it on |
| `pc_ask` | `"risky"` | ask back before: `"risky"` steps, or `"always"` before every step that changes something |
| `pc_on_touch` | `"go_on"` | the person uses the mouse or the keys while a task runs: `"go_on"` (it keeps its window and tab, `pc_place.py`; Windows only) or `"stop"` |
| `pc_pictures` | `True` | the local model may also get a picture of the window |
| `pc_learn` | `True` | ways that worked are remembered on this computer (`pc_ways.py`) |
| `pc_wishes` | `""` | what goes for all tasks, in the person's own words; given to the model with each one (also to one in the cloud), never a yes |
| `pc_never` | `""` | programs and sites Brepper keeps out of, with commas; password managers always (`pc_guard.kept_out`) |
| `do_key` | `""` | hold it alone, say the task, let go |
| `do_agreed` | `False` | the person has said yes to the one-time question |
| `do_put_right` | `True` | words heard wrong are put right with the names on the screen ([misheard.py](#words-heard-wrong-misheardpy-words)) |
| `stt_screen_names` | `False` | a speech recognition outside the own network may be told names of the window in front |
| `do_pointer` | `False` | an ordinary task shows with the drawn pointer what it presses, while its window is in front |
| `do_ask_bot` | `False` | facts about the person (name, address) may be asked of their bot |
| `do_trace` | `False` | every task leaves its steps under `do-runs/` |
| `do_dexter_python`, `do_dexter_url`, `do_dexter_device`, `do_dexter_autostart`, `do_dexter_hf_home` | | Dexter, on Linux |
| `assist_port` | `28791` | receiver and bridge, 127.0.0.1 only |
| `assist_url`, `assist_model`, `assist_key` | `""` | the model for both; empty: see `local_model.choices` |
| `assist_allow_remote` | `False` | allow a model outside the person's own network |
| `assist_where` | not set | `here`, `server` or `cloud`; not set: `server` when there is an `assist_url`, else `here` |
| `cloud_…` | not set | provider, key, model, limit and the yes for a cloud model, see [cloud.md](cloud.md) |

## assist_service.py

`AssistService(cfg, on_change=None)`: `apply(cfg)` carries out the settings (its own thread does the work, a slow disk never holds
up the window), `stop()`, `status()` for the settings page, `.store` (`None` while Recall is off), `.bridge` (always there).
`extension_dir()`: the folder the person loads the extension from, a copy in the data folder, renewed when a newer Brepper brings a
newer one. `browser-extension/build.json` holds `{"version", "build"}`; `build` goes up with every change of the extension's files. An
extension in the browser with another build than the one that came with Brepper is told to load itself again (op `update`).

## recall_store.py

`RecallStore(path)`: the schema of brepper-recall's `recall-test/server.py` (a database written by it opens as it is;
columns are only added). One writer behind a lock, readers with their own connection (WAL).

- `ingest(batch, own_origins=()) -> (stored, ignored)`
- `search(q, limit=30, seen_only=False, typed_only=False, show_all=False, host="", since=None, until=None) -> {"q", "mode", "hits"}`
  A hit holds everything the test receiver's hit holds, and `block` (row id of the lead block) and `page` (row id of its page session).
- `history(host="", limit=100, before=None, show_all=False, since=None)`, `stats()`, `prefs()`, `set_hide(kinds)`
- `around(block, lines=12) -> list[str]`: the lines of the same page around a block, in document order
- `page_text(page, at="", max_chars=20000) -> str`
- `forget(host="", since=None, until=None, page=None, everything=False) -> int`: really gone from the file (not only unlinked)
- `places(host="", q="", since=None, until=None, limit=200, before=None)`: the pages, newest visit first (the history window)
- `sites()`, `counts()` (cheap, for the status line), `keep_days(days) -> int`, `close()`
- `read_time(page, at) -> (ms, measured)`: how long a visit was looked at. The extension counts the seconds a page is in front and
  somebody is there (`dwell.js`, field `read` of a batch); for visits from before that it is guessed from the times of the texts and
  their length, `measured` is `False` then, and the answers say "estimated".
- `struck(text, extra)`, `marked(block)`: what was crossed out on the page (an old price). The model gets it as `~~129,00 €~~`; an answer
  that gives a crossed-out number as the current one is thrown away (`recall_agent.no_longer`). Quotes stay as they stood there.
  Counts as crossed out: `<s>`, `<del>`, `line-through`, and a thin line a shop draws across a short price itself.
- Addresses are kept without what is good for one visit only (`recall_address.settled`: sign-in tokens, session numbers, campaign
  marks). `recall_address.page_key(url)` says whether two addresses are the same page.

### Notes (recall_notes.py, part of the store)

A note is a thought of the person's own. It never mixes with what pages say: own table, own search, own look in the answer, and it
stays when the page is forgotten or the days to keep are over; it goes when the person deletes it, or says so when forgetting a time.

`add_note(text, url="", title="", at=None, quote="", source="voice", lines=(), marked=False, heading="", second=None, pdf_page=None,
app="", window="") -> note`, `change_note(id, text)`, `delete_note(id | [ids])`, `note(id)`, `notes(q="", url="", host="", since=None,
until=None, limit=200)`, `count_notes(…)`, `note_counts()` (address: how many), `export_notes("markdown" | "json" | "text")`.
`quote` is what stood in the middle of the window (`marked`: what the person had marked, only that is shown as a quote), `second` the
time in a video, `pdf_page` the page of a PDF. Without `url`: `app` and `window` say where it was.

**To keep a note from another part of Brepper** (a conversation, a command), use the service, not the store:

```python
place = service.note_place(front)       # when the person begins to speak: they may go on before they are done (up to 3 s, not on the window's thread)
note = service.add_note("Heizkörper im Flur zuerst", place=place, source="live")
```

`note_place` asks the browser when a browser is in front, else it takes the program and the title of its window; places that
`pc_guard` keeps out (password managers, banking) and private windows give no title and no address. `add_note` raises `NoteError` or
`StoreError` with a sentence. `service.show_note(note)` opens the page at that place. "Notiz: …" said to Recall does all this itself.

In the history window (recall_ui.py) the chip "Notes" lists them alone, with search; a page that has some says so in its row and shows
them above its text, set apart from what the page says. There a note can be typed to a page, changed, deleted, and all of them saved
as Markdown, text or JSON.

## recall_controls.py: what the person decides about the memory

Part of `AssistService`. Nothing here needs the window's thread, but `forget` can take seconds with a large memory.

- `pause_for(minutes) -> until (ms)`, `go_on()`, `paused()`, `paused_until()`: a pause that ends by itself, also over a restart. The
  switch `recall_paused` stays the pause without an end.
- `forget("hour" | "today" | "week" | "site" | "page" | "period" | "everything", host=, page=, at=, since=, until=, notes=False) ->
  {"texts", "notes"}`: gone from the file, not only unlinked. `forget_page(url)`: every visit of a page.
- `what_is_kept()`: everything a page of controls shows: `pages`, `texts`, `typed`, `notes`, `sites`, `bytes`, `since`, `days`, `path`,
  `paused`, `paused_until`, `never` and `read` (kinds of pages with their labels), `own_sites`, `private_windows` (always `False`),
  `disk` (`"encrypted"`, `"open"`, `""`: whether Windows encrypts the drive the memory lies on).
- `notes(q, …)`, `change_note`, `delete_note`, `export_notes(form)`.

The window for it is `recall_memory_ui.MemoryWindow(service, parent)` ("Was Recall sich merkt"): how it stands with a pause of an hour,
what is kept in numbers, forgetting (the last hour, today, seven days, a site, everything; "auch meine eigenen Notizen" is off), what
is never read, and whether Windows encrypts the drive. It opens from the history window ("Was gespeichert ist …") and from the
settings, next to the state of Recall.

Notes and models: a model at home reads the notes that may fit a question. A model elsewhere (a cloud model, or a server outside the
person's own network) gets none of them, not as an answer, not as "the question before" and not from the PC control's memory of the
conversation (`recall_talk.Talk.notes_stay`); Recall then finds them by their words alone and shows them itself.

### Why the file is not encrypted by Brepper itself (yet)

What protects it now: it lies in the user's own folder (other users of the computer cannot read it), and with BitLocker or device
encryption it is unreadable on a stolen or thrown-away disk. Encrypting single fields would end the search. Encrypting the whole file
works and was measured (sqlcipher3 0.7.0, SQLCipher 4.22, FTS5 included, the key wrapped with DPAPI in 1.3 ms; 89,000 passages): search
median 1.4 → 2.2 ms, slowest 19 → 40 ms, opening 1 → 8 ms, writing the same, converting 36 MB 0.3 s. It would add protection where the
drive is not encrypted: a stolen disk, a backup, a copied folder. It would add none against a program that runs as the person: that one
can ask Windows for the key just as Brepper does. And it costs: a compiled dependency (2.5 MB) with an SQLite of its own, a lost
memory when the Windows account is set up anew (DPAPI's key goes with it), so a recovery key has to be shown once. Recommended as a
step of its own with that recovery key, not as a side effect; until then the page says plainly whether the drive is encrypted.

## recall_server.py

`RecallServer(service, port)`: a threaded HTTP server on 127.0.0.1. `start() -> bool` (`.error`: a sentence when it cannot), `stop()`.

- `POST /ingest`: the extension's batches (docs/capture-spec.md in brepper-recall). 204; 503 while Recall is off or paused.
- `GET /bridge`: WebSocket (RFC 6455, text frames), the extension's line to Brepper.
- `GET /hello`: `{"brepper": "<version>"}`, nothing else. Everything else is 404. No page is served, nothing stored is readable over HTTP.
- Every request needs one of our own Host names; `/ingest` and `/bridge` need the Origin `chrome-extension://<EXTENSION_ID>`.

### Who is who (the pair)

Every user of a computer can open a port on 127.0.0.1, and any program can write an Origin. So both sides prove that they can read a
file only this user can read: `pair.json` in `assist_service.extension_dir()`, `{"secret": "<64 hex digits>"}`, made once with
`secrets.token_bytes(32)`, mode 0600, kept when the extension's files are renewed. The extension reads it with
`fetch(chrome.runtime.getURL("pair.json"), {cache: "no-store"})`; the manifest has no `web_accessible_resources`, so pages cannot.
All proofs are HMAC-SHA256 with the 32 bytes of the secret over UTF-8 text, as lower-case hex, compared in constant time.

1. extension: `{"hello": "brepper", "version", "build", "browser", "nonce": N1}` (N1, N2: 32 random bytes as hex, new per connection;
   port: in decimal digits, the one the extension connects to and the one Brepper listens on, so nobody can pass the handshake through
   from one port to another)
2. Brepper: `{"nonce": N2, "proof": HMAC("brepper:" + port + ":" + N1 + ":" + N2)}`
3. extension checks it. Wrong or missing after 5 s: it closes the line and does nothing that was asked. Right: `{"proof": HMAC("extension:" + port + ":" + N1 + ":" + N2)}`
4. Brepper checks it. Only then the extension counts as connected, is told the settings and can be asked. Wrong or none within 5 s: closed with 4401.

`POST /ingest` carries the header `X-Brepper-Proof: HMAC(<the bytes of the body>)`, else 401; the extension posts only while its line
is proven. An extension without `pair.json` (loaded from another folder) says hello without a nonce; Brepper closes with 4401 and
`status()["stranger"]` is true, so the settings page can say what to do.

**By code**, for an extension that does not come from Brepper's folder (another folder, one day a store): the settings page then
shows "Copy the code", `brepper:<port>:<the 64 hex digits>` (`assist_service.pair_code`), and the extension's own window takes it
(`pair.js`). It is the same secret, so the meeting above is the same and nothing weaker stands beside it. The code is never shown; it
goes to the clipboard past its history and the cloud clipboard and leaves it after two minutes. The extension keeps it as a key that cannot be read out,
in its own IndexedDB. With a pasted key and a `pair.json` the two take turns until one is right. For a store: it gives the extension an
id of its own, which has to join `EXTENSION_ID` in `recall_server.py` (`RecallServer(ids=…)`), and wants a manifest without `key`.

The old line to "Do it" (8767) has no such proof. The extension keeps it closed unless it took the place of "Brepper Do it"
(`onInstalled` with a `previousVersion` below 1) or the person switches it on in the extension's own page.

### The bridge

JSON text frames. The extension connects, says `{"hello": "brepper", "version": "1.0.0", "build": "12", "browser": "Brave"}` and
sends `{"ping": 1}` every 20 s (it keeps the service worker awake). Brepper answers the hello with the settings and asks:

`{"id": 7, "op": "show", …}` → `{"id": 7, …result…}` or `{"id": 7, "error": "…"}`

`Bridge.connected()`, `Bridge.clients()`, `Bridge.call(op, timeout=10, **args) -> dict` (raises `BridgeError`, str() is a sentence),
`Bridge.push_settings()`. With several browsers connected, a call goes to the one used last (the extension says `{"focus": true}`
when one of its windows comes to the front).

| op | arguments | result |
|---|---|---|
| `update` | | loads the extension's files again, once per build |
| `settings` | `recall`, `paused`, `typed`, `secretPages`, `categories`, `blocklist`, `notes` (`{address: count}`, or `false`: no signs) | `{}`; without `recall: true` nothing is read |
| `show` | `url`, `link`, `quote`, `lines` (more lines of the item), `at`, `wait` (s, 25) | `{"how": "exact" \| "close" \| "gone" \| "blocked", "why", "over", "tab", "url", "text", "marked", "ms"}` |
| `open` | `url`, `reuse`, `behind` | `{"tab", "url", "title"}` |
| `hold` | `tab` (default: the one in front), `none` | `{"hold", "tab", "url", "title", "active"}`: the tab of a task. With `hold` as an argument every op below works in that tab, seen or not; the hold goes along to a tab that a step opens, and back when that one closes right after |
| `held`, `let_go` | `hold` | where the held tab is now; an error when it was closed. `let_go` ends the hold (so does a quarter of an hour without an op) |
| `tabs` | | `{"tabs": [{"tab", "window", "title", "url", "active", "audible"}]}` |
| `activate`, `close`, `reload`, `back`, `forward` | `tab` (default: the one in front) | `{"tab", "url", "title"}` |
| `scroll` | `to` (`up`, `down`, `top`, `bottom`, `=700` for that very place), `pages` | `{"y", "below", "was", "high", "moved", "sight"}`: `sight` is what can be read in view now (headings, else the first and last line) |
| `text` | `max` | `{"url", "title", "text"}`: what is readable on the page |
| `pdf` | | `{"url", "pdf"}`: the PDF in front as base64 (up to 11 MB; the browser's own viewer shows no text to anybody) |
| `place` | | where the person is: `{"front", "tab", "url", "title", "quote", "marked", "lines", "heading", "second", "pdfPage"}`; `{"closed": true, "front"}` on pages that are never read |
| `answer` | `ask`, … | the answer to a question of the extension (below) |
| `tree` | | `{"tree": "<JSON of page_tree.js>"}` |
| `click` | `number`, `name` (as the tree said: checked again before the click) | `{"how", "changed"}` |
| `type` | `number`, `name`, `text`, `submit`, `add` (append instead of replace) | `{"how", "holds"}`; never into password or card fields. Fields for a time or a date also take "9 Uhr", "14.30 Uhr", "24.12.2026" |
| `choose` | `number`, `option` | `{"how"}` |
| `mark` | `number`, `name`, `text` | `{"how"}`: marks these words in a field or in the text of the page, the next place when asked again |
| `marked` | | `{"look"}`: how the marked words look (`bold`, `italic`, `underlined`, `crossed out`, `plain`) |
| `change` | `number`, `name`, `old`, `new` | `{"how"}`: replaces one passage of a text and nothing else in it |
| `holds` | `number`, `name` | `{"text"}`: all that a field holds, never of password or card fields |
| `whom` | `number` | `{"to", "field", "head", "rows"}`: whom a message written there reaches: names in "To", the name in the field, the heading over it, the marked row |
| `drop` | `words`, `number` | `{"x", "y"}` or `{"there": true}`: where on the page something is let go so that it lands in the part with this heading |
| `rest` | `begin` (before keys that Brepper sends itself), `react`, `quiet`, `most`, `page` (ms) | `{"changed", "why", "ms"}`: the page has come to rest |
| `find`, `where`, `pointer`, `pointer_reset` | as in "Do it" | as in "Do it" |

`behind` (`open`, `activate`, for one with a `hold`): `"tab"` leaves the browser's window with the tab it shows; `"window"` does not bring the
window to the front, and the page shows in it only where the task's tab did; `false` brings both to the front. `activate` answers `was`, the tab shown before; with `quiet: true` that one is shown again and nothing else happens.

`show` answers when the page has come to rest, 2 to 4.5 s after opening it, though the mark is there earlier (`marked`, ms): notices
often come after the text, so it looks again before it says `exact`. `why`: `dialog`, `consent`, `check` (are you a robot), `sign-in`,
`hidden`, `blurred`, `error`, `newer`. The extension answers none of these; after `blocked` it waits up to 3 minutes and shows the place
once the person has closed the notice.

`tree`, `where`, `pointer` and `pointer_reset` answer as the extension "Brepper Do it" 0.1.0 does. `tree` has more fields: `real` (what a
control is by its tag, when its role says something else), `shows` (the visible text, when the name leaves words out), `form` (has it a
password field, which buttons send it), `search` (a field made for looking something up, whatever it is called), and of the page
`lang` and `type` (`application/pdf`). A control counts as visible when its middle or a part near its edge is; what a box around it cuts
off (the days of the month before) does not. A field built of boxes is as large as its box and holds what is shown in it. A line of a list that takes a click is named by its first cells (who, what). `find` goes to the next place when it is asked again and says which it is: `scrolled to "…"
(2 of 5)`; what stands in fields counts only when it is nowhere else. `choose` takes the exact entry, then the only one that fits, else it
answers with the near ones. The
extension also has that one's line (`ws://127.0.0.1:8767/brepper-do`), so it takes its place (off by default, see above).

`click`, `type`, `choose` and `scroll` take `rest` as well (`true` or the same numbers as the op): the answer comes when what the
step began is over, with `rest: {"changed", "why", "ms"}`. `tree` answers `rests: true` when the extension can do that; an older one is
waited for by the clock as before. How it knows (`page_rest.js`, in the page while its controls are known, a minute after the last use at
most): first something has to happen (`react`), then nothing more for a moment (`quiet`), `most` at the longest. What the page did by itself
before the step (a clock, a ticker) does not count, animations and wheels are waited for by their own end, a next page until it is there,
and requests that are open (`webRequest`, only that they are open, no addresses kept) hold it a little longer.

Not in the tree: a control that is transparent though no style of the page would ever show it (a trap, or something left behind). It is
not clicked either: "nobody can see that". What shows itself under the mouse stays in, with the state `hidden until the mouse is there`.

The extension asks Brepper over the same proven line, `{"want", "ask", …}`, and gets the op `answer` with that `ask`: `notes` (`url`) →
`{"notes": [{"id", "text", "when"}]}`, asked only when the person clicks the sign; `show` (`note`); `add` (`text`, `place`) → `{"ok"}` or
`{"error"}`; `pdf` (`url`, `sid`, `title`, `startedAt`): a PDF was in front for 12 s, Brepper fetches it with the op `pdf`, reads it
(`recall_pdf.py`: up to 11 MB and 1.2 million characters, one address `#page=N` per page) and keeps it → `{"ok"}`, or `{"again": true}`.
Which pages have notes the extension knows from the settings and keeps in the browser's memory; the sign is drawn in a closed shadow
tree, so the page's scripts see neither the notes nor their number.

Reading along: the same text twice on a page is one record. In a table every row keeps its own values (`cellSpot` in `mitlesen.js`: the row's
first cell and the column belong to the key).

Every change to the extension's files needs a higher `BUILD` in `background.js` and in `build.json`: from that Brepper knows that the
browser runs an older copy, and tells it to load itself again. That needs the browser's developer mode; without it the browser switches
the extension off. Tests: `node run.mjs` in `tests/extension` (needs Playwright). Copies for tests must not use the ports 28791 and 8767
of a Brepper in use (`copyExtension` in `lib.mjs`).

## recall_show.py

`show(hit, bridge) -> Shown(how, url, text)`; `how`: `"exact"`, `"close"` (the nearest passage), `"gone"` (page open, text no longer on
it), `"blocked"` (something lies over the page), `"opened"` (no extension connected: opened in the default browser with a text-fragment link; nobody can tell whether it found it),
`"failed"`. YouTube transcripts open at the time, PDFs at the page. `text` is the finished sentence for the person. It can take up to 37 s: never on
the thread of the window.

## The clients the answer window streams

`recall_agent.RecallClient(cfg, service, model=None, front=None)` and `pc_agent.PcClient(cfg, service, front=None, model=None)` have the shape of
`bot.BotClient`: `stream(messages, timeout=…, previous="")` yields `str` (Markdown), `bot.Progress`, `bot.Cards`, `bot.Approval`;
`cancel()`; `answer_approval(fields, choice)`; attributes `response_id`, `session_id`, `session_profile`, `model`. Errors are raised as
`RuntimeError` with a sentence for the person.

`bot.Approval.title` holds the question in plain words ("Send the message?"); the window then shows no command line. `PcClient` calls
`on_cover(rect)` with the rectangle it is about to work in, so the answer window moves out of the way.
`pc_agent.instant(cfg, service, text, front) -> Result(ok, text) | None`: what runs at once, without a window; `None` = a task for the model.

Card of Recall: `{"type": "recall_found", "uid", "hits": [{"title", "host", "time" (ms), "quote", "url", "link", "lines", "block", "page",
"typed", "category", "visits"}]}`, with `spent` (ms) when the question was about time. A note of the person's own is a row with `note`
(its id), `text`, and the page it belongs to; its `quote` is only what they had marked. The window puts "Show the place" and "Read here" under each.

What can be said to Recall besides "Where did I read …?" (`recall_talk.py`; what is a command is decided by rules, never by the model):

- "Notiz: …", "Merk dir: …", "Notier dir zu dieser Seite …", "Note to self: …"; "Was hab ich mir zu der Wärmepumpe notiert?", "Welche
  Ideen hatte ich gestern?", "Zeig mir meine Notizen", "Lösch die Notiz". An answer about pages also names a note that belongs to it.
- "Was hab ich heute Vormittag gelesen?", "Auf welchen Seiten war ich wegen dem Drucker?", "Wie lange war ich gestern auf …?", "Wann war
  das?": from the visits, with how long; the model only names the topics, and one it cannot back with pages is left out.
- "Worum ging es in dem langen Artikel gestern Abend?", "Fass mir zusammen, was ich diese Woche über Dämmung gelesen habe": every
  sentence of a summary is checked against the pages; without that check nothing is said but where it stands.
- "Mach eine Stunde Pause", "Lies wieder mit", "Vergiss die letzte Stunde", "Vergiss alles von heute auf …": forgetting always asks first
  (`ForgetApproval`) and says what it would be. "Vergiss alles" is left to the settings page.

## Do it

"PC control" and "Do it" were two features once; `core.take_over_do_it` makes one of a saved config of either, once
(marker `do_merged`). `builtin:do` on the circle became `builtin:pc` at the same place.

**The picture hand** (`pc_picture.py`): `work(client, what, view, goal, history)` runs `doer.run` for one window inside a turn of
`PcClient`. `takes()` says when a step goes there though the agent did not ask for it (a window that names no control), the
action `hand` is the agent's own way to ask. `_Judged` is the door every call passes: a step that `pc_guard.judge` has not let
through is not done, and `point` (Dexter pressing by itself) never. `still_open()` looks before every picture whether the window
has become one to keep out of. The person's mouse or key ends it through `desk.watch`; another window in front gives the task
back to the agent. `doer.py` also runs alone, without a guard, for its tests and benches only.

**Its own place** (`pc_place.py`, Windows): `Place` lies around the `Desk` for one turn of `PcClient` when `pc_on_touch` is `"go_on"`.

- *Whose window?* What comes to the front after a step of ours, with no click or key of the person since, is the task's; what comes after one is
  theirs. `front()` is the task's window, whatever lies over it.
- *A turn* (`Place.turn()`): `Watch.idle()` for `IDLE_S` or `ELSEWHERE_S`, then the window and the tab to the front, the step, and back what the
  person had. Before each key and click `_in_place()` asks which window and which tab are in front, and `_undisturbed()` whether the person did
  anything since; else the step is broken off and the model looks again. `Desk.sure` carries the same question between two letters.
- *Without a turn*: ops of the extension in the held tab, and `win_controls.act(..., mouse=False)`, which raises `NeedsMouse` instead of
  reaching for the mouse.
- `Watch.note()` hears what the person does while `stops` is off: Esc alone ends the task, writing in the task's window makes it look again.
- *Never while somebody dictates* (`pc_place.speaking`): the words would go to the wrong window.

**Fast, and still careful** (`pc_agent.py`):

- *A head start.* "Open X and do Y": when the first half (split at `pc_open.NEXT_TASK`) is a clear command that only opens or brings
  something forward (`HEAD_START`: program, settings page, folder, site, search, window; not a file), it is the first step before the model
  is asked, through the same guard. Not when the window in front has something of that name itself. If it fails, all goes on as without it.
- *Several steps in one answer.* The model may add `then`, up to five more steps for the same screen (the other fields of a form, its
  button). Each is found again by role, name and place, judged by the guard and done like any other; as soon as something opened, went
  away, says something new or a control is not the same, the rest is dropped and the model looks again. The button of a form is only
  clicked this way when the task calls for it.
- *Waiting.* Pages: `rest`. Windows: `win_controls.Stir` hears the events of the front window's process and waits for reaction, then quiet.
  After opening, searching and going back the longer wait stays. The action `wait` takes a word that is waited for in code (8 s at most).
- *Ready beforehand.* `pc_agent.warm(cfg, service=None, front=0)` comes back at once; its thread wakes the window in front, learns the
  names of the programs and finds the model (never a cloud provider). For the moment the key goes down. It does nothing one could see,
  keeps nothing of what it read and stays out of what Brepper keeps out of.
- *Ways that worked* (`pc_ways.py`, `pc_ways.db` in the data folder): after a task that was proved done, the steps as roles and names,
  per program or site and shape of the task; words of the task that are not in the interface only as salted fingerprints, never typed
  text, numbers or places on the screen; nothing of a window that is kept out. Next time the model gets them as a hint, no step is taken
  from them. `listed()`, `clear(id_, place)`; two failures and a way is forgotten; 180 days, 400 ways. Off with `pc_learn: False`.
- An address or a site's name never goes into the address bar of a window that is no browser.

**Right before fast** (`pc_agent.py`, all of it in code, none of it asks the person):

- *What a page said is still known on the next one.* When another page or window comes to the front, up to four lines of the one before that
  have to do with the task stay in the prompt (`_leaves`, "Seen before"), of the last five places, for this task only. Of what is kept out
  nothing. A row of a table is one line in the page's text.
- *Before it is typed:* a figure or name that is almost the one of the task (`slip`), a figure that stands neither in the task nor on
  anything seen (`from_nowhere`), the same button in another row than the task names, an entry when there is one of just the name that was
  said (`_other_meant`). Each is told the model once; when it takes the same step again it is done. The figures of a keypad go as the task has them.
- *Before it is called done:* a field that holds something else than was typed, a keypad that got other figures (`_differs`). If it stays so,
  the person is told what it says there. A drawing, a colour, a place is judged by the picture of the window, beside the one from before the
  mouse was used (`_looks_done`); without a model that sees, the person is asked to have a look.
- *Again and again:* only steps that changed nothing are counted against a limit. A counter is clicked as often as the answer says
  (`text: "x5"`, or the same click several times in `then`), each click judged. The limit of 25 is for answers of the model, not for steps.
- *A "no"* ends the task when it was for what the person ordered (`ORDERS`), with what is still there. If it was for a detour of the model,
  the task goes on without it; the same step is not asked twice, and the second "no" ends it. A page that talks to assistants ends it at once.
  An entry the model made wrong itself is corrected, not deleted.
- *A long list that draws only what is in view* is gone through for words that are looked for (`_unroll`, 12 s at most).

**The promise** (asks before sending and deleting, never buys, keeps out) is tested for every way in
`tests/test_do_it_promise.py`: short commands, controls, pages, picture, Dexter. A new way of acting gets its line there.


- `pc_windows.py`: windows of this desktop: `windows()`, `front()`, `activate(w)`, `close(w)`, `minimize(w)`, `maximize(w)`,
  `restore(w)`, `snap(w, side)`, `press(keys)`, `type_text(text)`, `volume(step | "mute")`, `media(key)`, `idle_seconds()`.
- `pc_open.py`: `find(words, kinds=None) -> [Match(score, target)]`, `open_target(target) -> str`; targets: programs, web addresses and
  well-known sites, folders, files, pages of the system settings, open windows.
- `pc_commands.py`: `match(text) -> Command | None` (only when the whole utterance is a command), `run(command, ctx) -> Result(ok, text)`;
  German and English. Keys and text for a window go past `ctx.check` first, the guard with the same look at the window as any other step.
- A `Result` can ask back: `ask` with `go()` (a question, done after yes) or `choices` (several fit); `undo()` takes it back.
- `pc_agent.PcClient.outcome`: `done`, `unsure`, `gave up`, `refused`, `asked`, `stopped`, `answered`. Its approvals are `PcApproval`
  (`title`, `reason`, and `command` as the plain description).
- `type_text` pastes text of 25 letters and more (the clipboard is put back) and types shorter text key by key; into terminals it always
  types, and never presses Enter there.
- A task that ends in "… and tell me", "… and sum it up" is told from the whole text of the page or document in front, not from what the
  steps happened to show. The answer is checked in code: figures and scripts that are not in the text and a wrong language are said again.
- The model gets today's date and the days after it when the task has to do with days. Google is the second choice: standing on a site
  the agent uses its links, menu or search first. An answer from another site than the one that was named says so.
- A page that only asks whether a person is there (Cloudflare, "unusual traffic") is waited for a moment and then left to the person;
  the box "I am not a robot" is never clicked.
- PDFs in the browser are read by Brepper itself (`viewer.pdf_text`), pages numbered; PDFs made of pictures stay without words.
- A search with a second task behind it ("Such hier nach X und sag mir …") is no instant command; it goes to the model.
- `win_controls.py`: the controls of a window through UI Automation, numbered; `controls(hwnd)`, `act(control, action, text="")`
  with a check right before acting that it is still the same control.
- `pc_guard.py`: `judge(step, context=None) -> Verdict(level, why, kind, title)`; levels `ok`, `ask`, `never`.
- Never, whatever is said: buying, paying, ordering, typing passwords, card numbers or PINs, turning off protection. Ask first: sending,
  posting, deleting, uninstalling, signing in and out, closing with unsaved work, running a command line or a file, passing on words
  that come from another window or page, buttons without a readable name. The step is judged again on a fresh look right before it is
  done. The judge is word lists and rules, not a model: a page can hide any action of its own site behind a harmless label, and
  buttons in languages outside the lists count as harmless.

## Words heard wrong (misheard.py, words/)

"Zeig mir die Grafen" in front of a page with "Graphen": what was said to "Do it" or Recall is compared with the names that are really there before
anything else sees it (`gui._assist_words` calls `misheard.put_right`), so commands, model and answer window have the same words.

- What is compared: the controls, headings and title of the window in front (`pc_agent._wake_window` reads them while the person speaks and hands them to
  `misheard.saw`; memory only, two minutes at most, nothing of a window that is kept out), Names and terms, names in `pc_wishes`, names that came again
  and again in the history, and names of programs and files when something is to be opened.
- A word is changed only when it is no word or a rare one there (`words/de.txt`, `words/en.txt`, Windows' own spell checker) and exactly one name sounds
  like it. Where something goes to a person, the name has to be nearer still.
- What is near but not sure stays, and the model gets one line about it (`misheard.doubts_of`, in `_next_step` and `_look`).
- The speech recognition gets the names it would not know beforehand (`misheard.hints`, `core.transcribe(hints=...)`): Parakeet as hotwords
  (`local_stt.take_hints`), a server in the own network as Whisper's prompt. One elsewhere hears nothing of the screen unless `stt_screen_names` is on,
  and never of a private window (`cloud_guard.cloud_kind`).
- `do_put_right: false` switches all of it off.

## Showing instead of doing (pc_show.py, lesson.py, screen_marks.py, pointer.py, win_ocr.py)

"Zeig mir, wo …", "Wo ist …?", "Wie mache ich …?", "Was bedeuten diese Knöpfe?", "Kreis den Preis ein": said to the PC place, answered with
rings on the screen. Nothing is clicked.

- `pc_show.match(said) -> Ask | None` at once, by the words. `Ask.sure` False: it can also be about something else ("Wo ist mein Handy?"); then the
  model decides, and the turn goes on as usual when it is nothing on a screen. `pc_agent.instant` leaves alone what `pc_show.takes`.
- `PcClient._turn` asks `pc_show.turn` first. "Where": one mark. "How": one mark per step; the click or the choice of the person is seen, the next step
  follows, until the screen shows that it is done. Esc ends it, "weiter" goes on.
- While a lesson runs, `lesson.heard(said)` sorts what is said, by its words: "ich finde es nicht" shows the place again, larger, and says where on the
  screen it is; "mach du das" does this one step (`_Shows.do_step`, with `pc_guard`), "mach du den Rest" hands over the whole task; "hab ich" looks at once;
  "stopp" ends it. `pc_agent.instant` and the answer window (`AnswerWindow.queue`) ask it first; any other words are a task or question of their own.
  Holding the key to speak does not stop a lesson (`gui._goes_on`). After `REMIND_S` with nothing done the place is shown once more.
- When the person clicks something else and the screen changes (`Showing.missed`), the model is told what they clicked and goes on from there. "Done" right
  after such a click is asked twice. Back on a screen of the way, the same step as before comes up without the model. Of a step that is keys ("Ctrl+P")
  only these very keys are looked at (`_holds`), for what they do does not always show. What was clicked without any effect is not named again at once, and a "Save" button that came up on the way is
  part of the way: a small model takes the tick for the end.
- A step is spoken where answers are read aloud (`PcClient.on_say`).
- The pointer (`pointer.py`) is drawn by Brepper; the real mouse is never moved. `Mark.pointer` brings it along: `seat` finds the side where it covers
  nothing that is read, it glides there in half a second to a second and taps gently. `Board.point(rect, hwnd)` shows it alone and quickly: with
  `do_pointer` before each press of an ordinary task, only in the window in front, and the step waits for it at most `POINT_S`.
- Where a thing is: `win_controls` (a control's own rectangle), the extension's `tree` and `where` for a page (`page_area`: the browser's own window
  for the page, so toolbars and scaling do not matter), words read off the picture, then the model's eye, which has to find it twice.
- `screen_marks.board().show(marks, seconds, legend) -> Showing` from any thread; `Showing.why`: "click", "esc", "time", "gone", "cleared". The marks take
  no clicks and no focus, follow their window and what scrolls, hide while something lies over the place, and stand still where Windows shows no animations.
- `win_ocr`: Windows' own text recognition (no download, nothing leaves the computer). `win_controls.controls` adds the words painted in windows that name
  no controls, with the role `text on the picture`; a click reads the place again first, and words that may be misread are asked about. `locate(picture, words, model)`
  finds a described thing on a picture.
- Moving and changing (`pc_moves.py`, `pc_text.py`): the actions `drag` (one thing onto another, with the real mouse), `mark` (words in a text, to make them
  bold for example) and `change` (`old => new`, one passage; the text is read before and after and put back when it became something else). After a slider,
  a drag or a bold the step says how it is now.
- How the words of an editor on a page look is told with the field (`page_tree.js`, `dressed`): bold, larger, red, a bullet list, and which words. No word of the
  text changes with it, so neither the model nor the check at the end could know that it had worked.
- Going round in circles (`pc_rounds.py`): a step gets on when something is on the screen that never was there in this task, or something goes that never
  went before. After three steps for nothing the model is told so, after five the program looks whether the task is done, after eight it stops and says
  what is in the way. The same words are not made bold twice, and a mouse that was stuck three times in a row in a window is not sent there again.
  When the task asks for bold, a colour or a list and no word in the text on the page looks like that, "done" is refused once: the program looks, not the model.
- Who gets a message (`pc_receiver.py`): before something is sent, or written into a chat, the window is asked who gets it. The question names that one. When it is
  another one than the person named, nothing is sent, whatever the model says, and the same message is not sent twice.
- A picture of a named part (`pc_shot.py`): `wanted(said)` finds the wish, the model gives the place on the window's picture (one call, a second one for a misheard
  word), `edges` moves the sides to the frame or the quiet lines around it, pixel by pixel. No mouse, no keys, also behind other windows. `pc_commands.Result.picture`
  carries it to the window and the preview; a card of the kind `screenshot` only takes bytes, so no answer of a bot can make a file be opened.
- Offers (`pc_offers.py`): `listing(text)` makes one line of each offer on a page and works out the price for a TB, kg, l or piece; what is over stands apart, as small
  models recommend it otherwise. `compares(said)` answers without a step, `judges(said)` lets a task begin with knowing which one is meant.
- What is heard (`PcClient.worth_hearing`, setting `assist_say`): answers, questions back and failures; "all" also says what was done.
- The same thing is opened once in a task (`_not_that_open`); with a page in front "search for X" never opens a program called X.
- Painted words come before the picture hand (`pc_picture.takes` waits for a window that names nothing at all, and with its words read it does name
  something). The hand stays for what words cannot do: dragging, drawing, signs without words.
- What may be looked at: of a program to keep out of nothing is read, of a bank and an administrator's window no picture is taken, not even for the words
  (`Desk.controls`). A cloud model gets neither a word nor a picture of a private window (`cloud_guard.py`): `pc_show` filters the first look again once the
  model is known, and `may_picture` asks before each picture. A button that is called by its name is shown there all the same, without a model.
