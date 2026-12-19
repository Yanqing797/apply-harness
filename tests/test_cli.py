import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from apply_harness.cli import main

RESULT = ("mode=mock confirmed=1 handoff=1 unconfirmed=1\n"
          "mock_submit_calls=2 replay_submit_calls=0 external_calls=0\n")


def test_demo_offline(monkeypatch, capsys):
    calls = []

    def denied(*args, **kwargs):
        calls.append(True)
        raise AssertionError("external access")

    for target, name in ((socket, "socket"), (socket, "create_connection"), (socket, "getaddrinfo"),
                         (subprocess, "Popen"), (os, "system"), (os, "posix_spawn")):
        monkeypatch.setattr(target, name, denied)
    assert main(["demo"]) == 0
    assert not calls and capsys.readouterr().out == RESULT


def test_dry_run(tmp_path, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("write or adapter")

    def snapshot():
        return [(f, f.read_bytes()) for f in tmp_path.rglob("*") if f.is_file()]

    monkeypatch.chdir(tmp_path)
    before = snapshot()
    for target in ("tempfile.TemporaryDirectory", "apply_harness.cli.Ledger",
                   "apply_harness.cli.Scheduler", "subprocess.Popen", "socket.socket"):
        monkeypatch.setattr(target, forbidden)
    assert main(["demo", "--dry-run"]) == 0
    assert capsys.readouterr().out == "mode=mock planned=3 dry_run=1\n"
    assert snapshot() == before


def test_demo_audit_events():
    probe = """
import sys
attempted = []
def deny(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.posix_spawn",
                         "os.system", "os.fork", "webbrowser.")):
        attempted.append(event)
        raise PermissionError()
sys.addaudithook(deny)
from apply_harness.cli import main
assert main(["demo", "--dry-run"]) == 0
assert main(["demo"]) == 0
assert not attempted
"""
    root = Path(__file__).resolve().parents[1]
    output = subprocess.check_output([sys.executable, "-S", "-B", "-c", probe], cwd=root, text=True)
    assert output.endswith(RESULT)


def test_stdlib_only():
    root = Path(__file__).resolve().parents[1]
    output = subprocess.check_output([sys.executable, "-S", "-B", "-m", "apply_harness", "demo"],
                                     cwd=root, env={"PATH": os.environ["PATH"]}, text=True)
    assert output == RESULT


def test_no_unattended_flag():
    with pytest.raises(SystemExit) as exc:
        main(["demo", "--auto-submit"])
    assert exc.value.code == 2
