import os
from pathlib import Path
from stat import S_IMODE

import pytest

from apply_harness.ledger import Ledger, UnsafeStore, read_private, write_private
from apply_harness.policy import plan
from apply_harness.types import Job

JOB = Job("Example A", "Role", "https://jobs.example.com/positions/demo-a")


@pytest.mark.parametrize("mask", [0o022, 0o077])
def test_modes_and_no_overwrite(tmp_path, mask):
    old = os.umask(mask)
    try:
        root = tmp_path / "state"
        ledger = Ledger(root)
        assert ledger.read()["version"] == 0
        write_private(root, "sample", b"a")
        with pytest.raises(FileExistsError):
            write_private(root, "sample", b"b")
        assert read_private(root, "sample") == b"a"
        assert S_IMODE(root.stat().st_mode) == 0o700
        for file in root.iterdir():
            assert S_IMODE(file.stat().st_mode) == 0o600
    finally:
        os.umask(old)


@pytest.mark.parametrize("damage", ["corrupt", "missing", "linked", "symlink", "mode", "version"])
def test_fail_closed(tmp_path, damage):
    root = tmp_path / "store"
    ledger = Ledger(root)
    file = root / "ledger.json"
    if damage == "corrupt":
        file.write_text("{}")
    if damage == "missing":
        file.unlink()
    if damage == "linked":
        os.link(file, root / "other")
    if damage == "symlink":
        file.rename(root / "real")
        file.symlink_to("real")
    if damage == "mode":
        file.chmod(0o644)
    if damage == "version":
        file.write_text(file.read_text().replace('"schema":1', '"schema":2'))
    with pytest.raises(UnsafeStore):
        ledger.read()
    with pytest.raises(UnsafeStore):
        Ledger(root)


def test_reject_paths(tmp_path):
    root = tmp_path / "root"
    Ledger(root)
    for name in ("..", ".", "../x", str(root)):
        with pytest.raises(UnsafeStore):
            write_private(root, name, b"bad")
    link = tmp_path / "link"
    link.symlink_to(root)
    with pytest.raises(UnsafeStore):
        Ledger(link)
    root.chmod(0o755)
    with pytest.raises(UnsafeStore):
        Ledger(root)


def test_compare_and_swap(tmp_path):
    ledger = Ledger(tmp_path / "store")
    jobs = [JOB]
    stale = plan(ledger.read(), jobs, 1)
    assert ledger.claim(stale, [], 1) is None
    assert ledger.claim(stale, jobs, 1)
    assert ledger.claim(stale, jobs, 1) is None
    assert ledger.read()["version"] == 1
    assert len(ledger.read()["attempts"]) == 1


def test_no_reset_on_missing_lock(tmp_path):
    root = tmp_path / "root"
    Ledger(root)
    (root / "ledger.lock").unlink()
    with pytest.raises(UnsafeStore):
        Ledger(root)
