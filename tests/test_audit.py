import json
import pytest
from workbench.store import Store
from workbench.models import default_profile


def test_authenticated_chain_restarts_and_detects_changes(tmp_path):
    path=tmp_path/"audit.db"
    store=Store(path,default_profile("client"))
    for i in range(5):store.event("test",{"i":i})
    assert store.audit.verify()["valid"]
    before=store.audit.verify()["checkpoint"]
    store.close()
    store=Store(path,default_profile("client"))
    assert store.audit.verify()["checkpoint"]==before
    store.db.execute("UPDATE events SET document='{}' WHERE id=3")
    assert not store.audit.verify()["valid"]
    store.close()
    with pytest.raises(RuntimeError,match="integrity"):
        Store(path,default_profile("client"))


def test_tail_and_checkpoint_tampering():
    store=Store(":memory:",default_profile("client"))
    store.event("one",{})
    store.db.execute("DELETE FROM events")
    assert store.audit.verify()["reason"]=="tail_missing_or_changed"
    store.db.execute("UPDATE audit_checkpoint SET document='{}'")
    assert store.audit.verify()["reason"]=="checkpoint_invalid"
    store.close()


def test_pruned_history_anchor_remains_verifiable(monkeypatch):
    monkeypatch.setattr("workbench.store.EVENT_LIMIT",3)
    store=Store(":memory:",default_profile("client"))
    for i in range(10):store.event("test",{"i":i})
    result=store.audit.verify()
    assert result["valid"] and result["checked"]==3
    assert result["checkpoint"]["anchor_id"]==7
    store.close()
