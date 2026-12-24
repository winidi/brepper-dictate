"""Optional text polishing: spoken words -> written text, through a local
Gemma 4 model served by llama.cpp.

Everything here is opt-in. The runtime (a pinned llama.cpp release build)
and the model (a pinned GGUF from HuggingFace) are downloaded on demand from
Settings into core.DATA_DIR, the same way the Parakeet model is. Nothing
leaves the machine: llama-server listens on 127.0.0.1 only.

A failed or slow polish never loses a dictation — the caller falls back to
the raw transcription.
"""
import contextlib
import ctypes
import difflib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Callable, Optional

import requests

import core
import fetch
import wm
from i18n import tr

# ---------------------------------------------------------------------------
# Pinned llama.cpp release build. Bump deliberately; every user then gets the
# bits that were tested with the models below.
LLAMA_BUILD = "b11658"
_RELEASE_URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}/"

# (platform, device) -> release assets. The CUDA builds need the cudart
# archive next to them; both unpack into the same folder.
_ASSETS = {
    ("win32", "cuda"):   [f"llama-{LLAMA_BUILD}-bin-win-cuda-13.4-x64.zip",
                          "cudart-llama-bin-win-cuda-13.4-x64.zip"],
    ("win32", "vulkan"): [f"llama-{LLAMA_BUILD}-bin-win-vulkan-x64.zip"],
    ("win32", "cpu"):    [f"llama-{LLAMA_BUILD}-bin-win-cpu-x64.zip"],
    ("linux", "cuda"):   [f"llama-{LLAMA_BUILD}-bin-ubuntu-cuda-13.4-x64.tar.gz",
                          f"cudart-llama-{LLAMA_BUILD}-bin-ubuntu-cuda-13.4-x64.tar.gz"],
    ("linux", "vulkan"): [f"llama-{LLAMA_BUILD}-bin-ubuntu-vulkan-x64.tar.gz"],
    ("linux", "cpu"):    [f"llama-{LLAMA_BUILD}-bin-ubuntu-x64.tar.gz"],
}
# macOS: one build for the graphics chip (Metal) and the CPU alike.
_MAC_BUILD = [f"llama-{LLAMA_BUILD}-bin-macos-{'arm64' if platform.machine() == 'arm64' else 'x64'}.tar.gz"]
_ASSETS[("darwin", "metal")] = _ASSETS[("darwin", "cpu")] = _MAC_BUILD
# Rough unpacked sizes, so Settings can refuse a download that cannot fit.
_RUNTIME_MB = {"cuda": 1300, "vulkan": 150, "cpu": 100, "metal": 60}

DEVICES = [
    ("auto",   "Auto (GPU if an NVIDIA driver is found, else CPU)"),
    ("cuda",   "NVIDIA GPU (CUDA 13.4 driver or newer)"),
    ("vulkan", "Any GPU (Vulkan)"),
    ("cpu",    "CPU only"),
]
MAC_DEVICES = [
    ("auto",   "Auto (the Mac's graphics chip)"),
    ("cpu",    "CPU only"),
]


def devices():
    """The choices of where the model runs, for this platform."""
    return MAC_DEVICES if sys.platform == "darwin" else DEVICES

# Pinned models. The QAT Q4_0 files are Google's own 4-bit quantisation
# (trained for it, so it loses less than a plain Q4); Q8_0 is the quality
# choice when there is VRAM to spare.
MODELS = {
    "gemma4-e2b-q4": {
        "label":    "Gemma 4 E2B — QAT Q4_0 (3.4 GB, fast, fits any GPU/CPU)",
        "repo":     "google/gemma-4-E2B-it-qat-q4_0-gguf",
        "revision": "675cff42a74c774d6cb76f76d8eacb49b48c9b93",
        "file":     "gemma-4-E2B_q4_0-it.gguf",
        "size_mb":  3350,
        "bytes":    3349516256,
        "sha256":   "fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634",
    },
    "gemma4-e2b-q8": {
        "label":    "Gemma 4 E2B — Q8_0 (5 GB, best E2B quality)",
        "repo":     "ggml-org/gemma-4-E2B-it-GGUF",
        "revision": "b4243c156154b6dca9324415f8c7ccc098b4aed1",
        "file":     "gemma-4-E2B-it-Q8_0.gguf",
        "size_mb":  4967,
        "bytes":    4967497152,
        "sha256":   "996d08777aadc6bfd3c7375ef70ba25a0f55240075860754fdb18d6d860aa63a",
    },
    "gemma4-e4b-q4": {
        "label":    "Gemma 4 E4B — QAT Q4_0 (5.2 GB, smarter, still quick)",
        "repo":     "google/gemma-4-E4B-it-qat-q4_0-gguf",
        "revision": "4b4a2c1d584be7264f87aac328a1bc739ce81b6c",
        "file":     "gemma-4-E4B_q4_0-it.gguf",
        "size_mb":  5155,
        "bytes":    5154941280,
        "sha256":   "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee",
    },
    "gemma4-e4b-q8": {
        "label":    "Gemma 4 E4B — Q8_0 (8 GB, best quality)",
        "repo":     "ggml-org/gemma-4-E4B-it-GGUF",
        "revision": "b8093469224f83f5c38f691eb906c380e9e63114",
        "file":     "gemma-4-E4B-it-Q8_0.gguf",
        "size_mb":  8031,
        "bytes":    8031242688,
        "sha256":   "34be82b17b4942d389b9b527170c4b058027abdd32531fda063d3d97dd8ce80a",
    },
    "gemma4-12b-q4": {
        "label":    "Gemma 4 12B — QAT Q4_0 (7 GB, better but slower answers in Recall, needs a GPU with 10 GB)",
        "repo":     "google/gemma-4-12B-it-qat-q4_0-gguf",
        "revision": "29d097773436b69ff9feafd636ab4cf873786537",
        "file":     "gemma-4-12b-it-qat-q4_0.gguf",
        "size_mb":  6976,
        "bytes":    6975879296,
        "sha256":   "93567e57a8fe10b23569b9d9ec38cd005deedf71e29477c421a4b83f418a538b",
    },
}
DEFAULT_MODEL = "gemma4-e2b-q4"

