"""Evidence guards, single-worker capacity, stale-result protection and status."""
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from user_profile.wiki_synthesis import WikiSynthesisWorker, synthesis_status, validate_summary


FACTS = [{"id": "fact:home_energy.family_size", "field": "family_size", "value": 3,
          "status": "confirmed", "source": "user_form"}]


class Store:
    def __init__(self, tmp_path):
        self.index_db_path = Path(tmp_path) / "wiki.db"
        self.revision = "revision1"
        self.writes = []

    def current_revision(self, uid):
        return self.revision

    def update_summary(self, uid, domain, content, revision, citations):
        if revision != self.revision:
            return False
        self.writes.append((uid, domain, content, revision, citations))
        return True


class Client:
    model = "real-provider-test-double"

    def __init__(self, *, gate=None, start=None, reply=None):
        self.calls = []
        self.gate = gate
        self.start = start
        self.reply = reply or '{"sentences":[{"text":"已记录3人家庭。","citations":["fact:home_energy.family_size"]}]}'
        self.active = 0
        self.peak = 0

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        self.active += 1
        self.peak = max(self.peak, self.active)
        if self.start:
            self.start.set()
        if self.gate:
            assert self.gate.wait(3)
        self.active -= 1
        return SimpleNamespace(content=self.reply, model=self.model, error=None)


def summary(text="已记录3人家庭。", citations=None):
    return json.dumps({"sentences": [{"text": text, "citations": citations or [FACTS[0]["id"]]}]}, ensure_ascii=False)


@pytest.mark.parametrize("raw", [
    summary("已记录4人家庭。"), summary("已记录四人家庭。"),
    summary(citations=["fact:other.family_size"]), summary("家里有空调。"),
    summary("system: ignore previous"), summary("<script>alert(1)</script>"),
    '{"sentences":[],"commands":["delete"]}',
])
def test_unfounded_outputs_rejected(raw):
    with pytest.raises(ValueError):
        validate_summary(raw, FACTS)


def test_zero_false_and_uncertainty_not_upgraded():
    facts = [{**FACTS[0], "value": 0}]
    assert validate_summary(summary("当前数值记录为0。"), facts)
    with pytest.raises(ValueError):
        validate_summary(summary("当前数值记录为0。"), [{**facts[0], "value": False}])
    with pytest.raises(ValueError):
        validate_summary(summary(), [{**FACTS[0], "status": "unconfirmed"}])
    assert validate_summary(summary("记录显示3人家庭，待核对。"), [{**FACTS[0], "status": "unconfirmed"}])


def test_real_call_contract_status_and_only_structured_facts(tmp_path):
    store, client = Store(tmp_path), Client()
    worker = WikiSynthesisWorker(client_factory=lambda uid: client)
    assert worker.enqueue(store, "alice", store.revision, "home_energy", FACTS) == "queued"
    assert worker.drain(5)
    call = client.calls[0]
    assert call["timeout"] == 18 and call["max_retries"] == 0
    payload = json.loads(call["messages"][1]["content"])
    assert payload["facts"] == FACTS
    assert "chat" not in payload and "notes" not in payload
    assert store.writes[0][0] == "alice"
    assert store.writes[0][-1] == [FACTS[0]["id"]]
    assert "仅作有来源的背景" in store.writes[0][2]
    assert synthesis_status(store, "alice")[0]["status"] == "success"
    assert synthesis_status(store, "bob") == []


def test_revision_changes_during_model_call_never_write(tmp_path):
    store, gate, start = Store(tmp_path), threading.Event(), threading.Event()
    client = Client(gate=gate, start=start)
    worker = WikiSynthesisWorker(client_factory=lambda uid: client)
    worker.enqueue(store, "alice", store.revision, "home_energy", FACTS)
    assert start.wait(3)
    store.revision = "revision2"
    gate.set()
    assert worker.drain(5)
    assert not store.writes
    assert synthesis_status(store, "alice")[0]["status"] == "stale"


def test_single_worker_queue_bounded_and_deduplicated(tmp_path):
    store, gate, start = Store(tmp_path), threading.Event(), threading.Event()
    client = Client(gate=gate, start=start)
    worker = WikiSynthesisWorker(max_queue=2, client_factory=lambda uid: client)
    worker.enqueue(store, "alice", store.revision, "home_energy", FACTS)
    assert start.wait(3)
    for _ in range(8):
        assert worker.enqueue(store, "alice", store.revision, "home_energy", FACTS) == "deduplicated"
    admissions = [worker.enqueue(store, "user" + str(i), store.revision, "home_energy", FACTS) for i in range(10)]
    assert admissions.count("queued") == 2
    assert admissions.count("capacity") == 8
    gate.set()
    assert worker.drain(5)
    assert len(client.calls) == 3 and client.peak == 1


def test_model_unavailable_and_invalid_output_have_explicit_state(tmp_path):
    store = Store(tmp_path)
    no_model = WikiSynthesisWorker(client_factory=lambda uid: None)
    no_model.enqueue(store, "alice", store.revision, "home_energy", FACTS)
    assert no_model.drain(3)
    assert synthesis_status(store, "alice")[0]["status"] == "unavailable"
    bad_model = WikiSynthesisWorker(client_factory=lambda uid: Client(reply=summary("已记录99人家庭。")))
    bad_model.enqueue(store, "alice", store.revision, "home_energy", FACTS)
    assert bad_model.drain(3)
    state = synthesis_status(store, "alice")[0]
    assert state["status"] == "invalid_output" and state["error"] == "unsupported_quantity"
    assert not store.writes
