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