MODELS_DIR = core.DATA_DIR / "models"
RUNTIME_DIR = core.DATA_DIR / "llama.cpp"
SERVER_LOG = core.STATE_DIR / "llama-server.log"

CTX_SIZE = 4096          # a dictation plus style sample and instructions
ASSIST_CTX_SIZE = 16384  # with Recall or the PC control: the text of a page and its controls
# The answer's budget is tight for the model on this computer: its context
# (CTX_SIZE) holds the request and the answer, and a small model that does
# not stop is cut off soon. A server of the user's own or one online gets at
# least this much: models that must think first (GLM, Qwen 3 on OpenRouter)
# spend hundreds of tokens on that before the text. A ceiling, not a cost: a
# model stops when its text is done, and online only what it writes is paid.
EXTERNAL_MIN_TOKENS = 4096
DEFAULT_TIMEOUT = 8.0    # seconds; after that the raw text is typed
DEFAULT_THREADS = 4

# Shipped as examples; the user edits these in Settings. The match string is
# looked for (case-insensitively) in the window title and the program name.
DEFAULT_PROFILES = [
    {"match": "linkedin", "instructions": "Beruflich, aber locker. Kurze Absätze. Keine Floskeln."},
    {"match": "youtube",  "instructions": "Locker, direkt, Du-Form."},
    {"match": "terminal", "instructions": "Nur Rechtschreibung und Zeichensetzung korrigieren, Wortlaut unverändert lassen."},
]
DEFAULT_INSTRUCTIONS = "Natürlicher Schreibstil, so wie die Person spricht, nur in Schriftsprache."

SYSTEM_PROMPT = """You are a dictation editor. The user speaks a text; you return the same text the way it would be written.

What you do:
- Remove everything that only comes from speaking: filler words (äh, ähm, also, halt, quasi, sozusagen, im Endeffekt, tatsächlich, irgendwie, ja, ne, okay), false starts, abandoned or repeated phrases. For a self-correction keep only the corrected version.
- Turn rambling spoken sentences into clear written sentences. You may reorder words, split or join sentences, as long as every point the speaker made stays and nothing new is added.
- Fix spelling, punctuation and capitalisation. Proper German with umlauts and ß. Names of products and programs are spelled the usual way.
- Spoken formatting commands become formatting: "neuer Absatz" or "Absatz" is a blank line, "neue Zeile" a line break.
- When the speaker counts off two or more points ("erstens … zweitens …", "eins … zwei …", "Punkt eins … Punkt zwei …", "first … second …"), or announces a list ("hier die Liste", "folgende Punkte", "Einkaufsliste") and then names three or more items, write them as a numbered list with one point per line.
- Keep the language, the form of address (du/Sie), the tone and the speaker's own words where they work. Do not make the text more formal than it is. Do not answer questions in the text, do not comment, do not summarise.
- Keep the meaning exactly. A question stays a question, a statement stays a statement, "vielleicht" stays "vielleicht". When in doubt, change less.
- Output only the written text, nothing else.

Example:
Dictation: ähm ja also ich wollte fragen ob wir das meeting morgen äh auf nachmittag verschieben können weil ich vormittags hab ich einen termin beim zahnarzt der ist um zehn also ich wäre erst so gegen zwölf wieder da
Written: Ich wollte fragen, ob wir das Meeting morgen auf den Nachmittag verschieben können. Vormittags habe ich um zehn einen Termin beim Zahnarzt und wäre erst gegen zwölf wieder da.

Example:
Dictation: schick mir bitte die datei bis montag nein bis dienstag neuer absatz danke dir
Written: Schick mir bitte die Datei bis Dienstag.

Danke dir.

Example:
Dictation: für morgen müssen wir erstens die agenda verschicken zweitens den raum buchen und drittens kaffee bestellen
Written: Für morgen müssen wir:
1. Die Agenda verschicken
2. Den Raum buchen
3. Kaffee bestellen"""


# ---------------------------------------------------------------------------
# Platform / device

def _platform() -> str:
    if core.IS_WINDOWS:
        return "win32"
    if core.IS_LINUX:
        return "linux"
    return sys.platform


def supported() -> bool:
    return (_platform(), "cpu") in _ASSETS


def has_nvidia() -> bool:
    return shutil.which("nvidia-smi") is not None


def resolve_device(device: str) -> str:
    if device == "auto":
        if sys.platform == "darwin":
            return "metal"
        return "cuda" if has_nvidia() else "cpu"
    return device


