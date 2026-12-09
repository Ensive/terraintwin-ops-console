from pathlib import Path
import pytest
from pydantic import ValidationError
from app.contracts import event_adapter
from app.schema import schema


def test_published_contract_matches_current_validators():
    assert (Path(__file__).parents[1] / "contracts/event.json").read_text() == schema()


@pytest.mark.parametrize(
    "event",
    [
        dict(type="pose", payload={}),
        dict(type="diagnostic", payload={"message": "x", "unexpected": 7}),
        dict(type="link_state", captured_at="2025-01-01", payload={"connected": True}),
        dict(type="gap", payload={"start_ms": 2, "end_ms": 1, "lost_count": 3}),
        dict(type="unknown", payload={}),
    ],
)
def test_malformed_envelopes_fail(event):
    data = dict(
        schema_version=1,
        event_id="e",
        run_id="r",
        mission_id="m",
        source_epoch="s",
        source_sequence=1,
        source_id="edge",
        sim_time_ms=12,
        captured_at="2025-01-01T10:21:42Z",
    )
    with pytest.raises(ValidationError):
        event_adapter.validate_python({**data, **event})


def test_public_settings_fail_closed_and_admission_is_bounded(monkeypatch):
    from app import security, guests

    monkeypatch.setattr(security, "MODE", "public")
    monkeypatch.setattr(security, "PUBLIC", True)
    monkeypatch.setattr(security, "TOKEN", "a" * 40)
    monkeypatch.setattr(security, "SECRET", "b" * 40)
    for origins in (
        {"http://demo.example"},
        {"https://demo.example", "https://other.example"},
        {"https://*.example"},
        {"https://demo.example/path"},
    ):
        monkeypatch.setattr(security, "ORIGINS", origins)
        with pytest.raises(RuntimeError):
            security.validate_settings()
    monkeypatch.setattr(security, "ORIGINS", {"https://demo.example"})
    security.validate_settings()
    monkeypatch.setattr(security, "SECRET", "local-demo-session-key-change-on-deployment")
    with pytest.raises(RuntimeError):
        security.validate_settings()
    monkeypatch.setattr(guests, "MAX_HTTP_IN_FLIGHT", 1)
    monkeypatch.setattr(guests, "_tokens", 5)
    assert guests.start_request()
    assert not guests.start_request()
    guests.finish_request()
    assert guests.start_request()
    guests.finish_request()
    assert guests.open_stream("visitor") and guests.open_stream("visitor")
    assert not guests.open_stream("visitor")
    guests.close_stream("visitor")
    guests.close_stream("visitor")
    assert "visitor" not in guests._streams
