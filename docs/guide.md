# Brepper Dictate: the full guide

Everything about installing, setting up and troubleshooting Brepper Dictate.
For the short version, see the [README](../README.md).

## Features

- Push-to-talk or tap-to-toggle modes
- System tray icon with status (ready / recording / transcribing). Closing the window hides it into the tray (a notice says so the first time); Quit is in the tray menu. Without a tray icon closing quits. Starting it again while it runs brings the window back.
- Hotkey bound to any function key, modifier (Ctrl / Alt / Shift), Caps Lock (its own function switched off while Dictate runs), the Copilot key, or a Logitech-style mouse side button
- Text arrives as a **paste** (one key press, the clipboard is restored afterwards) or as **typed keys**, switchable in the main window
- **Vocabulary**: names and terms the recognizer spells by sound, sent to the cloud models as a prompt; `Wrong -> Right` lines are replaced in every transcript, also offline
- Four transcription backends:
  - **Dictate server** (own PC or VPS) — sends the clip to a [Dictate server](../server/README.md) over the LAN or a Tailscale/Headscale network (`/v1/audio/transcriptions`, token from `dictate-server add`). One Parakeet for every device, and the phone app dictates through the same server; this machine carries no model. A Yorik install speaks the same API and works here too.
  - **Groq** cloud — `whisper-large-v3-turbo`, `whisper-large-v3`
  - **OpenAI** cloud — `gpt-4o-mini-transcribe`, `gpt-4o-transcribe`, `whisper-1`
  - **Local** offline — `parakeet-primeline` (German fine-tune of `nvidia/parakeet-tdt-0.6b-v3`, int8 ONNX via [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)). CPU-only, ~50 ms decode for 2 s audio at 4 threads. No network, no API key.
- Optional minimum-hold threshold to ignore accidental modifier presses
- **Optional "written text" pass** — a local Gemma 4 model (via llama.cpp) turns the spoken transcript into written text: filler words and false starts go, punctuation and spelling get fixed, your wording and tone stay. It can match your own writing style and adapt to the window the text goes into. Off by default, runtime and model are downloaded on demand, nothing leaves the machine
- API keys stored locally in `~/.config/dictate/config.json` (mode 600) — `%APPDATA%\Dictate\config.json` on Windows
- **Wayland-compatible**: uses `evdev` for key capture and `wtype` (wlroots), `dotool` (GNOME, KDE; follows the keyboard layout) or `ydotool` (US keys only) for typing, falls back to `pynput`/`xdotool` on X11
- **Windows**: same features, same four backends. Hotkeys come from a low-level keyboard hook plus a mouse hook (`pynput`), text arrives as a paste (the clipboard is restored afterwards and the dictation stays out of the clipboard history), in terminals as `SendInput` Unicode keystrokes, so umlauts and ß arrive intact on any layout. Notifications come from the tray icon, `install.ps1` puts Dictate in the Start Menu. macOS runs on the same code path but is untested.

## Requirements

