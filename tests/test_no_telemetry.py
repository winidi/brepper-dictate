"""The speech runtime tells nobody how it is used: the switch is set before anything of it is loaded."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_switch_is_there_before_the_first_runtime_is_loaded():
    env = {k: v for k, v in os.environ.items() if k != "ORT_DISABLE_TELEMETRY"}
    code = ("import sys, os, core; assert os.environ['ORT_DISABLE_TELEMETRY'] == '1'; "
            "assert not any(m.split('.')[0] in ('onnxruntime', 'sherpa_onnx') for m in sys.modules)")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]


def test_the_program_sets_it_first():
    text = (ROOT / "dictate_main.py").read_text(encoding="utf-8")
    assert text.index('os.environ["ORT_DISABLE_TELEMETRY"] = "1"') < text.index("FROZEN =")
