import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

spec = spec_from_file_location("edison_models", Path(__file__).resolve().parents[1] / "tools/edison_models.py")
models = module_from_spec(spec)
sys.modules[spec.name] = models
spec.loader.exec_module(models)


def test_contract_observations():
    rows = [
        {"codiceContratto": "private-1", "pod": "private-pod", "pdr": None, "stato": "A"},
        {"codiceContratto": "private-2", "pod": None, "pdr": "private-pdr", "stato": "B"},
    ]
    result = models.extract_contracts({"contracts": [
        {"contratti": rows}, {"contratti": rows}, {"unrelated": rows}
    ]})
    assert result.summary() == {
        "contract_lists": 2, "contract_rows": 4, "unique_valid_contracts": 2,
        "commodities": {"electricity": 1, "gas": 1},
        "repeated_rows": 2, "invalid_rows": 0, "conflicting_contracts": 0,
    }
    assert "private" not in json.dumps(result.summary())


def test_missing_invalid_and_conflicting_rows():
    row = {"codiceContratto": "one", "pod": "a", "pdr": None, "stato": "A"}
    result = models.extract_contracts({"contracts": [
        {"contratti": [row, {"pod": "a"}, {"codiceContratto": "two", "pod": 123}]},
        {"contratti": [{**row, "stato": "B"}, row]},
    ]})
    assert result.invalid == 2
    assert result.conflicts == 1
    assert result.contracts == []


def test_unknown_commodity_not_guessed():
    result = models.extract_contracts({"contracts": [{"contratti": [
        {"codiceContratto": "one", "pod": None, "pdr": None},
        {"codiceContratto": "two", "pod": "a", "pdr": "b"},
    ]}]})
    assert result.summary()["commodities"] == {"unknown": 1, "mixed": 1}
