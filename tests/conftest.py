"""Test setup: the modules import pynput and sounddevice at load time, which
want a display and PortAudio. Neither is needed for these tests. No test
touches the real home folder or the network."""
import os
import sys
import tempfile
import types
from pathlib import Path

# core.py picks its config, state and data folders at import time. Point them
# at an empty folder first, so no test reads the user's settings or writes
# tokens and usage counters into the real Dictate folders.
_TEST_HOME = Path(tempfile.mkdtemp(prefix="dictate-tests-"))
for _var in ("APPDATA", "LOCALAPPDATA"):
    os.environ[_var] = str(_TEST_HOME / _var)
os.environ["HOME"] = os.environ["USERPROFILE"] = str(_TEST_HOME)


def _loopback(host) -> bool:
    import ipaddress
    host = str(host or "").split("%")[0]
    if host in ("", "localhost") or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified


def _offline():
    """No test leaves this computer: looking up a name or connecting anywhere
    but loopback fails as offline does. A window signed in to Trail (the Spot
    window, the settings signing out) asks the real server from a thread,
    which may outlive its test: so for the whole run, not per test."""
    import errno
    import socket
    real_lookup, real_connect, real_connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex

    def lookup(host, *a, **kw):
        if not _loopback(host.decode() if isinstance(host, bytes) else host):
            raise socket.gaierror(socket.EAI_NONAME, f"offline in tests: {host}")
        return real_lookup(host, *a, **kw)

    def blocked(address):
        return isinstance(address, tuple) and not _loopback(address[0])

    def connect(self, address):
        if blocked(address):
            raise OSError(errno.ENETUNREACH, f"offline in tests: {address[0]}")
        return real_connect(self, address)

    def connect_ex(self, address):
        return errno.ENETUNREACH if blocked(address) else real_connect_ex(self, address)
    socket.getaddrinfo = lookup
    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex


_offline()

os.environ.setdefault("PYNPUT_BACKEND", "dummy")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The tests compare English texts, also on a computer whose Windows is German.
import i18n  # noqa: E402
i18n.system_language = lambda: "en"

try:
    import sounddevice  # noqa: F401
except Exception:
    sys.modules["sounddevice"] = types.SimpleNamespace(InputStream=None)

try:
    import evdev  # noqa: F401
except ImportError:
    # Just enough of python-evdev for evdev_listener to import.
    ecodes = types.SimpleNamespace(
        KEY_LEFTCTRL=29, KEY_RIGHTCTRL=97, KEY_LEFTALT=56, KEY_RIGHTALT=100,
        KEY_LEFTSHIFT=42, KEY_RIGHTSHIFT=54, KEY_LEFTMETA=125, KEY_RIGHTMETA=126,
        KEY_CAPSLOCK=58, KEY_PAUSE=119, KEY_SCROLLLOCK=70, KEY_INSERT=110,
        KEY_HOME=102, KEY_END=107, KEY_PAGEUP=104, KEY_PAGEDOWN=109,
        KEY_UP=103, KEY_DOWN=108, KEY_LEFT=105, KEY_RIGHT=106, KEY_F23=193,
        KEY_A=30, KEY_Z=44, KEY_ESC=1, BTN_SIDE=0x113, BTN_EXTRA=0x114, BTN_FORWARD=0x115,
        BTN_BACK=0x116, BTN_TASK=0x117, EV_KEY=1, EV_REL=2, REL_X=0, REL_Y=1,
        **{f"KEY_F{i}": 58 + i for i in range(1, 11)}, KEY_F11=87, KEY_F12=88,
    )
    fake = types.ModuleType("evdev")
    fake.ecodes = ecodes
    fake.InputDevice = None
    sys.modules["evdev"] = fake
    sys.modules["evdev.ecodes"] = ecodes


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _tidied_between_tests():
    """As in the program (tidy.py): garbage is looked for between two tests, in the thread of the windows, never in the
    thread of a test's little server, which would wait for ever for a window it took apart."""
    import gc
    gc.disable()
    yield
    young, middle, old = gc.get_count()
    if young > 700:
        gc.collect(2 if old > 20 else 1 if middle > 10 else 0)


@pytest.fixture(autouse=True)
def _claude_reachable(monkeypatch):
    """No test reaches out to Claude's service to see whether it is online."""
    import claude_code
    monkeypatch.setattr(claude_code, "reachable", lambda timeout=3.0: True)


@pytest.fixture(autouse=True)
def _own_state(monkeypatch, tmp_path):
    """What is read from core.STATE_DIR at each use (the Trails kept for the
    circle) is each test's own: one test's Trails never show on another's circle."""
    import core
    monkeypatch.setattr(core, "STATE_DIR", tmp_path / "state")


@pytest.fixture(autouse=True)
def _no_agent_scan(monkeypatch):
    """The settings look for agents on this computer; tests find none."""
    import agent_finder
    monkeypatch.setattr(agent_finder, "scan", lambda timeout=1.0, home=None: {"claude": "", "pi": "", "servers": []})


@pytest.fixture(autouse=True)
def nothing_said_before(monkeypatch, request):
    """Many tests ask one thing after the other as if each came from somebody else. What was said before is kept
    (earlier.py) only in tests that ask for the fixture remembers_turns."""
    import earlier
    earlier.forget()
    if "remembers_turns" not in request.fixturenames:
        monkeypatch.setattr(earlier, "keep", lambda *a, **kw: None)
    yield
    earlier.forget()


@pytest.fixture(autouse=True)
def _nobody_is_speaking():
    """The program tells the tasks when somebody dictates (pc_place.speaking); the one of a test's program does not outlive the test."""
    yield
    import sys
    if "pc_place" in sys.modules:
        sys.modules["pc_place"].speaking = None


@pytest.fixture
def remembers_turns():
    return None