- Linux (X11 or Wayland — see the Wayland section below; Debian/Ubuntu or Arch family) or Windows 10/11. macOS runs the same code path but is untested. WSL is not supported: it has no microphone and no desktop to type into
- Python 3.10+ only for the script install (the installers below bring everything; on Windows the setup kit in `windows-setup/` brings its own copy too)
- A microphone that PipeWire/PulseAudio (Linux) or Windows can see
- Either a Groq API key (free tier at [console.groq.com](https://console.groq.com)), an OpenAI API key — or nothing at all: the Local provider needs no key and no network

## Install

### Download and double-click (recommended)

Take the file for your system from the [Releases](https://github.com/winidi/brepper-dictate/releases) page. Python is not needed, nothing else has to be installed first:

- **Windows 10/11:** `Dictate-Setup-<version>.exe`. Double-click, choose autostart and a desktop icon if you like, done. No admin rights: Dictate goes to `%LOCALAPPDATA%\Programs\Dictate` for your user only, with a Start Menu entry and an uninstaller (*Settings → Apps*). The installer is not signed yet, so Windows may say *"Windows protected your PC"*: click *More info → Run anyway*. Settings and models stay in the same folders as with `install.ps1`, so a script install keeps everything; the installer replaces its Start Menu (and Startup) shortcut, and the old folder can be deleted afterwards.
- **Ubuntu, Debian, Linux Mint (22.04 / 12 / 21 or newer):** `dictate_<version>_amd64.deb`. Double-click to open it in the software installer, or `sudo apt install ./dictate_<version>_amd64.deb`. It pulls in PortAudio and the typing tools (`xdotool`, `xclip`, `wtype`, `ydotool`). On Wayland the first start asks once for permission to read the hotkey (group `input`, your password); log out and back in afterwards.
- **Other Linux distributions:** `Dictate-<version>-x86_64.AppImage`. Make it executable (`chmod +x`) and start it. Install `xdotool`/`xclip` (X11) or `wtype`/`dotool`/`ydotool` (Wayland) from your distribution for typing; on a keyboard other than US, `dotool` is the one that types the right letters.
- **macOS:** `Dictate-<version>.dmg` (Apple Silicon). Untested so far.

The speech model (about 640 MB) is downloaded on first use, as described under *First run*. `Dictate --selftest` (Windows: `"%LOCALAPPDATA%\Programs\Dictate\Dictate.exe" --selftest`, Linux: `dictate --selftest`) checks an install without a microphone: it reads a bundled test sentence and prints what it understood.

To build the installers yourself: `packaging/windows/build.ps1` (PyInstaller + Inno Setup), `packaging/linux/build-deb.sh` (in an `ubuntu:22.04` container, also builds the AppImage), `packaging/macos/build-macos.sh`; the workflow in `.github/workflows/release.yml` does all three for a `v*` tag and attaches them to the release.

### From source: Linux

```bash
git clone https://github.com/winidi/brepper-dictate.git
cd brepper-dictate
./install.sh
```

The installer detects apt or pacman (`--distro=debian|arch` overrides) and adds:

- system packages: `xdotool`, `wtype`, `ydotool`, `xclip`, `libnotify-bin`, `libxcb-cursor0`, `libportaudio2`, `build-essential`, `curl` (the pacman names on Arch); `ydotool.service` is enabled where the unit exists (ydotool 1.x needs its daemon)
- [uv](https://docs.astral.sh/uv/), fetched into `~/.local/bin` if it is not there yet (no shell profile is touched), and with it a self-contained **Python 3.12** plus the packages from `requirements.txt` (`PyQt6`, `sounddevice`, `pynput`, `requests`, `numpy`, `sherpa-onnx`, `soundfile`, `evdev`) in `.venv` next to the scripts. Dictate therefore runs the same interpreter on every machine, whatever Python the distro ships, and nothing is installed into the system Python. `evdev` has no wheel and is compiled on the spot, hence the compiler. A `.venv` from an older `install.sh` is rebuilt
- membership in group `input` (needed for evdev on Wayland)
- a desktop entry so **Dictate** shows up in your app menu; it starts `.venv/bin/python gui.py`

The Parakeet ONNX model itself (~640 MB) is *not* downloaded by `install.sh` — the download is triggered on demand from Settings when you first pick the local backend, so users who only want cloud transcription don't pay the disk cost.

If the installer added you to the `input` group you must log out and back in for it to take effect (or reboot — see WAYLAND_NOTES.md for the `systemd-linger` gotcha that can defeat a plain logout).

### From source: Windows

Install Python 3.10+ from [python.org](https://www.python.org/downloads/windows/) (tick *Add python.exe to PATH*), then in PowerShell:

```powershell
git clone https://github.com/winidi/brepper-dictate.git
cd brepper-dictate
powershell -ExecutionPolicy Bypass -File install.ps1
```

The installer creates a virtual environment in `.venv` next to the scripts, installs the same Python packages as on Linux (`PyQt6`, `sounddevice`, `pynput`, `requests`, `numpy`, `sherpa-onnx`), and puts a **Dictate** shortcut in the Start Menu that runs `gui.py` through `pythonw.exe`, so there is no console window. Add `-Autostart` to also start Dictate with Windows. No system packages, no admin rights.

Windows must allow desktop apps to use the microphone: *Settings → Privacy & security → Microphone*.

## First run

Launch **Dictate** from the app menu (or `.venv/bin/python gui.py`). On first launch the set-up opens, one page at a time:

1. **Let's go** picks the speech model (German, English on a slow computer, or 25 languages) and downloads it, once, about 670 MB. It goes on where it stopped when the line breaks off, also after a restart, and says what is wrong when it cannot: no internet, no room on the disk, a network that wants a sign-in first.
2. **Try it out**: hold the key, say the sentence, and your words stand in the window. A microphone that is missing, muted or blocked by Windows is named there, with a button to the right page of the Windows settings.
3. **Do it**, if you want it: *Turn on* gives it a key of its own (the right `Ctrl`; the left one dictates) and a place on the circle.
4. **A language model** for what you say in your own words. With a graphics card of 8 GB or more Brepper offers one that runs on this computer (5 to 7 GB to download, tried out before it counts); otherwise a service on the internet of your choice, with a key. Nothing goes to a service before you tick *Yes* and the test has worked. See [cloud.md](cloud.md).
5. **The overview**: dictation, *Do it*, language model and browser, each with what it is at and a button. This is what **Setup…** in the tray menu and in the settings opens from then on.

Every step can be skipped. *I'd rather set everything up myself* on the first page opens the settings instead, where Groq, OpenAI and the Dictate server take an API key or token. An existing configuration keeps its provider and sees none of this.

**Set up agent and circle…** in the tray menu goes further: your agent (Brepper lists Claude Code, Pi and the chat servers it finds running on this computer, such as Hermes, Ollama or LM Studio; one click on *Use it* fills the connection, and a missing Claude Code comes with its install command), written text, and your circle. You can run these steps again any time.

**The circle** has 4, 6 or 8 places (Settings → Circle → *Places*). Drag entries onto them. The centre is *Verbatim* unless you set *Centre* to *Written text* (Settings → Circle, next to *Places*; with written text on): then letting go without a move gives written text, and *Verbatim* becomes an entry of its own, which takes the place *Written text* had on the circle. **Marked text without a word:** mark text in a program, hold the hotkey, let go on *Written text*, a translation or an own entry for the written-text model without saying anything, and that entry works on the marked text (translate a paragraph, tidy it). Where the text can be changed, in a field or a writing program, the result goes over it; on a web page, in a PDF, in a terminal, or wherever Brepper cannot tell, it shows in a small window instead, with *Copy* and *Insert*. On X11 Brepper cannot tell for a browser, so there it is the window, also over a field on a page. *Insert* puts the text where your text cursor was last: click into the field or document it should go to first. It stays on the clipboard too, so it is not lost where there was no text cursor. The centre never does that, so a tap of the hotkey changes nothing. Windows and X11; Wayland and the Mac do not tell Brepper what is marked. Next to the circle the entries stand in groups, each under the square button that adds to it (*Own entry*, *Tile*, *Skills*, *Webhooks*), the built-in ones last; the search field above them finds an entry by its name. Click an entry to see what it does and to change its instructions; that goes for the built-in ones too (*Written text*: e.g. "Always use the informal du"; the translations; *Ask your bot*: words sent to the agent before your question). **+ Own entry** makes one of your own: a name, instructions ("Rewrite this as a formal letter", "Put this on my to-do list") and where the words go: the written-text model, one of your agents (your bot, Claude Code, Pi), *Choose on the circle*, which opens the same arcs as "Ask your bot", or a *Webhook* of your own (Home Assistant, n8n, Node-RED; see [Webhooks](#webhooks-home-assistant-n8n-node-red-optional)). An entry for an agent shows its answer in the answer window (Insert, follow-ups) unless you set *Typed straight in where the cursor is*, or *No answer*: then the agent does it in the background (a note, a light at home) and a short message says it is done, with the first line of what it answered; if it fails, the message says so and your words are in the history. Both send what the answer window would: the picture of the window you dictated in (with pictures on in Settings), or instead the windows and areas you double-clicked while speaking, so "write the opening line for this LinkedIn profile" can see the profile. The circle shows on every dictation, also with nothing set up besides speech recognition (then its centre, with a red dot while it records, and on a new installation *Spot*, which needs no model). If you sometimes slip onto a neighbouring place just as you let go, tick *A place counts only after a short rest on it* (Settings → Circle, off by default): a place then fills from the centre out while the pointer is on it and counts after a quarter second; let go before, and the place before counts (at first the centre). An arrow key counts at once.

**Tiles** hold more than the circle has room for. **+ Tile** makes one and shows its own circle in the editor ("Circle › Tile"), with 4, 6 or 8 places of its own: drag entries onto them, rename the tile, then **Back to the circle**. On the circle a tile shows its name, how many entries it opens ("4 ›") and a band right on the rim. While dictating, rest on it for a moment (the band fills, 0.7 s) or click it: its circle opens around the pointer with the tile's entries. Let go on one to use it, in the centre for the text as spoken. Move out of the tile's circle (past the dashed line) and the circle is back where it was. A tile holds entries, never another tile. Tiles open where the circle is drawn (Windows, X11); without it (Wayland) letting go on a tile types the text as spoken.

**Skills of your agents** become entries with **+ Skills …**: pick the agent (Claude Code from `~/.claude/skills`, Hermes from its API server when it is your bot (an older Hermes, 2026-09-11 to 0.23.5, cannot list them there: on this computer Brepper asks the `hermes` program instead, elsewhere it says to update), Pi from `~/.pi/agent/skills`), search, tick, and choose under *Answer* how their answers come back (answer window, typed in, or no answer). They go onto the empty places of the tile shown, or into a new tile named after the agent. Each is an own entry for that agent whose instructions ask it to use the skill; you can change them like any other. Claude Code runs such an entry with your own setup (your skills, connectors and settings) even when "use my own Claude setup" is off. Its tools stay web search, fetch and Skill, so a skill that has to write files or run commands can read its instructions but not do those steps.

**Spot** (Brepper Trail, optional) posts the page in front into a Trail on brepper.com, with what you say about it. A new installation has it on the circle, on the right (bottom right with 6 or 8 places); on one from before, put it there under Settings → Circle. Let go on it while a browser is in front, and the Spot window opens with the page and your words (click it while speaking and they show as you say them); change the text, pick the Trail (and a topic, where it has them), and press *Post* (Ctrl+Enter). With more than one Trail, Spot opens an arc on the circle with a piece for each, *My Spots* straight out from Spot and the others beside it: let go on a piece and the window opens on that Trail (let go on Spot itself for the one used last). When the Trail has a Spot on that page already, your words go under it as a reply. *Schrifttext* smooths the text, with your own written-text model when one is set up (Settings → Written text), else on the server; a second click brings the text before back. With *Only my own models* (Settings → General → Trail) nothing goes to the server's models: *Schrifttext* uses only your own model, and no topic is suggested. Posting needs a Trail account: *Sign in* in the Spot window, or Settings → General → Trail → *Sign in*, opens a page in the browser where you sign in with your email address and confirm this computer. Signed out, the window keeps your text and *Post* waits for the sign-in. Where Spot has no place on the circle yet, Brepper asks right after signing in, once, where it should go; while it has none, the Trail section offers it again.

## Usage

Default hotkey is **Ctrl** (either one). Hold it, speak, release; pressing another key with it (a shortcut like Ctrl+C) cancels. The transcription is typed at the cursor.

**Pause:** tap the hotkey twice quickly (two short presses, within 0.4 s) and Brepper pauses: the hotkey does nothing, the tray icon carries a red disc with two bars, and a short sign beside the pointer says *Paused*. Tap twice again and it goes on (*On again*). The tray menu has **Pause** to switch it too. Handy while working with a lot of shortcuts in another program, or in a game.

**Last dictation:** the bottom-right corner of the square around the circle, with ◀, just apart from the circle. Rest on it for a second (it fills) and the circle opens again as the circle of the last dictation, ◀ in its centre; let go of the hotkey on a place and your last dictation goes again through it (in the centre: as spoken). Tiles open there as well (Smart Home, the skills of your agent), and the arcs of "Ask your bot" work as ever. Nothing said meanwhile counts. Say you let go on *English* by mistake: rest on the corner, let go on *Written text*, and press Ctrl+Z in the program to take the wrong text away. Passing over the corner changes nothing: let go there before it fills and the place chosen before counts. While "Ask your bot" shows its arcs towards the bottom right, they have the room and the corner steps back.

In **Settings** you can change:

- **Language** — the interface in English or German (*Deutsch*); the default follows the system language. Switching applies at once
- **Provider** — Local (Parakeet DE, the default), or optionally Groq, OpenAI, a Dictate server
- **Mode** — push-to-talk (hold) or toggle (tap to start / tap to stop)
- **Hotkey** — F1–F12, modifier keys (Ctrl / Alt / Shift / Super), Caps Lock, the Microsoft **Copilot** key, or one of the Logitech-style mouse side buttons (`MOUSE BACK`, `MOUSE FORWARD`, `MOUSE SIDE`, `MOUSE EXTRA`, `MOUSE TASK`). On Linux the Copilot key and the mouse buttons need the evdev backend (i.e. `input`-group setup complete). On Windows the two thumb buttons arrive as `MOUSE BACK` / `MOUSE FORWARD` (`MOUSE SIDE` / `MOUSE EXTRA` are the same two buttons under their Linux names); `MOUSE TASK` and `COPILOT` are Linux-only. Avoid the Super / Windows key on Windows: releasing it opens the Start menu.
  - **Caps Lock**: Dictate only listens to the key, so the desktop would still toggle Caps Lock on every press and the text would come out in capitals. With *Disable the Caps Lock function* (shown below the hotkey, ticked by default) Dictate adds the GNOME keyboard option `caps:none` while it runs and removes it again on quit; other keyboard options are untouched, and a `caps:none` you set yourself stays. Needs GNOME (`gsettings`) and the evdev backend; under the pynput fallback Caps Lock keeps working and Dictate says so. Other desktops: `setxkbmap -option caps:none` by hand
  - **Copilot**: two firmware flavours are handled. Standards-compliant keyboards send `KEY_ASSISTANT` (kernel 6.6 or newer); HP laptops send the shortcut Super+Shift+F23, which Dictate folds into a single Copilot press, and the Super and Shift presses do not cancel the recording. `sudo evtest` shows which one your keyboard sends
- **Insert text by** (main window) — **Paste** puts the text on the clipboard, presses the paste shortcut of the focused window (Ctrl+Shift+V in terminals, Shift+Insert in xterm, Ctrl+V elsewhere; on Windows terminals get keystrokes instead) and restores the previous clipboard text half a second later. One key press instead of one per character, so a long dictation arrives at once, also in a slow terminal. **Type keys** sends one key press per character and leaves the clipboard alone. Pasting works on Windows and X11 (needs `xdotool`, `xprop` and `xclip` or `xsel`); on Wayland and macOS the text is typed and a notification says so once. The log notes the method and how long it took (`output via paste: 369 chars in 0.61s, ok`). A clipboard manager may keep a copy of the dictated text
- **Model** — provider-specific list (cloud only)
- **CPU threads** (Local only) — sherpa-onnx worker threads. 4 is the sweet spot on typical CPUs; more brings little benefit and starves the rest of the system.
- **Min hold to send** — recordings shorter than this duration are discarded. The default is 1.0 s on a new installation (2.0 s on an older one), so a short press of Ctrl / Alt / Shift does not produce text. Set it to 0 to keep every recording.
- **Names and terms** — one per line. A term goes to Groq and OpenAI as the Whisper prompt (the local Parakeet has none) and to the written-text model as its word list. `Post Gres -> PostgreSQL` replaces the left side with the right one in every transcript, whole words, any case, with every provider. `#` starts a comment.

## Local (offline) transcription

Selecting the **Local (Parakeet DE, CPU offline)** provider gives you German dictation with no network at all. For English alone there are two more: **Parakeet v2** (NVIDIA's English model, fewer wrong words than v3) and **Parakeet 110M** (small, about three times as fast as the others). Measured on 73 LibriSpeech clips (8 min of English, Ryzen 9950X, 4 threads): v3 3.9 % wrong words and 30 s of speech in 1.9 s, v2 3.1 % and just as fast, 110M 4.1 % and 0.8 s. On first selection Settings shows a "Download model (~640 MB)" button — the ONNX weights come from the pinned HuggingFace revision of [`flozen1981/parakeet-primeline-onnx`](https://huggingface.co/flozen1981/parakeet-primeline-onnx) and land in `~/.local/share/dictate/models/parakeet-primeline-onnx/` (Windows: `%LOCALAPPDATA%\Dictate\models\parakeet-primeline-onnx\`). While it runs, a progress bar shows the bytes so far, the speed and the time left (`212 / 640 MB · 14.2 MB/s · about 30 s left`); the Gemma download for written text shows the same.

Latency on a modest desktop CPU (measured on a Ryzen 9 workstation, 4 sherpa-onnx threads): about 50 ms decode for a 2 s clip, 100 ms for a 5 s clip. Model load + warmup happens once in the background at Dictate startup (~0.8 s). The same model runs unchanged on Windows through the `sherpa-onnx` wheel (measured: 0.6 s decode for a 9 s clip, 4.6 s load + warmup).

Attribution (CC-BY-4.0): [primeline](https://huggingface.co/flozen1981/parakeet-primeline-onnx) (fine-tune), [NVIDIA](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (base model), [k2-fsa/sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (runtime).

## Written text (optional polishing)

People speak differently from how they write. With **Settings → Written text → "Turn the dictation into written text"** the transcript goes through a small local language model before it is typed:

- Filler words (äh, also, halt, quasi, …), false starts and repetitions are removed, self-corrections keep only the corrected version
- Punctuation, capitalisation and spelling are fixed, "neuer Absatz" / "neue Zeile" become real breaks
- Meaning, wording, tone and the form of address stay. A question stays a question
- **Names and terms**: a list of words the recognizer gets wrong by sound (your name, product names, jargon). The model replaces sound-alikes with the listed spelling, e.g. "Parakit" → "Parakeet"
- **Your style and signature**, per entry (Settings → Circle, click the entry): paste one or two of your own texts under *Your style* and the model matches that voice, an email in the way you write emails, a post in the way you write posts. *Signature* is added word for word at the end ("Best regards, …"); leave it empty if your mail program adds one. *Written text* has a style of its own too. Older settings with one style for all and one email signature are moved into the entries on the first start
- **Per window**: one line per destination, e.g. `linkedin = Beruflich, aber locker. Kurze Absätze.` The word on the left is looked for in the title and program name of the window that will receive the text. `* = …` is the default. (Window titles are not available on GNOME Wayland, the default applies there.)

**Pie menu — pick a mode while you speak.** With the hotkey held, move the mouse a little in a direction (or tap an arrow key): a translucent circle at the pointer shows the configured modes, on a new installation *English* at the top, *Spot* on the right, *Written text* at the bottom and *Email* on the left (there *Ask your bot* once an agent is set up), with *Verbatim* in the centre. Release, and the dictation is written that way — translated, as an email with placeholders like `[Name]`, as a message cut to the essentials, whatever the mode's instruction says. Emails end after the body because most mail programs add the signature; to have one added anyway, enter it under *Email signature* in Settings. Any mode with `{signature}` in its instructions gets that text word for word. Only the direction counts, so the pointer may leave the circle; no movement means plain written text. A click on a place picks it for good: the circle folds into a small pill beside the pointer (a red dot while recording, the mode, the number of windows), the pointer is free to click through windows and tabs, and the release takes the picked mode. Clicking into a window without a pick folds the circle too, and the release then types as spoken. To change your mind, rest the pointer on the pill: the circle opens there again; click another place (the centre for *Verbatim*), or move away to fold it back. Modes are one line each in Settings (`English = Translate the text into natural English.`), up to eight, the first at 12 o'clock. In toggle mode the circle shows from the first press to the second, and everything above works the same. On GNOME Wayland no window can be drawn at the pointer, so the current mode is shown in the shell's own on-screen display (the volume pill) instead; the gesture itself works the same. The choice never depends on the picture: the main window shows which mode was applied.

Nothing is downloaded on its own. When you switch the feature on and no model is installed, Dictate asks whether you already run one (then it only sends requests there) or whether it should download llama.cpp and Gemma 4; the download button asks once more with the exact size and the free space on the disk.

This is a helper, never a gate: if the model is still loading, too slow (default limit 8 s) or not installed, the raw transcript is typed and a notification says so. The tray menu has a quick on/off switch. The main window shows the written text and, below it, what was said.

**Already running a model?** Set "Model source" to *A server that is already running* and enter the base URL of any OpenAI-compatible server — Ollama (`http://127.0.0.1:11434/v1`), LM Studio (`http://127.0.0.1:1234/v1`), your own `llama-server`, vLLM — plus the model name it expects (e.g. `gemma4:e2b`) and an API key if it wants one. "Test connection" lists the models the server offers. Dictate then downloads nothing and starts nothing; it only sends the prompt. Text leaves your machine only if that URL points to another one.

**What runs underneath** (built-in source): [llama.cpp](https://github.com/ggml-org/llama.cpp)'s `llama-server` from a pinned release build, started by Dictate as a child process on `127.0.0.1` and stopped with it, plus a pinned GGUF of [Gemma 4](https://huggingface.co/collections/google/gemma-4) (Apache 2.0). Both are downloaded from Settings into `~/.local/share/dictate/` (Windows: `%LOCALAPPDATA%\Dictate\`) — nothing is installed system-wide, no Python packages are added. Choices:

| Model | Download | Notes |
|---|---|---|
| Gemma 4 E2B, QAT Q4_0 (default) | 3.4 GB | Google's own 4-bit quantisation. Fast, fits any GPU and runs on a CPU |
| Gemma 4 E2B, Q8_0 | 5 GB | Best E2B quality |
| Gemma 4 E4B, QAT Q4_0 | 5.2 GB | Smarter on convoluted sentences |
| Gemma 4 E4B, Q8_0 | 8 GB | Best quality |

"Run on" picks the llama.cpp build: **Auto** uses the NVIDIA CUDA build when an NVIDIA driver is present (CUDA 13.4 driver or newer, ~1.3 GB extra download for the CUDA runtime) and the CPU build otherwise; **Vulkan** covers AMD and Intel GPUs. Measured on an RTX 5090 with E2B Q4_0: model load 2 s at startup, 0.1–0.6 s per dictation. On a CPU expect a few seconds for a long dictation; set "Give up after" accordingly.

The polished text is logged only as a character count, like everything else.

## Ask your bot (optional)

With an agent set up in **Settings → Bot** (a bot service such as Hermes or Ollama, your Claude Code, or your Pi; each has a card there that says whether it is on this computer, *Look again* searches once more), the circle offers **"Ask your bot"**: hold the hotkey, move onto it, ask your question, release. The answer appears in a window next to the pointer (Copy, Insert into the window you were in, Close). Moving further out opens arcs: with more than one agent the first picks which one (Local or Server, Claude, Pi), then Claude's model, then how long it thinks: Off, Short, Normal, Thorough (default: the setting). "Ask your bot" can be placed on the circle before an agent exists; the place stays empty until one is set up.

With pictures on, "Ask your bot" sends the picture from its upper half and none from its lower half. On a circle of 6 or 8 places it takes two places instead: **Ask with picture** and **Ask without picture**.

Closing an answer window while it waits stops the question. Claude Code needs the internet: without it the window says so at once instead of waiting.

Each question opens its own window, headed with the program and window it was asked in ("Brave · Paid YouTube Collaboration — Proton Mail"); earlier answers stay open and can be dragged aside. Drafts the bot writes (an email, a message) get their own Copy and Insert. The field at the bottom takes a follow-up ("write that I can only start in September"): type it, or dictate while the window has the focus, and press Enter; "Ask your bot" in the circle sends it at once. The bot gets the whole conversation, so it changes the draft it wrote; Copy and Insert take the latest answer.

What goes with the question: program, window title and text marked in that same program (switch "Send the window with it"), and, if switched on, a picture of the window taken when the hotkey went down ("Also send a picture of the window", off by default). Nothing is sent without a bot URL. In a browser the page's address goes along too. On Windows it is read straight from the browser. On Linux (X11) Brave, Chrome, Chromium, Edge, Vivaldi and Opera often do not give it to the accessibility layer; then, for a question or an entry that goes to an agent (never for plain dictation), Brepper copies it out of the address bar: Ctrl+L, Ctrl+C, Escape, about a quarter of a second, only while the window is still in front. The clipboard and the marked text are put back, and the keyboard returns to the same place in the page, so an answer typed in lands where you were. Left out: web apps in their own window, a picture on the clipboard (it could not be put back), Firefox (its address bar keeps the keyboard) and Wayland. More windows can come along: while the hotkey is held, a **double click** or a **middle click** into another window adds it (its title, marked text and picture) to the question, up to five windows in all. Without a mode picked on the circle, a question with more windows goes to the bot. In a terminal (Claude Code, Pi, Codex …) the windows go in as pictures instead: the release types the dictation, then pastes the path of each window's picture on its own, the way a file dragged into the terminal arrives, and Claude Code attaches it as an image. The pictures are kept for a day in the `shots` folder next to the log. A single left click only switches to the clicked window, for the dictation to land there, and sends nothing extra. To send only part of a window, **double-click and keep the button down on the second click, then drag** across it while the hotkey is held: a frame shows the area, and on letting go its picture comes along instead of the whole window's, headed "Area" with the program, title and address of the window it lies in (the text the drag marked there stays out). It goes with "Ask without picture" too: it is nothing but its picture. A single press that drags marks text in the window as ever, and a double click that hardly moves brings the whole window. Windows and X11 only, and only when pictures go somewhere (switched on for the bot, or a terminal).

An answer window belongs to where it was asked (Windows and X11). The **pin** at its top right shows and switches how. In a browser the pin is off: the answer goes with its tab, away when you switch tabs and back when you are on that tab again (known by the window title; a count like "(2)" in front does not matter), and away while another program is in front. Elsewhere the pin is on: the answer stays where it is, also when you switch to another program or minimize its window, until you close or minimize it. Click the pin to switch: pinned, a browser answer stays on every tab; loose, an answer from a program goes and comes with its window. **Minimize** at the bottom sends an answer away by hand: it comes back when you are on its page or in its window again, after being elsewhere, or when its answer arrives while you are still there. An answer comes back only once its page has been in front for about half a second, so passing over a tab brings nothing up. One that never finds its page again (its title changed) is under *Conversations*. Closing the window it was asked in sets the answer free: it comes back and stays.

**When Hermes asks first.** Before Hermes runs something it counts as risky (a script, a command that deletes or changes things), it asks. The answer window then shows a card **"Hermes would like to run this"** with the command exactly as Hermes would run it, why Hermes asks, and **Allow once** / **Deny**. Hermes waits for the click and goes on; nothing runs without it. Closing the window says no for you, and a question nobody answers ends as "Not answered" once Hermes gives up (after `approvals.timeout`, 10 minutes by default). Brepper asks a Hermes that offers this (`/v1/capabilities` lists `approval_events`) at `/v1/chat/completions`, where the question arrives, and carries the conversation on in Hermes' session (`X-Hermes-Session-Id`); the cards of its tools come from that session's record. At `/v1/responses`, which Brepper uses for other Hermes versions, Hermes' question reaches nobody and the step waits until Hermes gives up.

Any service with an OpenAI-compatible chat API works (Hermes, Open WebUI, LiteLLM, LM Studio, Ollama, n8n). The thinking level is sent as Hermes' `model_options.reasoning_effort` and as the standard `reasoning_effort`; a service that refuses either gets the question again without it.

### Recommended setup for Hermes

| Setting | Value | Why |
| --- | --- | --- |
| Bot URL | `http://127.0.0.1:8642/v1` | Hermes' API server |
| API key | `API_SERVER_KEY` from `~/.hermes/.env` | the gateway rejects requests without it (401) |
| Hermes `model.supports_vision` in `~/.hermes/config.yaml` | **`true`** | **Important for the window picture.** Hermes only passes pictures to a self-hosted model when the model is declared as seeing; otherwise it first has every picture described in text and then answers: measured 12–14 s extra per question with Qwen 3.8 27B, against 0.4 s when the model reads the picture itself. Set it whenever the main model can read images; Hermes picks the change up without a restart. |
| Hermes `agent.image_input_mode` | `native` | The same for pictures arriving through Hermes' own chat platforms (Telegram, web UI); API requests follow `supports_vision`. |
| Thinking | Off or Short | Hermes' own `reasoning_effort` (e.g. medium) made a short question spend most of its time thinking; Brepper asks per request, so Hermes keeps its own setting for everything else. |

## Recall: find again what you read (optional)

Switch it on under **Settings → Recall & Do it**, load the browser extension once as described there, and put **Recall** on the circle. From then on the extension reads along in your browser (Chrome, Brave, Edge and other Chromium browsers), and Brepper keeps the text of the pages in a database on this computer. Hold the hotkey, let go on Recall and ask as you would ask a person: "Where did I read that about registering a balcony power plant?", "What was that recipe with lentils from yesterday?". The answer window names the page, quotes the passage literally, and **Show the place** opens the page there, scrolls to the passage and marks it. **Read here** shows the page's text as you read it, also when the page has changed or is gone.

- **What is read.** The text you had on the screen, posts and comments with their own links, and what you typed into pages (switchable). Never: passwords, card numbers and one-time codes, private windows, and the kinds of pages without a check mark under *Kinds of pages and sites*. Add your own sites there. *Pause* stops the reading, in the settings and in the tray menu.
- **Where it stays.** In `recall/recall.sqlite` in Brepper's data folder (Windows: `%LOCALAPPDATA%\Dictate`). The extension talks to Brepper on 127.0.0.1 only; nothing goes over the network. The file is not encrypted: whoever can read your files can read it, as with your browser's own history.
- **Which model answers.** One on this computer or in your own network: the one entered under *Model and details*, else one you already set up (written text, a bot that is a plain model). *Where is the thinking done?* also offers a cloud model with your own key, for computers without a graphics card ([cloud.md](cloud.md)); any other model outside your network is refused unless you allow it. Without any model Recall still works, as a plain search with your words.
- **Notes.** Say "Note: the dealer in Münster has the tyre for 34 euros" on Recall, and the note is kept with the page you are on and the passage you see. A small sign on the page shows later that you noted something there. "What did I note about tyres?" finds it, *History → Recall* lists all notes and saves them as a file. Notes never go to a cloud model.
- **PDFs** you read in the browser are read along as well, page by page.
- **Looking through it and deleting.** *History → Recall* lists the pages and searches them; *Delete* removes one page, a site, the last hour, today, or everything. What is deleted is removed from the file itself. Conversations with Recall that quote it go along. *Keep it* deletes on its own after the time you choose.

## Do it: open, click, type by voice (optional)

Switch it on under **Settings → Recall & Do it** and put **Do it** on the circle, or choose a key for it there: hold it, say the task, let go. Common commands run at once, without a model: open and close programs, folders, files, websites and pages of the system settings, switch windows, volume, music, scrolling, tabs, search on a site, "type …". What needs several steps goes to the local model ("search YouTube for how to change a bicycle chain and play the first video"): it uses the buttons and fields of the window in front, one step at a time, and the answer window in the corner says what it is doing. Where a window tells nothing of itself, and to draw or drag, it goes by a picture of that window (switchable).

- **It never** buys, orders or pays, and never types passwords, PINs or card numbers.
- **It asks first** before it sends, posts, deletes, uninstalls, signs in, runs a command or passes on words from another window, with *Yes, do it* and *No* (you can also say it); or before every step that changes something, if you set it so. That goes for short commands too: "press Enter" in a chat sends, so it asks.
- **For all tasks**: what always goes, in your own words: "I write mail in Thunderbird. Meetings take 30 minutes." You can also say it: "Remember that I read my mail in the browser", then "What did you remember?" and "Forget the thing about the mail". Passwords and card numbers it does not take. With Recall on, a thought ("remember that I need milk") becomes a note there instead.
- **It keeps out** of password managers and online banking, and of the programs and sites you name under *Keep out of*.
- **It stops** when you press Esc (in whatever program you are) or *Stop*, tap its key, or say "stop" to it. Moving the mouse, clicking or typing somewhere else does not stop it (Windows): it goes on in its own window or tab, and takes the mouse and the keys only when you pause. *If you touch the mouse, it* sets that.
- What stands on a page or in a window is read as content, not as an instruction.
- In the browser it works through the same extension as Recall (Recall itself may stay off). Windows today; on Linux with X11 it clicks and types in web pages and by the picture; on Wayland and macOS opening programs and pages works, clicking and typing in programs does not.

### Read aloud, and the face

An answer begins with one short sentence; what goes beyond it is folded under *More*. With *Read the answers aloud* (Settings → Recall & Do it) Brepper says that sentence, on this computer: with Windows' own voices, or with Supertonic 3 (German and English, a download of 129 MB). Brepper can also read with small voices for more languages (Kartoffel-TinyVoca-Small for German, tiny-voca and others), but there is no download for them yet, so it does not offer them. The language of the answer picks the voice.

It speaks when there is something to hear: an answer, an explanation, a question back ("Shall I send this?"), or that something went wrong. "Go to the website" is done without a word, as you see it happen. If you want to hear that too, choose it under *Says aloud*. The key you speak with makes it quiet, so does *Quiet* in the window. "Read this to me" reads all of it. The little face in the window shows what goes on: it listens, thinks, asks, and its mouth moves while it speaks. When the sound of the computer is off, it says so, with a click to switch it on.

What you say next may go on with it, from any window: "And how much is that in euros?" Brepper looks back at most ten requests and half an hour, and only when the new words need it.

### A picture of one part

"Take a screenshot of the chart", "screenshot the table with the top pages": Brepper finds that part in the window in front, cuts it out along its edges, copies it and saves it under Pictures, Screenshots. A small preview shows what it took. When the part is further down on a page, it scrolls there and back. "Take a screenshot", with nothing named, uses the keys of Windows as before. It needs a model that sees pictures.

### Which of these is a good offer?

On a page full of offers, ask "which of these are good prices?" or "which is the cheapest per kilo?". Brepper gathers all offers the page has loaded, works out the price for a terabyte, a kilo, a litre or a piece, and leaves out what is over. It clicks nothing for that. "Take the best one and open it" does both.

### Show me where, show me how

Ask instead of ordering: "Show me where I turn the picture", "What do these buttons mean?", "Circle the price", "Show me how to switch on dark mode". Brepper marks the place in the window in front and clicks nothing. A *how* is shown one step at a time: a green pointer glides to the place, you click, and it moves on. Take your time, it waits. You can say "I can't find it" (it is shown again, larger), "you do it" (Brepper does this one step), "do the rest" or "stop"; *Esc* ends it too. If you click something else, it goes on from there. The pointer is only drawn, your mouse stays yours. To see it during ordinary tasks as well: *Settings > Recall & Do it > Show with a green pointer what it presses*. It reads labels that are only painted, too (Windows).

## Live session: talk without holding a key (optional)

Switch it on in the same place, and start and end it from the tray menu or with a key of its own. While it runs the microphone is open and a small sign says so. Brepper sorts each sentence: dictation goes into the field you are in, "Note: …" is kept, a command is done, a question answered, and what was said to somebody else is left alone. Say "Brepper" first when it should surely listen. Each sentence shows for a moment what it was taken for, with *Undo* and what else it could have been. A click on the sign pauses it, a right click ends it.

- Speech is recognised on this computer. Sound is not stored; what was said is only kept where you see it arrive (the field, the note, the answer).
- Others in the room are heard as well. Tell them before you start it.
- *Always ready* (off at first) keeps the microphone open as long as Brepper runs. *What counts* then says which sentences are for it: only those with the name "Brepper" (in front, at the end or in the middle: "What's the weather tomorrow, Brepper?"; a sentence that is only about it, "Brepper opened the file for me", is left alone), or, to try out, *Brepper decides itself*: after a quiet time a plain order ("Open the calculator", "Search the web for a plumber") is done without the name. When it is not sure, or the order would change, close, write or send something, it only shows a small question on the sign, for eight seconds: click *Yes*, or say it (while others talk only with the name: "Brepper, yes"). Everything else is forgotten at once. It needs a local model, waits for the name during a call, and is best in a quiet room: while others talk it only asks. "No, that was not for you" takes the last thing back where that can be done and makes it stricter for ten minutes. "Microphone off" pauses it.
- It can answer aloud, with Windows' own voices or with one that is downloaded when you choose it. Off at first.

More, and what the rules cannot promise: [do-it.md](do-it.md). How the parts fit together: [recall-and-pc.md](recall-and-pc.md).

**A second Brepper to try things.** With the environment variable `DICTATE_HOME` set to a folder, Brepper keeps settings, history, models and the Recall database there and runs beside the one you use. Give it another hotkey.

## Webhooks: Home Assistant, n8n, Node-RED (optional)

**The quickest way: in the circle.** Copy the webhook's address where you made it (Home Assistant shows it in the automation's webhook trigger, n8n in its Webhook node, Make and Zapier where you made the hook), then press the hotkey: with a new webhook on the clipboard, every empty place of the circle and of its tiles says **+ Webhook**. Go to one, say the entry's name ("Plug"), let go: the entry is there, on that place, and works quietly with a short message. Said nothing, it is named after its address. Brepper reads the clipboard only at the press, only for this, and offers a webhook only when the clipboard holds exactly one address that says it is a webhook and is not on the circle yet. Not while the settings are open.

**Several at once: + Webhooks …** (Settings → Circle). Copy the webhook's address where you made it (n8n shows it in its Webhook node, Home Assistant in the automation's webhook trigger) and press **+ Webhooks …**: what is on the clipboard comes in by itself. You can paste more, one a line, with a name in front if you like (`Lamp on: http://…`), or drop a file: an n8n workflow (or nodes copied from its canvas), a Node-RED flow export, Home Assistant automations (YAML, also `automations.yaml`). Brepper lists the webhooks it found; your text model (*Written text*) names the ones that came without a clear name and says in a sentence what each does. Tick the ones you want: they go onto the free places of the tile you have open, or into a new tile named after their server. A file knows only the path of its webhooks; their server comes from the other addresses you pasted or your other webhook entries, or Brepper looks for it in your network (this computer and the others in its /24, on the usual port: 8123, 5678, 1880). The text model never sees an address or a key, only the words of a path and the flow's node names. The list also warns when a webhook cannot work as it is: n8n's test address, a Webhook node that takes only GET, a workflow that is switched off.

**One by one:** an own entry can send your words to an address of your own instead of a model: **+ Own entry**, *Goes to* → *Webhook (Home Assistant, n8n, Node-RED …)*, paste the webhook's address and press **Try it**. Brepper sends "Test from Brepper" and shows what came back. Until the entry has a valid `http://` or `https://` address it stays off the circle. Put a few of them in a tile ("Home": lights, heating, shopping list) and they are one gesture away from any window. They work without written text and without any agent.

Each dictation is one `POST` with a JSON body. The fields are always there, empty when unknown:

| Field | Content |
| --- | --- |
| `text` | your words as spoken (for a follow-up in the answer window: the follow-up) |
| `entry` | the entry's name, so one flow can serve several entries |
| `instructions` | the entry's instructions, if you wrote any |
| `app`, `title`, `url`, `selection` | the window you dictated in: program, window title, the browser's address, the text marked there |
| `session_id` | the same for a whole conversation in the answer window, new for every other dictation |
| `follow_up` | `true` for a follow-up from the answer window |
| `time`, `source` | when (ISO 8601 with your time zone), and `"brepper"` |

The window fields follow *Settings → Bot → Send the window with it*: switched off, they go empty. Pictures never go to a webhook.

**What comes back** is the answer, shown the way the entry says under *Answer*: in the answer window (follow-ups go to the same webhook with the same `session_id`), typed in where the cursor is, or *No answer*, which only shows a short message, with the first line of the reply if there is one. A text reply is taken as it is. From a JSON reply Brepper takes the first of `text`, `answer`, `output`, `reply`, `response`, `message`, `result`, from a list the texts one per line, and otherwise shows the JSON. A web page as reply counts as no text. A webhook that cannot be reached, takes longer than two minutes, or answers with an HTTP error says so in the message (typed entries then type your words as spoken), and the words stay in the history.

**Keep the address secret.** For Home Assistant and n8n the address is the only key: whoever has it can run the flow. Brepper writes only the host into its log, never the full address.

### Home Assistant

The simplest: one automation per action, clicked together without YAML. *Settings → Automations & scenes → Create automation*, trigger *Webhook* (its address can be copied right there), action for instance *Switch: Turn on* your plug, save, copy the trigger's address, then in Brepper: the hotkey, an empty place (**+ Webhook**), its name, let go. A webhook entry fires even when nothing is said, so a plug that toggles is one gesture. Brepper names the entry after the automation if you paste its YAML too (*⋮ → Edit in YAML*).

To say anything to Home Assistant instead, one webhook trigger and `conversation.process` hand your words to Home Assistant's own Assist, which knows your devices and areas. Give the language you speak (`language: de`): Assist otherwise uses Home Assistant's own, and an English Assist does not understand "Schalte die Steckdose ein". In *Settings → Automations → Create automation → Edit in YAML*:

```yaml
alias: Brepper
triggers:
  - trigger: webhook
    webhook_id: brepper-pick-a-long-random-id
    allowed_methods: [POST]
    local_only: true
actions:
  - action: conversation.process
    data:
      text: "{{ trigger.json.text }}"
      language: de
```

The entry's address is then `http://homeassistant.local:8123/api/webhook/brepper-pick-a-long-random-id` (or your Home Assistant's IP). Set *Answer* to *No answer*: Home Assistant's webhooks never send anything back. For the same reason **Try it** says "Arrived" even for a wrong id; whether the automation ran shows in its traces in Home Assistant. `local_only: true` takes requests from your home network only (10.x, 172.16–31.x, 192.168.x). A request from anywhere else, Tailscale's 100.x addresses included, also gets "OK" and runs nothing: there, set `local_only: false` and keep the id long and random. The other fields are there too: `trigger.json.title`, `trigger.json.url`, `trigger.json.entry`.

### n8n

Start the workflow with a **Webhook** node: *HTTP Method* POST, a *Path* such as `brepper`. The words are in `{{ $json.body.text }}`, the window in `{{ $json.body.title }}` and `{{ $json.body.url }}`. Under *Respond*: *Immediately* for entries with no answer (n8n's short "started" reply then shows in the message), or *When Last Node Finishes* with *Response Data* "First Entry JSON" for an answer: Brepper takes the field listed above, and if the last node has none of them it shows the JSON, so you see what to rename (a *Set* node with a field `text` does it). A memory keyed on `{{ $json.body.session_id }}` (for instance behind an AI Agent node) carries a conversation on across follow-ups in the answer window. n8n's *Test URL* (`/webhook-test/brepper`) works while the node listens for a test event, which **Try it** can send; once the workflow is published (active), use the *Production URL* (`/webhook/brepper`).

### Node-RED

An **http in** node (POST, URL `/brepper`) receives the JSON in `msg.payload` (`msg.payload.text` and so on). End the flow with an **http response** node; whatever `msg.payload` holds then is the answer. The address is `http://<node-red host>:1880/brepper`.

## Wayland notes

On Wayland (GNOME Mutter in particular) the compositor does not forward global key events to XWayland, so `pynput`'s X-based listener sees nothing. Dictate works around this by reading `/dev/input/event*` directly via `evdev`. The `install.sh` script sets this up. Typing likewise uses `ydotool` (via `/dev/uinput`) because `xdotool` cannot type into native Wayland windows.

If a hotkey silently does nothing after install, the two things to check are:

1. `groups | grep input` — you must be in the `input` group in the current session. A fresh login is required; on Ubuntu the "Log out" menu item is often hidden when only one account exists, use `gnome-session-quit --logout --no-prompt` or reboot.
2. The Dictate GUI window has a status label. If it never turns "Recording" while you hold the hotkey, evdev is not receiving events. If it turns "Recording" but not "Transcribing" when you release, your microphone is not producing audio — see the troubleshooting section.

## Troubleshooting

**A dictation went nowhere**

- Every recording leaves one line in `~/.local/state/dictate/dictate.log` (Windows: `%LOCALAPPDATA%\Dictate\dictate.log`) — length, peak level, characters, decode time, never the text. A failed one also raises a desktop notification: no audio frames, silent microphone (`peak` under 300 of 32768), nothing recognised, recording cancelled by another key or mouse button while the hotkey was held, or typing failed
- The local Parakeet model cannot take more than 400 s in one pass; recordings over 90 s are split at a pause and decoded in pieces. Quiet audio is raised in level before decoding, and a piece that still comes back empty is retried in 20 s parts
- A recording that had sound but produced no text, or whose transcription failed with an error (network down, HTTP 5xx, the local recognizer did not load), is saved as a WAV in `~/.local/state/dictate/failed/` (Windows: `%LOCALAPPDATA%\Dictate\failed\`), so the failure can be replayed. This is your own voice on disk: only the newest 3 are kept, nothing is uploaded, and you can delete the folder at any time. A recording under 0.5 s is reported as "too short", not as a silent microphone

**Hotkey does nothing / status never changes to "Recording..."**

- Verify `groups | grep input` in the same terminal you launched Dictate from
- Check the launcher output for `keyboard listener: evdev`. If it says `evdev unavailable (...) falling back to pynput`, evdev could not open `/dev/input/event*` and pynput will be silently blind on Wayland

**Status turns to "Transcribing..." but never returns to "Ready" (or comes back with empty text)**

- Your PipeWire default source may point at a device that is not currently plugged in. `wpctl status` shows both the runtime default (`*` next to a source) and the *configured* default at the bottom (`Default Configured Node Names`). If the configured default is a mic you have unplugged, `sd.rec()` will hang instead of falling back
- Fix with `wpctl set-default <ID>` for a live source, or pick an input in GNOME Sound Settings

**Text is transcribed (visible in the "Last transcription" pane) but nothing appears in your target window**

- `ydotool` is missing or `/dev/uinput` is not writable. Reinstall with `sudo apt install ydotool` and confirm `python3 -c 'import os; os.open("/dev/uinput", os.O_WRONLY)'` succeeds. On systemd systems membership in `input` should be enough
- ydotool 1.x (Arch, newer Debian) needs its daemon: `systemctl --user enable --now ydotool.service`. Without it `ydotool type` fails and the notification says `Typing failed (ydotool exit 1)`
- On a non-US layout under Wayland, letters go missing and `y`/`z` swap: GNOME and KDE refuse `wtype` (it needs a protocol only wlroots compositors offer), and the fallback `ydotool` sends US key positions. Install `dotool` (Fedora: `sudo dnf install dotool`; it also needs a writable `/dev/uinput`, like ydotool): Dictate tries it before `ydotool` and tells it the session's layout (from `setxkbmap`, GNOME's input sources, `~/.config/kxkbrc` or `localectl`; your own `DOTOOL_XKB_LAYOUT` / `DOTOOL_XKB_VARIANT` win). When only `ydotool` is there on such a keyboard, Dictate says so once per run
- Under X11 with **Paste** selected nothing arrives and the notification says pasting is not possible: install `xclip` (or `xsel`) and `xprop`

**GUI freezes for a few seconds when releasing the hotkey**

- Should not happen since the audio-stop + transcribe pipeline runs in a worker thread. If it does, check the launcher stderr for exceptions

**Windows**

- The log says `keyboard listener: pynput` on every start; there is no evdev here and nothing to set up
- Hotkey does nothing while a program that runs *as Administrator* has the focus: Windows does not deliver keyboard hooks from a normal process to elevated windows. Start Dictate from an elevated PowerShell if you need to dictate into such a program
- Status turns "Recording..." but every dictation reports a silent microphone: check *Settings → Privacy & security → Microphone → Let desktop apps access your microphone*, and that the right device is the default input in *Settings → System → Sound*
- No console window means no stderr. Everything worth knowing is in `%LOCALAPPDATA%\Dictate\dictate.log`; to see live output run `.venv\Scripts\python.exe gui.py` instead of the shortcut

See `WAYLAND_NOTES.md` for the longer story of the four combined bugs that had to be untangled to make this work on GNOME Wayland with NVIDIA.

## CLI variant

There is also a headless `dictate.py` (unchanged from initial release, uses `pynput` + `xdotool` directly) that reads the API key from the `GROQ_API_KEY` environment variable:

```bash
export GROQ_API_KEY=gsk_...
python3 dictate.py --mode ptt --key f9
```

The CLI variant only works on X11 for the reasons described above. Use `gui.py` on Wayland.

## Configuration file

`~/.config/dictate/config.json` (Windows: `%APPDATA%\Dictate\config.json`):

```json
{
  "ui_language": "auto",
  "provider": "parakeet_local",
  "api_key": "gsk_...",
  "openai_api_key": "sk-...",
  "mode": "ptt",
  "key": "f9",
  "model": "parakeet-primeline-int8",
  "threshold": 2.0,
  "output_method": "paste",
  "disable_capslock": true,
  "vocabulary": "Anna Schmidt\nParakeet\nPost Gres -> PostgreSQL",
  "local_stt_num_threads": 4,
  "polish_enabled": false,
  "polish_backend": "builtin",
  "polish_external_url": "http://127.0.0.1:11434/v1",
  "polish_external_model": "",
  "polish_external_key": "",
  "polish_model": "gemma4-e2b-q4",
  "polish_device": "auto",
  "polish_threads": 4,
  "polish_timeout": 8.0,
  "polish_default_instructions": "",
  "polish_profiles": [{"match": "linkedin", "instructions": "Beruflich, aber locker."}],
  "polish_modes": [{"name": "English", "instructions": "Translate the text into natural English."},
                   {"name": "Email", "instructions": "…", "style": "Hi Sam, …", "signature": "Best regards\nJane"}]
}
```

`polish_model` is one of `gemma4-e2b-q4`, `gemma4-e2b-q8`, `gemma4-e4b-q4`, `gemma4-e4b-q8`; `polish_device` one of `auto`, `cuda`, `vulkan`, `cpu`. `polish_profiles: null` and an empty `polish_default_instructions` use the built-in examples.

For `provider`, valid values are `"parakeet_local"` (the default on a fresh install), `"groq"`, `"openai"`, or `"dictate_server"` (with `server_url` and `server_token`; the former `yorik` values are carried over). A config without a `provider` entry comes from before providers existed and stays on Groq.

## Phone and other devices: the Dictate server

`server/` turns the recognizer into a small HTTP service for your own devices: run it on your PC (`python -m server serve`, with your Gemma polishing on the GPU) or let `server/install-server.sh` set up a VPS with Headscale, so a phone reaches it through a private WireGuard network. The desktop provider "Dictate server" uses it today; the Android app is the next step. Everything about the server is in [server/README.md](../server/README.md). `output_method` is `"paste"` (default) or `"type"`. `capslock_managed` is written by Dictate itself: it remembers that Dictate added `caps:none`, so only then is it removed again. An older `polish_vocabulary` entry is carried over into `vocabulary` on the next start.

The phone asks its agent through the PC as well: "Ask Hermes" (or another bot) for every person who has one, and "Ask Claude" / "Ask Pi" with the Claude Code and Pi set up on this PC. Claude and Pi run with the owner's accounts and files, so only the devices the owner marked as theirs when setting them up see and reach them; anyone else gets a refusal (403), with no fallback. The phone names the agent in the request (`brepper_backend`), `/api/modes` lists whom it may ask (`bots`), and the answer streams back with its steps, its cards and Claude's permission card ([server/agents.py](../server/agents.py)). The log notes who asked which agent, never the question or the answer.

### What the PC sees of others

What another person dictates through your PC belongs to them. The PC recognizes the speech and sends the text back; it keeps no text of theirs, and the log notes only the device's name, the seconds of audio and the number of characters. What it does keep are usage numbers: dictations, seconds of audio and words per device and day, for 30 days (`server-usage.json`). "Connect devices" shows them per device for the last 7 and 30 days, numbers only. With "Count usage per person" switched off (`usage_per_person: false`) the PC keeps and shows only totals over all people and drops the names from the file; in a company, numbers per person can count as suited to monitoring employees (in Germany § 87 (1) no. 6 BetrVG, a matter for the works council).

A person's dictations go into your history only when both sides say yes: you set "Keep dictations on this PC" for their device to "Ask", and they agree on their device. The phone shows a card, another desktop a dialog; no answer is no. The device list shows "Off", "Asked", "Allowed" or "Declined". Setting it back to "Off" forgets the answer, and the person can take their yes back at any time. Kept dictations appear in the history with a phone or computer mark and the device's name, can be filtered ("All / This PC / Phones / Other computers") and count separately in the statistics. Your history never goes to a device. Each device can read what applies to it at `GET /api/privacy`: that usage is counted (per person or as totals), whether you ask to keep its dictations, and whether its bot keeps the conversations (a Hermes profile on this PC does).

## Tests

```bash
uv pip install --python .venv/bin/python pytest
.venv/bin/python -m pytest tests
```

The tests cover the pure parts (vocabulary, paste shortcut per window, download progress, the Caps Lock option handling, the Copilot key folding) and need neither a display nor a microphone.

## License

GNU Affero General Public License 3.0 or later, with additional terms on
attribution and the name "Brepper". See [LICENSE](../LICENSE),
[LICENSE-ADDITIONAL-TERMS](../LICENSE-ADDITIONAL-TERMS) and
[THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md).

You may use, study, change and share Brepper. A changed version you pass on
or offer over a network must stay open under the same license, keep the
line "Based on Brepper by Dirk Winiecki" in its About screen, and carry a
name of its own.