def runtime_dir(device: str) -> Path:
    return RUNTIME_DIR / LLAMA_BUILD / resolve_device(device)


def server_binary(device: str) -> Optional[Path]:
    name = "llama-server.exe" if core.IS_WINDOWS else "llama-server"
    d = runtime_dir(device)
    if not d.exists():
        return None
    for p in d.rglob(name):
        return p
    return None


def model_path(model_id: str) -> Path:
    m = MODELS[model_id]
    return MODELS_DIR / m["repo"].split("/")[-1] / m["file"]


def model_installed(model_id: str) -> bool:
    return model_path(model_id).exists()


def installed(cfg) -> bool:
    """Built-in: runtime for the configured device and the model are present.
    External: a URL is configured (whether it answers is checked when used)."""
    if cfg.get("polish_backend", "builtin") == "external":
        return bool((cfg.get("polish_external_url") or "").strip())
    return (server_binary(cfg.get("polish_device", "auto")) is not None
            and model_installed(cfg.get("polish_model", DEFAULT_MODEL)))


def download_size_mb(cfg) -> int:
    """What a download from Settings would still have to fetch."""
    mb = 0
    device = cfg.get("polish_device", "auto")
    if server_binary(device) is None:
        mb += _RUNTIME_MB[resolve_device(device)]
    model_id = cfg.get("polish_model", DEFAULT_MODEL)
    if not model_installed(model_id):
        mb += MODELS[model_id]["size_mb"]
    return mb


def free_space_mb(path: Path = None) -> int:
    p = path or core.DATA_DIR
    while not p.exists():
        p = p.parent
    return int(shutil.disk_usage(p).free / 1e6)


# ---------------------------------------------------------------------------
# Downloads

def _download(url: str, dest: Path, progress_cb: Optional[Callable[[str], None]], label: str,
              fraction_cb=None, size: int = 0, digest: str = "", stop=None) -> None:
    """Fetch url to dest (fetch.get: a broken line goes on where it stopped);
    progress_cb gets status lines with speed and time left, fraction_cb feeds
    a progress bar."""
    meter = core.ProgressMeter(label, progress_cb, fraction_cb)
    fetch.get(url, dest, size, digest, meter.update, stop)


def _extract(archive: Path, into: Path) -> None:
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(into)
    else:
        with tarfile.open(archive) as t:
            if hasattr(tarfile, "data_filter"):
                t.extractall(into, filter="data")
            else:
                t.extractall(into)


def download_runtime(device: str, progress_cb: Optional[Callable[[str], None]] = None,
                     fraction_cb=None, stop=None) -> Path:
    """Fetch and unpack the pinned llama.cpp build for this platform/device."""
    key = (_platform(), resolve_device(device))
    if key not in _ASSETS:
        raise RuntimeError(f"no llama.cpp build for {key[0]} / {key[1]}")
    into = runtime_dir(device)
    into.mkdir(parents=True, exist_ok=True)
    for asset in _ASSETS[key]:
        archive = into / asset
        if not archive.exists():
            _download(_RELEASE_URL + asset, archive, progress_cb, f"llama.cpp {asset}", fraction_cb, stop=stop)
        if progress_cb:
            progress_cb(tr("Unpacking {asset} ...", asset=asset))
        if fraction_cb:
            fraction_cb(None)   # busy: unpacking has no byte count
        _extract(archive, into)
        archive.unlink()
    binary = server_binary(device)
    if binary is None:
        raise RuntimeError(f"llama-server not found after unpacking into {into}")
    if not core.IS_WINDOWS:
        binary.chmod(0o755)
    return binary


