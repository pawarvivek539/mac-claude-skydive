"""Smoke tests that run without a mic, a screen or Claude (safe for CI)."""
import os
import py_compile
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("VOICE_AGENT_AUTODENY", "1")


def test_all_modules_compile():
    for f in ROOT.glob("*.py"):
        py_compile.compile(str(f), doraise=True)


def test_risky_commands_need_confirm():
    import safety
    assert safety.needs_confirm("rm -rf ~/Desktop/x")
    assert safety.needs_confirm("git push origin main")
    assert not safety.needs_confirm("open -a Safari")


def test_main_has_help():
    import subprocess
    out = subprocess.run([sys.executable, str(ROOT / "main.py"), "--help"],
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "--text" in out.stdout
