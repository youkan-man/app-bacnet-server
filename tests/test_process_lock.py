"""State ownership must remain enforced in Windows standalone builds."""
import subprocess
import sys

import pytest
from workbench.process_lock import acquire_process_lock
from workbench.models import default_profile
from workbench.store import Store


def test_lock_exclusive_and_released(tmp_path):
    path = tmp_path / "state 日本語.lock"
    with acquire_process_lock(path):
        with pytest.raises(RuntimeError, match="Only one Workbench"):
            acquire_process_lock(path)
        with acquire_process_lock(tmp_path / "another.lock"):
            pass
    with acquire_process_lock(path):
        pass


def test_other_process_cannot_share_state(tmp_path):
    path = tmp_path / "state.lock"
    code = "from pathlib import Path; from workbench.process_lock import acquire_process_lock; acquire_process_lock(Path(__import__('sys').argv[1])).close()"
    with acquire_process_lock(path):
        result = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True, text=True, timeout=20)
        assert result.returncode != 0
        assert "Only one Workbench" in result.stderr
    result = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_store_reopen_and_failed_initialization_release(tmp_path):
    path = tmp_path / "state 日本語.sqlite3"
    store = Store(path, default_profile("client"))
    with pytest.raises(RuntimeError, match="Only one Workbench"):
        Store(path, default_profile("client"))
    store.close()
    Store(path, default_profile("client")).close()
    invalid = tmp_path / "bad.sqlite3"
    invalid.write_text("not a database", encoding="utf-8")
    with pytest.raises(Exception):
        Store(invalid, default_profile("client"))
    with acquire_process_lock(invalid.with_suffix(".lock")):
        pass
