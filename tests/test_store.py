import pytest
from workbench.models import default_profile
from workbench.store import Store
from workbench.errors import WorkbenchError


def test_revision_conflict_is_atomic(tmp_path):
    store = Store(tmp_path/"test.db", default_profile("server"))
    revision, profile = store.profile()
    profile.device.name = "Updated"
    assert store.save_profile(profile, revision) == 2
    with pytest.raises(WorkbenchError) as failure:
        store.save_profile(profile, revision)
    assert failure.value.code == "revision_conflict"
    assert store.profile()[0] == 2
    assert len(store.events()) == 1
    store.close()
    reopened = Store(tmp_path/"test.db", default_profile("server"))
    assert reopened.profile()[1].device.name == "Updated"
    reopened.close()


def test_process_lock(tmp_path):
    path = tmp_path/"same.db"
    first = Store(path, default_profile("client"))
    with pytest.raises(RuntimeError):
        Store(path, default_profile("client"))
    first.close()


def test_history_bounded():
    store = Store(":memory:", default_profile("client"))
    for i in range(10005):
        store.event("test", {"i":i})
    assert store.db.execute("SELECT count(*) FROM events").fetchone()[0] == 10000
    assert store.events()[0]["id"] == 6
    store.close()
