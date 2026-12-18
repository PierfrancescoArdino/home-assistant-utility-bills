"""Print only billing routing metadata from an existing sanitized HAR."""
import json
from pathlib import Path
import sys

if __package__:
    from .aqp_sync import METHODS, operations
else:
    from aqp_sync import METHODS, operations


def mapping(entries):
    found = {}
    for info, body in operations(entries):
        if not body or info["http"] != 200 or not info["endpoint_base_uguale"]:
            continue
        key = body["method"]
        value = (body["classname"], body["params"]["accountId"] if key == METHODS[0] else None)
        if key in found and value != found[key]:
            raise ValueError("Mixed accounts or operations")
        found[key] = value
    return dict(accounts=found[METHODS[0]][1], classes={k: found[k][0] for k in METHODS})


if __name__ == "__main__":
    try:
        data = json.loads(Path(sys.argv[1]).expanduser().read_bytes())
        print(json.dumps(mapping(data["log"]["entries"]), separators=(",", ":")))
    except Exception:
        sys.exit("HAR incompleto o ambiguo. Usa una sola utenza e le tre operazioni di fatturazione.")
