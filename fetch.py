"""Large files over a line that may break: every byte that came is kept.

    fetch.get(url, dest, size, digest, on_bytes=lambda done, whole: …, stop=event)

A file grows under its name with ".part" and gets its own name only when it is
whole and its checksum fits, so what lies in the folder is never half a file.
A broken line is taken up where it stopped, also after the program was closed.

What goes wrong is a Trouble with a sentence for the person and a kind:
    offline   no way out, or it broke again and again: worth trying again later
    page      something else than the file came (the sign-in page of a hotel)
    disk      no room
    folder    the file cannot be written (a virus scanner, rights)
    server    the file is not there, or the server is in trouble
    stopped   `stop` was set
"""
import hashlib
import shutil
import time
from pathlib import Path

import requests

import core
from i18n import tr

TIMEOUT = (15, 30)          # seconds to connect, and without a single byte
TRIES, PAUSE_S = 4, 1.5     # how often a broken line is taken up at once, without a byte in between
SPARE = 200_000_000         # what a disk has to have left when the file is on it
CHUNK = 1 << 16             # what is lost at most when the line breaks


class Trouble(RuntimeError):
    def __init__(self, kind, text=""):
        self.kind = kind
        super().__init__(text or {
            "offline": tr("No connection to the internet."),
            "page": tr("The network wants something first: open any page in your browser and sign in there."),
            "server": tr("The download server does not answer properly at the moment."),
            "folder": tr("The file cannot be saved on this computer."),
            "stopped": tr("Stopped."),
        }.get(kind, kind))


def no_room(needed) -> Trouble:
    return Trouble("disk", tr("There is not enough room on the disk: {gb} GB have to be free.", gb=f"{(needed + SPARE) / 1e9:.1f}"))


def room_for(folder, needed) -> bool:
    folder = Path(folder)
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free >= needed + SPARE
    except OSError:
        return True             # a drive that does not tell: the writing will


def digest_of(path, digest) -> str:
    """The file's checksum, in the way `digest` is one: SHA-256, or "git:…", which is what the hub gives for small files."""
    h = hashlib.sha1(f"blob {path.stat().st_size}\0".encode()) if digest.startswith("git:") else hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return ("git:" if digest.startswith("git:") else "") + h.hexdigest()


def get(url, dest, size=0, digest="", on_bytes=None, stop=None) -> None:
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    damaged = dry = 0
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        while True:
            before = part.stat().st_size if part.exists() else 0
            if size and before > size:
                part.unlink()
                before = 0
            if size and not room_for(dest.parent, size - before):
                raise no_room(size - before)
            if not size or before < size:
                try:
                    whole = _once(url, part, before, size, on_bytes, stop)
                except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as e:
                    got = part.stat().st_size if part.exists() else 0
                    dry = 0 if got > before else dry + 1
                    core.log.warning("download of %s broke off at %d bytes: %s", dest.name, got, type(e).__name__)
                    if dry >= TRIES:
                        raise Trouble("offline") from e
                    _wait(PAUSE_S * (dry + 1), stop)
                    continue
                if not whole:           # the other side ended early without an error
                    dry = 0 if part.stat().st_size > before else dry + 1
                    if dry >= TRIES:
                        raise Trouble("offline")
                    _wait(PAUSE_S, stop)
                    continue
            if digest and digest_of(part, digest) != digest:
                part.unlink()
                damaged += 1
                core.log.warning("download of %s: the checksum does not fit", dest.name)
                if damaged >= 2:
                    raise Trouble("server")
                continue
            part.replace(dest)
            return
    except requests.RequestException as e:
        raise Trouble("server") from e
    except OSError as e:
        if getattr(e, "errno", None) == 28 or getattr(e, "winerror", None) == 112:
            raise no_room(max(0, size)) from e
        core.log.warning("download of %s cannot be written: %s", dest.name, e)
        raise Trouble("folder") from e


def _once(url, part, have, size, on_bytes, stop) -> bool:
    """One request, from `have` on. True: the file is whole."""
    with requests.get(url, stream=True, timeout=TIMEOUT, headers={"Accept-Encoding": "identity", **({"Range": f"bytes={have}-"} if have else {})}) as r:
        if r.status_code == 416:            # there is nothing after what we have
            if size:
                part.unlink()
                return False
            return True
        if r.status_code >= 400:
            core.log.warning("download of %s: HTTP %d", part.name, r.status_code)
            raise Trouble("server")
        if have and r.status_code != 206:   # it does not know about parts: from the beginning
            have = 0
        length = int(r.headers.get("Content-Length") or 0)
        if size and length and have + length != size or "text/html" in r.headers.get("Content-Type", ""):
            raise Trouble("page")
        whole = size or have + length
        with open(part, "ab" if have else "wb") as f:
            for block in r.iter_content(chunk_size=CHUNK):
                if stop is not None and stop.is_set():
                    raise Trouble("stopped")
                f.write(block)
                have += len(block)
                if on_bytes:
                    on_bytes(have, whole)
        return not whole or have >= whole


def _wait(seconds, stop):
    if stop is None:
        time.sleep(seconds)
    elif stop.wait(seconds):
        raise Trouble("stopped")
