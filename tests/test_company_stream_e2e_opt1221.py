"""Company events persist through the durable run event log without touching the response."""
from types import SimpleNamespace

from agent.company import delegate, events
from server.stream_runs import (
    StreamRunStore, EVENT_ITEM, EVENT_PLAN, EVENT_ARTIFACT,
)


def test_delegate_events_persist_in_stream_run_log(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_COMPANY", "on")
    store = StreamRunStore(db_path=tmp_path / "stream.db")
    try:
        stream_id, created = store.start_run("u1", "client-company-1", {"message": "去北京的路线"})
        assert created
        response = SimpleNamespace(
            message="ok",
            tool_result={"routes": [{"mode": "bus"}]},
            trace=[{"step": "travel.plan", "label": "路线核验", "status": "done"}],
            personalization_info={},
        )
        with events.emitter(lambda kind, payload: store.append_event(stream_id, kind, payload)):
            out = delegate.run_department(
                "travel", lambda *a, **k: response, None,
                ("u1", "去北京的路线", "c1"), {},
            )
        assert out is response
        payloads = store.events_since(stream_id)
        kinds = [event["type"] for event in payloads]
        assert EVENT_ITEM in kinds
        assert EVENT_PLAN not in kinds and EVENT_ARTIFACT not in kinds
        assert [event["seq"] for event in payloads] == list(range(1, len(payloads) + 1))
        roles = [event["data"].get("role") for event in payloads if event["type"] == EVENT_ITEM]
        assert "lead" in roles and "routes" in roles
    finally:
        store.close()
