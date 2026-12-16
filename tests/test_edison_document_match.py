from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from edison_document_match import compare


def capture(numbers):
    return {"contracts": [{"contratti": [{"codiceContratto": "123"}, {"codiceContratto": "456"}]}],
            "bills": [{"request_contract_id": "123",
                       "bollette": [{"numeroBolletta": n} for n in numbers]},
                      {"request_contract_id": "456", "bollette": [{"numeroBolletta": "999"}]},
                      {"request_contract_id": "123",
                       "bollette": [{"numeroBolletta": "999", "codiceContratto": "456"}]}]}


@pytest.mark.parametrize("numbers,expected,distinct", [
    (["42", "42"], "exact", 1),
    (["0042"], "leading_zeros", 1),
    (["0042", "42"], "ambiguous", 2),
    (["43"], "not_found", 0),
])
def test_document_comparison(numbers, expected, distinct):
    result = compare(capture(numbers), "42", "123")
    assert result["comparison"] == expected
    assert result["distinct_matching_numbers"] == distinct
    assert result["identity_verified"] is False
    assert result["invoice_observations"] == len(numbers)


def test_document_comparison_does_not_cross_contracts():
    assert compare(capture([]), "999", "123")["comparison"] == "not_found"
    assert compare(capture([]), "999", "789")["state"] == "stopped"
