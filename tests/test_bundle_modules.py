"""The list of the app's own modules: what the build puts in (packaging/dictate.spec) and what --selftest imports."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dictate_main  # noqa: E402


def test_the_build_and_the_self_test_leave_out_the_same_modules():
    spec, main = ((ROOT / f).read_text(encoding="utf-8") for f in ("packaging/dictate.spec", "dictate_main.py"))
    names = lambda text: set(re.findall(r'"(\w+)"', text))
    assert names(re.search(r"PLATFORM_ONLY = \{(.*?)\}", spec, re.S)[1]) == names(re.search(r"platform_only = \{(.*?)\}", main, re.S)[1]) - {"linux", "win32"}
    assert names(re.search(r"NOT_APP = \{(.*?)\}", spec, re.S)[1]) == names(re.search(r"p\.stem not in \((.*?)\)", main, re.S)[1])


def test_every_module_of_the_app_can_be_imported_here():
    todo = "; ".join(f"import {m}" for m in dictate_main.app_modules())
    r = subprocess.run([sys.executable, "-c", todo], cwd=ROOT, capture_output=True, text=True, timeout=120, env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"})
    assert r.returncode == 0, r.stderr[-600:]