def download_model(model_id: str, progress_cb: Optional[Callable[[str], None]] = None,
                   fraction_cb=None, stop=None) -> Path:
    """Fetch the pinned GGUF, like the speech model."""
    m = MODELS[model_id]
    dest = model_path(model_id)
    if dest.exists():
        return dest
    if progress_cb:
        progress_cb(tr("{file}: starting ...", file=m["file"]))
    for p in (dest.parent / ".cache" / "huggingface").rglob("*.incomplete"):      # what the hub's own tool left and would not go on with
        with contextlib.suppress(OSError):
            p.unlink()
    host = (os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
    _download(f"{host}/{m['repo']}/resolve/{m['revision']}/{m['file']}", dest, progress_cb, tr("Language model"), fraction_cb,
              m["bytes"], m["sha256"], stop)
    return dest


def download_all(cfg, progress_cb: Optional[Callable[[str], None]] = None, fraction_cb=None, stop=None) -> None:
    """Runtime first (small), then the model. Blocks; raises on failure.
    progress_cb(text) gets status lines, fraction_cb(0..1 or None) feeds a
    progress bar."""
    need = download_size_mb(cfg)
    free = free_space_mb()
    part = model_path(cfg.get("polish_model", DEFAULT_MODEL))
    part = part.with_name(part.name + ".part")
    if part.exists():
        need -= part.stat().st_size // 1_000_000        # it is on the disk already
    if need > 0 and free < need + 500:
        raise fetch.no_room(need * 1_000_000)
    device = cfg.get("polish_device", "auto")
    model_id = cfg.get("polish_model", DEFAULT_MODEL)
    if server_binary(device) is None:
        download_runtime(device, progress_cb, fraction_cb, stop)
    if not model_installed(model_id):
        download_model(model_id, progress_cb, fraction_cb, stop)
    if progress_cb:
        progress_cb(tr("Installed."))


# ---------------------------------------------------------------------------
# llama-server process

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _tie_child_to_parent(proc: subprocess.Popen):
    """Make sure llama-server dies with Dictate, even if Dictate is killed.
    Windows: a job object with KILL_ON_JOB_CLOSE. Linux: handled through
    PR_SET_PDEATHSIG in the preexec hook. Best effort; returns a handle to
    keep alive or None."""
    if not core.IS_WINDOWS:
        return None
    try:
        from ctypes import wintypes

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in
                        ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                         "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC),
                        ("IoInfo", IO_COUNTERS),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.windll.kernel32
        job = k32.CreateJobObjectW(None, None)
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        k32.AssignProcessToJobObject(job, wintypes.HANDLE(proc._handle))
        return job
    except Exception:
        core.log.exception("could not tie llama-server to this process")
        return None


def _linux_preexec():
    try:
        import signal
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(1, signal.SIGTERM)   # PR_SET_PDEATHSIG
    except Exception:
        pass


def server_command(binary: Path, model: Path, port: int, device: str, threads: int, parallel: int = 0,
                   ctx_size: int = CTX_SIZE):
    """parallel: number of slots that generate at the same time (continuous
    batching), each with its own ctx_size context. 0 leaves it to llama-server
    (it picks 4 slots that share one ctx_size context: plenty for one person)."""
    ngl = "0" if resolve_device(device) == "cpu" else "all"
    ctx = ["-c", str(ctx_size)]
    if parallel and parallel > 0:
        ctx = ["-c", str(ctx_size * parallel), "-np", str(parallel)]
    return [
        str(binary),
        "-m", str(model),
        "--host", "127.0.0.1", "--port", str(port),
        *ctx,
        "-ngl", ngl,
        "-t", str(threads),
        "--no-webui",
        "--reasoning", "off",   # Gemma 4 is a hybrid-thinking model; we want text, not thoughts
    ]


class Server:
    """One llama-server for one model. start() returns at once; the model
    loads in the background and is_ready() flips when /health says ok."""

    def __init__(self, model_id: str, device: str, threads: int, parallel: int = 0, ctx_size: int = CTX_SIZE):
        self.model_id = model_id
        self.ctx_size = ctx_size
        self.device = device
        self.threads = threads
        self.parallel = parallel
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self._proc: Optional[subprocess.Popen] = None
        self._job = None
        self._ready = threading.Event()
        self._failed: Optional[str] = None
        self._log = None

    def start(self) -> None:
        binary = server_binary(self.device)
        model = model_path(self.model_id)
        if binary is None or not model.exists():
            raise RuntimeError(tr("polishing runtime or model not installed"))
        cmd = server_command(binary, model, self.port, self.device, self.threads, self.parallel, self.ctx_size)
        SERVER_LOG.parent.mkdir(parents=True, exist_ok=True)
        self._log = open(SERVER_LOG, "w", encoding="utf-8", errors="replace")
        kw = {}
        if core.IS_WINDOWS:
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        elif core.IS_LINUX:
            kw["preexec_fn"] = _linux_preexec
        self._proc = subprocess.Popen(
            cmd, cwd=str(binary.parent), stdout=self._log, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, **kw,
        )
        self._job = _tie_child_to_parent(self._proc)
        core.log.info("llama-server started (pid %s, %s, %s on %s)",
                      self._proc.pid, self.model_id, LLAMA_BUILD, resolve_device(self.device))
        threading.Thread(target=self._wait_health, daemon=True).start()

    def _wait_health(self) -> None:
        t0 = time.monotonic()
        while True:
            proc = self._proc
            if proc is None:
                return
            if proc.poll() is not None:
                self._failed = tr("llama-server exited with {code} (see {log})", code=proc.returncode, log=SERVER_LOG)
                core.log.error(self._failed)
                self._ready.set()
                return
            try:
                r = requests.get(self.url + "/health", timeout=2)
                if r.status_code == 200:
                    core.log.info("llama-server ready after %.1fs", time.monotonic() - t0)
                    self._ready.set()
                    return
            except requests.RequestException:
                pass
            time.sleep(0.25)

    def is_ready(self) -> bool:
        return self._ready.is_set() and self._failed is None

    def error(self) -> Optional[str]:
        return self._failed

    def wait_ready(self, timeout: Optional[float] = None) -> bool:
        return self._ready.wait(timeout) and self._failed is None

    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception:
            pass
        if self._log:
            try:
                self._log.close()
            except Exception:
                pass
        core.log.info("llama-server stopped")

    def chat(self, messages, max_tokens: int, timeout: float) -> str:
        body = {
            "messages": messages,
            "max_tokens": max_tokens,
            # Rewriting wants faithfulness, not creativity: low temperature,
            # Gemma's recommended top_p / top_k otherwise.
            "temperature": 0.2,
            "top_p": 0.95,
            "top_k": 64,
            "reasoning_format": "none",
        }
        r = requests.post(self.url + "/v1/chat/completions", json=body, timeout=timeout)
        r.raise_for_status()
        return answer_text(r.json())


def answer_text(data) -> str:
    """The text of a /chat/completions answer. Raises, with words the user
    understands, when there is none worth typing: the model only thought
    (its budget used up on thinking), or its answer was cut off at
    max_tokens (typed, the end of the dictation would be missing)."""
    choice = (data.get("choices") or [{}])[0] or {}
    message = choice.get("message") or {}
    content = message.get("content")
    if isinstance(content, list):          # some servers send the text in parts
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    content = content if isinstance(content, str) else ""
    thought = message.get("reasoning") or message.get("reasoning_content") or "<think>" in content
    text = _THOUGHT.sub("", content).strip()
    if text.startswith("<think>"):
        text = ""                          # cut off while still thinking
    if not text and thought:
        raise RuntimeError(tr("the model only thought and wrote no text: choose one that need not think first"))
    if choice.get("finish_reason") == "length":
        raise RuntimeError(tr("the model's answer was cut off"))
    return content


class ExternalServer:
    """A model server somebody already runs: Ollama, LM Studio, llama-server,
    vLLM, anything with an OpenAI-compatible /chat/completions. Nothing to
    start or stop; Dictate only sends requests."""

    model_id = "external"
    device = "external"
    threads = 0

    def __init__(self, url: str, model: str, key: str):
        self.url = url.strip().rstrip("/")
        self.model = model.strip()
        self.key = key.strip()
        self._auto = ""            # the server's own model, asked once when none is set

    def _model(self, timeout: float) -> str:
        """The model to name: the configured one, else the first the server
        lists. Some servers (vLLM, NInfer) refuse a request without one."""
        if self.model or self._auto:
            return self.model or self._auto
        try:
            r = requests.get(self.url + "/models", headers=self._headers(), timeout=min(timeout, 5.0))
            r.raise_for_status()
            names = [m.get("id", "") for m in r.json().get("data", []) if m.get("id")]
        except Exception as e:
            core.log.debug("no model list at %s: %s", self.url, e)
            return ""
        self._auto = names[0] if names else ""
        if self._auto:
            core.log.info("written text uses the server's model %s", self._auto)
        return self._auto

    def start(self): pass
    def stop(self): pass
    def alive(self): return True
    def is_ready(self): return True
    def error(self): return None
    def wait_ready(self, timeout=None): return True

    def _headers(self):
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def chat(self, messages, max_tokens: int, timeout: float) -> str:
        body = {
            "messages": messages,
            "max_tokens": max(max_tokens, EXTERNAL_MIN_TOKENS),
            "temperature": 0.2,
            "top_p": 0.95,
            # Hybrid-thinking models (Gemma 4, Qwen 3) should answer, not think.
            # llama-server and vLLM honour this; others ignore the field
            # (OpenRouter: some models must think, hence EXTERNAL_MIN_TOKENS).
            "chat_template_kwargs": {"enable_thinking": False},
        }
        model = self._model(timeout)
        if model:
            body["model"] = model
        r = requests.post(self.url + "/chat/completions", json=body, headers=self._headers(), timeout=timeout)
        if r.status_code == 400 and body["max_tokens"] > max_tokens and _too_many_tokens(r):
            # A server with a small context (vLLM refuses a budget past it):
            # the tight budget after all.
            body["max_tokens"] = max_tokens
            r = requests.post(self.url + "/chat/completions", json=body, headers=self._headers(), timeout=timeout)
        r.raise_for_status()
        return answer_text(r.json())


def _too_many_tokens(r) -> bool:
    """Does this refusal say the budget does not fit the server's context?"""
    text = (r.text or "").lower()
    return "token" in text or "context" in text


def test_external(url: str, key: str = "", model: str = "", timeout: float = 5.0):
    """(ok, message). Lists the server's models; also checks the chosen one is among them."""
    s = ExternalServer(url, model, key)
    try:
        r = requests.get(s.url + "/models", headers=s._headers(), timeout=timeout)
        if r.status_code in (401, 403):
            return False, (tr("The server at {url} wants its API key: enter it under API key.", url=s.url)
                           if not key else tr("The server at {url} did not accept the API key.", url=s.url))
        r.raise_for_status()
        names = [m.get("id", "") for m in r.json().get("data", [])]
    except Exception as e:
        return False, tr("No OpenAI-compatible server at {url}: {err}", url=s.url, err=e)
    if s.model and names and s.model not in names:
        return False, tr("Server is up but has no model '{model}'. It offers: {names}", model=s.model, names=", ".join(names[:8]))
    # A real (one-word) request: a listing alone does not show that writing works.
    try:
        s.chat([{"role": "user", "content": "Reply with OK."}], max_tokens=4, timeout=max(timeout, 20.0))
    except Exception as e:
        detail = ""
        resp = getattr(e, "response", None)
        if resp is not None:
            try:
                detail = (resp.json().get("error") or {}).get("message", "") or resp.text[:200]
            except ValueError:
                detail = resp.text[:200]
        return False, tr("The server lists models but does not answer a request: {err}", err=detail or e)
    return True, tr("Server is up. Models: {names}", names=", ".join(names[:8]) or tr("(none listed)"))


_server = None
_server_lock = threading.Lock()


def get_server(cfg):
    """Start (or reuse) the server for the configured model/device. Returns
    None when the feature is off or nothing is installed."""
    global _server
    if not cfg.get("polish_enabled"):
        return None
    if cfg.get("polish_backend", "builtin") == "external":
        with _server_lock:
            if isinstance(_server, Server):
                _server.stop()   # the built-in one is not wanted any more
            url = cfg.get("polish_external_url") or ""
            if not url.strip():
                return None
            _server = ExternalServer(url, cfg.get("polish_external_model") or "", cfg.get("polish_external_key") or "")
            return _server
    model_id = cfg.get("polish_model", DEFAULT_MODEL)
    device = cfg.get("polish_device", "auto")
    threads = int(cfg.get("polish_threads", DEFAULT_THREADS))
    parallel = int(cfg.get("polish_parallel") or 0)    # the server sets this, see server/README.md
    ctx_size = ASSIST_CTX_SIZE if cfg.get("pc_enabled") or cfg.get("recall_enabled") else CTX_SIZE
    with _server_lock:
        s = _server
        if isinstance(s, ExternalServer):
            s = _server = None
        if s is not None and (s.model_id != model_id or s.device != device
                              or s.threads != threads or getattr(s, "parallel", 0) != parallel
                              or getattr(s, "ctx_size", CTX_SIZE) != ctx_size
                              or not s.alive()):
            s.stop()
            s = _server = None
        if s is None:
            if not installed(cfg):
                return None
            s = Server(model_id, device, threads, parallel, ctx_size)
            s.start()
            _server = s
        return s


def stop_server() -> None:
    global _server
    with _server_lock:
        if _server is not None:
            _server.stop()
            _server = None


# ---------------------------------------------------------------------------
# Context: which window will receive the text

def active_window():
    """(program name, window title) of the foreground window, or ("", "")
    where the desktop does not tell. See wm.py."""
    info = wm.get_backend().get_info(deep=False)
    return info.app_name, info.window_title


def profile_for(cfg, app: str, title: str) -> str:
    hay = f"{app} {title}".lower()
    profiles = cfg.get("polish_profiles")
    if profiles is None:
        profiles = DEFAULT_PROFILES
    for p in profiles:
        m = (p.get("match") or "").strip().lower()
        if m and m in hay:
            return p.get("instructions") or ""
    return cfg.get("polish_default_instructions") or DEFAULT_INSTRUCTIONS


# ---------------------------------------------------------------------------
# The polish itself

_THOUGHT = re.compile(r"<\|channel>.*?<channel\|>|<think>.*?</think>", re.S)


# The line a mail begins with, up to its comma: "Hallo Herr Dr. Brandt, die Heizung …".
_TITLE = r"(?:Dr|Prof|Mr|Mrs|Ms|Dipl|Ing|med|jur|[A-ZÄÖÜ])\."
_GREETING = (r"(?:(?:hallo|hi|hey|hello|moin|good (?:morning|afternoon|evening)|guten (?:tag|morgen|abend))\b"
             r"|(?:sehr geehrte[rsn]?|liebe[rs]?|dear)(?= +(?:(?-i:[A-ZÄÖÜ])|\[|alle?\b|everyone\b|colleagues\b|team\b)))")
_GREETED = re.compile(rf"(?:(?i:{_GREETING})(?:{_TITLE}|[^,\n.!?:;]){{0,80}},[ \t]+)+(?=\S)")
_MORE_NAMES = re.compile(r"(?!I\b)[A-ZÄÖÜ][\w.-]*(?: [A-ZÄÖÜ][\w.-]*)*(?:,| (?:und|and|&) [A-ZÄÖÜ])")
_SUBJECT = re.compile(r"\s*(?:Betreff|Subject)\s*:[^\n]*(?:\n\s*|$)", re.I)


def greeting_apart(out: str, mode: str) -> str:
    """An email's greeting on a line of its own, with a blank line after it: the model does it one time and leaves it the next.
    Only for a mode that asks for an email, and only where the text goes on behind the greeting's comma."""
    subject = _SUBJECT.match(out)
    if not (re.search(r"\b(?:complete|vollständige) e-?mail\b", mode, re.I) or subject and re.search(r"\be-?mail\b", mode, re.I)):
        return out
    m = _GREETED.match(out, subject.end() if subject else 0)
    # "Hallo Anna, Peter und Jonas, …": where it ends is not certain. A second greeting: the line is one already.
    if not m or _MORE_NAMES.match(out, m.end()) or re.match(rf"(?i:{_GREETING})", out[m.end():]):
        return out
    return out[:m.end()].rstrip() + "\n\n" + out[m.end():]


def _clean(out: str) -> str:
    out = _THOUGHT.sub("", out or "").strip()
    # A model that wraps its answer in quotes gets them taken off again.
    if len(out) >= 2 and out[0] == out[-1] and out[0] in "\"'„“":
        out = out[1:-1].strip()
    return out


EDIT_PROMPT = """You are a text editor. The user has selected a piece of text and speaks an instruction about it ("make it more formal", "shorten it", "translate it into English", "turn it into bullet points").

- Apply the instruction to the selected text and return the result, nothing else: no preamble, no quotes, no explanation.
- Keep everything the instruction does not ask to change: facts, names, numbers, the language (unless told to translate), the form of address.
- When the instruction is unclear, make the smallest sensible change.
- Output only the new text."""

# Marked text and a place for the written-text model, nothing said: what
# "Written text" does to it (a translation or a mode brings its own instructions).
MARKED_CLEAN = "Correct spelling, grammar and punctuation. Keep the wording and the language."


CONTEXT_BEFORE_MAX = 1500   # characters before the cursor, the end of them
CONTEXT_AFTER_MAX = 300     # characters after the cursor, the start of them
CONTEXT_TAIL_WORDS = 5      # words before the cursor quoted next to the dictation
CONTEXT_TERMS_MAX = 20      # names taken from the field into the word list

_WORD = re.compile(r"\w+")


def context_terms(text: str):
    """Words in the text around the cursor that are probably names, newest
    first: capitalised words inside a sentence and capitalised words with
    letters beyond German (Grzegorz, Małgorzata). They join the word list,
    so the model spells a name the way the field already does."""
    terms = []
    for m in _WORD.finditer(text or ""):
        w = m.group()
        if len(w) < 3 or not w[0].isupper() or w.isupper():
            continue
        foreign = re.search(r"[^\W\d_a-zA-ZäöüÄÖÜß]", w)
        if foreign or not core.ends_sentence(text[:m.start()]):
            terms.append(w)
    return list(dict.fromkeys(reversed(terms)))[:CONTEXT_TERMS_MAX]


def _similar(a: str, b: str) -> bool:
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def _echo_len(words, context, spoken):
    """How many of words, from the front, repeat the end of context (words
    lower case, context in reading order towards the cursor). 0 when the
    speaker began with that word anyway."""
    if not words or not context or (spoken and _similar(spoken[0], words[0])):
        return 0
    n = 0
    for k in range(1, min(len(words), len(context)) + 1):
        a, b = words[:k], context[-k:]
        if (_similar(a[0], b[0]) and _similar(a[-1], b[-1])
                and difflib.SequenceMatcher(None, a, b).ratio() >= 0.7):
            n = k
    return n


def strip_echo(out: str, before: str, raw: str, after: str = "") -> str:
    """A small model likes to write the text around the cursor again, often
    corrected, around the new text. Cut such repeats off: the longest start
    of out that matches the last words of before, the longest end that
    matches the first words of after, unless the speaker said those words.
    Returns "" when nothing new is left."""
    low = lambda s: [w.lower() for w in _WORD.findall(s)]
    spoken = low(raw)
    om = list(_WORD.finditer(out))
    ow = [m.group().lower() for m in om]
    head = _echo_len(ow, low(before)[-40:], spoken)
    tail = _echo_len(ow[head:][::-1], low(after)[:40][::-1], spoken[::-1])
    if not head and not tail:
        return out
    rest = out
    if tail:
        rest = rest[:om[len(om) - tail].start()].rstrip()
    if head:
        rest = rest[om[head - 1].end():].lstrip(" \t\r\n,.;:!?…")
    return rest.strip()


def _spelling_key(word: str) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", word.lower()) if not unicodedata.combining(c))
    return re.sub(r"(.)\1+", r"\1", plain)


def match_names(text: str, names) -> str:
    """A capitalised word that differs from a name in the field only by
    accents or doubled letters (Joana, Joanna) takes the field's spelling."""
    keys = {_spelling_key(n): n for n in names}
    def fix(m):
        w = m.group()
        return keys.get(_spelling_key(w), w) if w[0].isupper() else w
    return _WORD.sub(fix, text) if keys else text


_SPOKEN_BREAK = re.compile(r"^\W*(neuer absatz|neue zeile)\b\W*", re.I)


def keep_leading_break(out: str, raw: str) -> str:
    """A dictation that starts with "neuer Absatz" / "neue Zeile" starts
    with that break in the field, also when the model wrote the words out."""
    m = _SPOKEN_BREAK.match(raw)
    if not m:
        return out
    brk = "\n" if m.group(1).lower() == "neue zeile" else "\n\n"
    return brk + _SPOKEN_BREAK.sub("", out, count=1)


def build_messages(cfg, text: str, app: str, title: str, mode: str = "", notes: str = "", selection: str = "",
                   context_before: str = "", context_after: str = "", style=None):
    """The chat messages for one dictation.

    notes: per-destination notes sent by the client (the phone's "tone per
    app"); treated like a window rule and placed before the server's own.
    selection: when set, the dictation is an instruction applied to this text
    (edit mode); the answer replaces the selection. With nothing said (text
    empty) the mode's instructions are the instruction, else MARKED_CLEAN.
    context_before / context_after: the text already in the field around the
    cursor; the answer continues it and leaves it out.
    """
    if selection and selection.strip():
        user = []
        where = " — ".join(x for x in (app, title) if x)
        if where:
            user.append("Destination (the program and window the text is in): " + where)
        if notes and notes.strip():
            user.append("Notes for this destination: " + notes.strip())
        spoken = text.strip()
        if mode and mode.strip():
            # Nothing said (marked text, a place chosen): the place's instructions are the instruction.
            user.append(("Additional instruction: " if spoken else "Instruction: ") + mode.strip())
        elif not spoken:
            user.append("Instruction: " + MARKED_CLEAN)
        user.append("Selected text:\n" + selection.strip())
        if spoken:
            user.append("Instruction (spoken): " + spoken)
        return [
            {"role": "system", "content": EDIT_PROMPT},
            {"role": "user", "content": "\n".join(user)},
        ]
    system = [SYSTEM_PROMPT]
    before = (context_before or "")[-CONTEXT_BEFORE_MAX:]
    after = (context_after or "")[:CONTEXT_AFTER_MAX]
    vocab = core.vocabulary_terms(cfg)
    vocab += [t for t in context_terms(before + "\n" + after) if t not in vocab]
    if vocab:
        system.append("Names and terms the speaker uses. Speech recognition spells them "
                      "wrong by sound (\"Parakit\" for \"Parakeet\", \"Shmit\" for "
                      "\"Schmidt\"). Whenever a word in the dictation sounds like one of "
                      "these, replace it with the listed form, copied exactly, including "
                      "its capitalisation and punctuation:\n"
                      + "\n".join("- " + w for w in vocab))
    # The entry's own style sample; None: the one for all from older settings (polish_style).
    style = ((cfg.get("polish_style") if style is None else style) or "").strip()
    if style:
        system.append("Sample of the writer's own texts. Match this voice, "
                      "vocabulary and sentence length:\n---\n" + style + "\n---")
    if before.strip() or after.strip():
        # The field's text as background: names, tone. Quoted as a whole in
        # the user message, a small model writes it out again.
        system.append("Text already in the field the dictation goes into, for the spelling "
                      "of names and for the tone:\n---\n" + (before + after).strip() + "\n---")
    # Destination and its notes travel with the dictation, labelled, so a
    # small model does not mistake them for the text to rewrite.
    user = []
    where = " — ".join(x for x in (app, title) if x)
    if where:
        user.append("Destination (the program and window the text is typed into): " + where)
    # The client's notes come first (they are the user's own words for this
    # app), then the server's window rules.
    if notes and notes.strip():
        user.append("Notes for this destination: " + notes.strip())
    instr = profile_for(cfg, app, title).strip()
    if instr:
        user.append("Notes for this destination: " + instr)
    if mode and mode.strip():
        user.append("Special instruction for this dictation, it takes precedence over "
                    "the general rules (including the one about keeping the language): "
                    + mode.strip())
    tail = " ".join(before.split()[-CONTEXT_TAIL_WORDS:])
    if tail:
        user.append(f"Dictation (it goes right after \"…{tail}\" and continues it): " + text.strip())
    else:
        user.append("Dictation: " + text.strip())
    return [
        {"role": "system", "content": "\n\n".join(system)},
        {"role": "user", "content": "\n".join(user)},
    ]


SIGNATURE_MARK = "{signature}"   # older settings: in a mode's instructions, add polish_signature to the result


def polish(cfg, text: str, app: str = "", title: str = "", mode: str = "", notes: str = "", selection: str = "",
           context_before: str = "", context_after: str = "", timeout: Optional[float] = None,
           style: Optional[str] = None, signature: Optional[str] = None) -> str:
    """Return the polished text. Raises when the server is not ready or the
    request fails; the caller then types the raw text. timeout: seconds for
    the model's answer (default: the polish_timeout setting)."""
    # style, signature: the entry's own (pie.mode_entry). None: the older
    # settings, one style for all and polish_signature for instructions with
    # {signature} (a server whose settings were not moved into the entries).
    # The signature is added here, not by the model, so it arrives word for word.
    if signature is None:
        signature = (cfg.get("polish_signature") or "") if SIGNATURE_MARK in mode else ""
    signature = signature.strip()
    mode = mode.replace(SIGNATURE_MARK, "")
    s = get_server(cfg)
    if s is None:
        raise RuntimeError(tr("polishing is not installed"))
    if not s.wait_ready(timeout=0.0):
        raise RuntimeError(tr("polishing model is still loading"))
    if s.error():
        raise RuntimeError(s.error())
    if timeout is None:
        timeout = float(cfg.get("polish_timeout", DEFAULT_TIMEOUT))
    # Written text is rarely longer than the spoken original; allow some slack.
    # A mode can make it longer: an email adds a subject, greeting and closing.
    max_tokens = min(CTX_SIZE // 2, len(text) // 2 + (384 if mode.strip() else 128))
    if selection:
        # An edit may grow the text (bullet points, translation).
        max_tokens = min(CTX_SIZE // 2, len(selection) + len(text) // 2 + 256)
    elif context_before.strip():
        # Room for the end of the field's text, which a small model may write
        # again before the dictation (strip_echo takes it off).
        max_tokens = min(CTX_SIZE // 2, max_tokens + 128)
    messages = build_messages(cfg, text, app, title, mode, notes=notes, selection=selection,
                              context_before=context_before, context_after=context_after, style=style)
    out = _clean(s.chat(messages, max_tokens=max_tokens, timeout=timeout))
    if (context_before.strip() or context_after.strip()) and not selection:
        # The model's answer goes in at the cursor: without the text that is
        # already there, with the field's spelling of names.
        out = strip_echo(out, context_before, text, context_after)
        out = match_names(core.fit_to_context(out, context_before),
                          context_terms(context_before[-CONTEXT_BEFORE_MAX:] + "\n" + context_after[:CONTEXT_AFTER_MAX]))
        if out:
            out = keep_leading_break(out, text)
    if not out:
        raise RuntimeError(tr("model returned nothing"))
    out = greeting_apart(out, mode)
    return f"{out}\n\n{signature}" if signature else out
