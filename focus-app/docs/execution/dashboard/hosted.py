"""Build the standalone, synthetic design preview in a new, empty directory."""

import argparse
import hashlib
import json
from pathlib import Path

if __package__:
    from . import dated_data, trial_data
else:
    import dated_data
    import trial_data

FLEET = '<script type="application/json" id="fleet-data">'


def preview():
    source = dated_data.HTML.read_text(encoding="utf8")
    if source != dated_data.render(source) or source != trial_data.render(source):
        raise ValueError("STALE_FORECAST")
    prefix, rest = source.split(FLEET)
    raw, suffix = rest.split("</script>", 1)
    data = json.loads(raw)
    if "Synthetic preview" not in prefix or len(data["lines"]) != 50 or data["aircraft"] != 50:
        raise ValueError("EXPECTED_PREVIEW")
    carriers = {}
    for row in data["lines"]:
        identity = row["operator"], row["customer"]
        index = carriers.setdefault(identity, len(carriers) + 1)
        row["operator"], row["customer"] = f"Carrier {index:02}", f"C{index:02}"
    encoded = json.dumps(data, separators=(",", ":"))
    result = prefix + FLEET + encoded + "</script>" + suffix
    if "<" in encoded or any(name in result for name, _ in carriers):
        raise ValueError("UNSAFE_SAMPLE")
    return result.encode("utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    path = parser.parse_args().directory
    payload = preview()
    path.mkdir()
    (path / "index.html").write_bytes(payload)
    print(hashlib.sha256(payload).hexdigest())
