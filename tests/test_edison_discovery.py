import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from edison_discovery import array_shapes


def test_invoice_candidate_never_exports_values():
    payload = {"private-wrapper": [
        {"numeroDocumento": "PRIVATE-ID", "importoBolletta": 42.12,
         "dataDocumento": "PRIVATE-DATE", "PRIVATE-KEY": "PRIVATE-VALUE",
         "token": "PRIVATE-TOKEN"}
    ]}
    shapes = array_shapes(payload)
    assert len(shapes) == 1
    shape = shapes[0]
    assert shape["invoice_candidate"]
    assert not shape["contract_candidate"]
    assert shape["fields"]["numerodocumento"] == ["string"]
    assert shape["fields"]["importobolletta"] == ["number"]
    serialized = json.dumps(shapes)
    assert "PRIVATE" not in serialized
    assert "42.12" not in serialized
    assert "private-wrapper" not in serialized
    assert "token" not in serialized


def test_contract_shape_not_invoice():
    shapes = array_shapes({"contratti": [
        {"codiceContratto": "id", "pod": "pod-value", "pdr": None, "stato": "A"}
    ]})
    assert shapes[0]["contract_candidate"]
    assert not shapes[0]["invoice_candidate"]


def test_status_only_and_nested_records():
    assert array_shapes({"esito": {"stato": 200}}) == []
    result = array_shapes({"result": {"bills": [
        {"amount": 12, "dueDate": "date"},
        {"amount": "12", "dueDate": None},
    ]}})
    assert result[0]["invoice_candidate"]
    assert result[0]["sampled_rows"] == 2
    assert result[0]["fields"]["amount"] == ["number", "string"]
