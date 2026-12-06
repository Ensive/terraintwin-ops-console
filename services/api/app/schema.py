import json
from pathlib import Path
from .contracts import event_adapter


def schema():
    doc = event_adapter.json_schema()
    for ref in doc["oneOf"]:
        model = doc["$defs"][ref["$ref"].split("/")[-1]]
        fields = {
            "cursor": {"type": "integer", "minimum": 1},
            "received_at": {"type": "string", "format": "date-time"},
            "backfilled": {"type": "boolean"},
        }
        model["properties"].update(fields)
        model["required"].extend(fields)
    doc["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "contracts/event.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(schema())
