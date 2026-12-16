from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

spec = spec_from_file_location("edison_schema", Path(__file__).resolve().parents[1] / "tools/edison_schema.py")
schema = module_from_spec(spec)
spec.loader.exec_module(schema)


def test_schema_only():
    result = schema.summarize({"bills": [
        {"data": [{"numeroBolletta": "PRIVATE-INVOICE", "importo": 123.45,
                   "PRIVATE-KEY": "PRIVATE-VALUE", "token": "PRIVATE-TOKEN",
                   "pagato": True}]}
    ]})
    assert result["bills"]["fields"]["$.data[].numerobolletta"] == {"string": 1}
    assert result["bills"]["fields"]["$.data[].importo"] == {"number": 1}
    assert result["bills"]["fields"]["$.data[].<other-key>"] == {"string": 2}
    assert result["bills"]["fields"]["$.data[].pagato"] == {"boolean": 1}
    serialized = json.dumps(result)
    assert "PRIVATE" not in serialized
    assert "123.45" not in serialized
    assert "token" not in serialized


def test_unknown_categories_and_depth():
    value = {}
    current = value
    for _ in range(20):
        current["data"] = {}
        current = current["data"]
    result = schema.summarize({"private-account": [{}], "contracts": [value]})
    assert set(result) == {"contracts"}
    assert result["contracts"]["truncated"]
