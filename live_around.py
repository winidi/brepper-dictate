"""What this computer knows of the sound around it, for a live session that
decides by itself (live_sense.py): does another program use the microphone (a
call, a recording), does one play something, how long has nobody touched the
mouse or a key?

    Around().now()      -> Sounds(call="zoom", plays="spotify", idle=3.0)

Windows is asked for its list of sound streams (Core Audio sessions): who has
one open and how loud it is at this moment. No stream is opened for that, and
nothing of the sound is seen, only its level. When Windows does not answer, the
program is "?": there may be a call. Elsewhere nobody can be asked about the
microphones yet (able()). No Qt.
"""
import ctypes
import os
import time
from dataclasses import dataclass

import core
import pc_windows

RENDER, CAPTURE, ACTIVE = 0, 1, 1
AUDIBLE = 0.002                 # the peak of a stream, 0 to 1, from which on it is a sound
AGAIN_S = 0.4                   # asked twice within so long: the same answer
UNKNOWN = "?"                   # a program, but nobody knows which or whether
OFTEN_WRONG = 3                 # Windows did not answer so often in a row: it is not asked any more


@dataclass(frozen=True)
class Sounds:
    call: str = ""              # the program that listens to a microphone right now, besides Brepper
    plays: str = ""             # the program that is heard right now
    idle: float = 0.0           # seconds since the mouse or a key was used


def able() -> bool:
    """Can this system tell who uses the microphone? Without that "decides itself" is not offered: it would listen in on calls."""
    return core.IS_WINDOWS


def streams(flow) -> list:
    """[(process id, peak)] of every stream that runs, of the loudspeakers (RENDER) or the microphones (CAPTURE)."""
    out = []
    with pc_windows.Com() as com:
        devices = com.create("{BCDE0395-E52F-467C-8E3D-C4579291692E}", "{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        listed = com.obj(devices, 3, (ctypes.c_int, flow), (ctypes.c_uint32, 1))                # EnumAudioEndpoints: those in use
        manager_id = com.guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
        for i in range(com.value(listed, 3, ctypes.c_uint32)):
            device = com.obj(listed, 4, (ctypes.c_uint32, i))
            manager = com.obj(device, 3, (ctypes.c_void_p, ctypes.addressof(manager_id)), (ctypes.c_uint32, 23), (ctypes.c_void_p, None))
            sessions = com.obj(manager, 5)
            for k in range(com.value(sessions, 3, ctypes.c_int)):
                session = com.obj(sessions, 4, (ctypes.c_int, k))
                if com.value(session, 3, ctypes.c_int) != ACTIVE:
                    continue
                pid = com.value(com.query(session, "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"), 14, ctypes.c_uint32)
                peak = com.value(com.query(session, "{C02216F6-8C67-4B5B-9D00-D008E73E0064}"), 3, ctypes.c_float)
                out.append((pid, peak))
    return out


def _name(pid) -> str:
    path = pc_windows._process(pid)[0] if pid else ""
    return "" if not pid or pc_windows.is_own(pid, path) else os.path.splitext(os.path.basename(path.replace("\\", "/")))[0].lower() or UNKNOWN


class Around:
    """Asked when somebody begins to speak and when the sentence is over, never in between."""

    def __init__(self):
        self._last, self._at, self._wrong = Sounds(), 0.0, 0

    def now(self) -> Sounds:
        if time.monotonic() - self._at < AGAIN_S:
            return self._last
        call = plays = ""
        if core.IS_WINDOWS and self._wrong >= OFTEN_WRONG:
            call = UNKNOWN
        elif core.IS_WINDOWS:
            try:
                call = next((n for n in (_name(pid) for pid, _ in streams(CAPTURE)) if n), "")
                plays = next((n for n in (_name(pid) for pid, peak in streams(RENDER) if peak > AUDIBLE) if n), "")
                self._wrong = 0
            except Exception as e:  # noqa: BLE001 — then nothing is known
                self._wrong, call = self._wrong + 1, UNKNOWN
                core.log.info("live: the sounds around cannot be told (%s)", type(e).__name__)
        elif core.IS_LINUX or core.IS_MACOS:
            plays = UNKNOWN if pc_windows.playing() else ""
        try:
            idle = pc_windows.idle_seconds()
        except Exception:  # noqa: BLE001
            idle = 0.0
        self._last, self._at = Sounds(call, plays, idle), time.monotonic()
        return self._last
