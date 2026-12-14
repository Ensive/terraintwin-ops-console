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


def test_client_address_rejects_lists_and_garbage():
    from app import guests

    assert guests.client_address(None) == ""
    assert guests.client_address("  203.0.113.10  ") == "203.0.113.10"
    assert guests.client_address("203.0.113.10, 198.51.100.4") == ""
    assert guests.client_address("not-an-ip") == ""
    assert guests.client_address("203.0.113.10\n203.0.113.11") == ""


def test_one_address_cannot_spend_another_request_budget(monkeypatch):
    from app import guests

    guests.reset_admission()
    monkeypatch.setattr(guests, "IP_HTTP_BURST", 1)
    monkeypatch.setattr(guests, "IP_HTTP_RATE", 0)
    monkeypatch.setattr(guests, "HTTP_BURST", 10)
    monkeypatch.setattr(guests, "_tokens", 10)
    assert guests.start_request("203.0.113.10")
    assert not guests.start_request("203.0.113.10")
    assert guests.start_request("203.0.113.11")
    guests.finish_request()
    guests.finish_request()
    guests.reset_admission()


def test_gateway_edge_budget_is_separate_from_the_simulator(monkeypatch):
    from app import guests

    guests.reset_admission()
    monkeypatch.setattr(guests, "EDGE_EXTERNAL_BURST", 1)
    monkeypatch.setattr(guests, "EDGE_EXTERNAL_RATE", 0)
    assert guests.start_edge("203.0.113.10")
    assert not guests.start_edge("203.0.113.10")
    assert guests.start_edge("203.0.113.11")
    assert guests.start_edge("")
    guests.reset_admission()


def test_request_address_state_stays_bounded_and_expires(monkeypatch):
    from app import guests

    clock = [1000.0]
    monkeypatch.setattr(guests, "monotonic", lambda: clock[0])
    monkeypatch.setattr(guests, "_BUCKET_LIMIT", 4)
    guests.reset_admission()
    try:
        for i in range(10):
            address = f"192.0.2.{i}"
            assert guests.start_request(address)
            guests.finish_request()
            assert guests.start_edge(address)
            assert len(guests._ip_http) <= 4 and len(guests._edge_external) <= 4
        clock[0] += 3600
        assert guests.start_request("192.0.2.100")
        guests.finish_request()
        assert guests.start_edge("192.0.2.100")
        assert list(guests._ip_http) == ["192.0.2.100"]
        assert list(guests._edge_external) == ["192.0.2.100"]
    finally:
        guests.reset_admission()


def test_team_settings_are_explicit(monkeypatch):
    from app import security

    monkeypatch.setattr(security, "MODE", "team")
    monkeypatch.setattr(security, "TEAM", True)
    monkeypatch.setattr(security, "TOKEN", "a" * 40)
    monkeypatch.setattr(security, "SECRET", "b" * 40)
    monkeypatch.setattr(security, "TEAM_KEY", "c" * 40)
    monkeypatch.setattr(security, "ORIGINS", {"https://team.example"})
    monkeypatch.delenv("TEAM_PROVIDER", raising=False)
    with pytest.raises(RuntimeError):
        security.validate_settings()
    monkeypatch.setenv("TEAM_PROVIDER", "postgres")
    security.validate_settings()
    monkeypatch.setattr(security, "TEAM_KEY", "")
    with pytest.raises(RuntimeError):
        security.validate_settings()
    monkeypatch.setattr(security, "TEAM_KEY", "c" * 40)
    monkeypatch.setattr(security, "ORIGINS", {"http://team.example"})
    with pytest.raises(RuntimeError):
        security.validate_settings()
