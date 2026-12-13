"""Build a local temporary copy of the verified synthetic 50-aircraft V3 frame envelope."""

import json
import resource
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
from time import monotonic

from focus.data import dense_snapshot as d
from focus.data.digest_window import DigestWindow

root = Path("/tmp/measure30/50")
out = Path("/tmp/ownerV350.wire")
tmp = out.with_suffix(".partial")
start = monotonic()
checked = json.loads(Path("evidence/30/snapshot50/checked.json").read_text())
assert checked["synthetic"] and checked["verified"] and checked["fits"]
encoder = DigestWindow()
assert not out.exists()
v2 = sha256(d.START)
v3 = sha256()
offset = 0
with tmp.open("xb") as wire:

    def add(part):
        v3.update(part)
        wire.write(part)

    add(d.SHARED_START)
    for n in range(checked["frames"]):
        frame = (root / f"{n:04d}.frame").read_bytes()
        f = d._FRAME.fullmatch(frame)
        assert f and int(f[2]) == offset == n * d._BLOCK
        if n:
            v2.update(b",")
            add(b",")
        v2.update(frame)
        add(frame[: f.start(1)])
        add(b64encode(encoder.pack(d._binary(f[1]))))
        add(memoryview(frame)[f.end(1) :])
        offset += int(f[4])
        del frame, f
        if n % 5 == 0:
            print(
                json.dumps(
                    {
                        "frames": n + 1,
                        "logical": offset,
                        "stored": wire.tell(),
                        "elapsed": round(monotonic() - start, 3),
                    }
                ),
                flush=True,
            )
    assert offset == checked["logical_bytes"]
    for ver in (2, 3):
        tail = b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":%d}' % (
            offset,
            checked["logical_sha256"].encode(),
            ver,
        )
        if ver == 2:
            v2.update(tail)
        else:
            add(tail)
    assert v2.hexdigest() == checked["v2_sha256"]
    assert v3.hexdigest() == checked["v3_sha256"]
    assert wire.tell() == checked["v3_bytes"] <= d._LIMIT
# Independent raw logical SHA verification follows in typed50.py via d.document/blocks.
with tmp.open("rb") as f:
    check = sha256()
    while data := f.read(1 << 20):
        check.update(data)
    assert check.hexdigest() == checked["v3_sha256"]
tmp.rename(out)
print(
    json.dumps(
        {
            "verified_wire": True,
            "v2_sha256": v2.hexdigest(),
            "v3_sha256": v3.hexdigest(),
            "bytes": out.stat().st_size,
            "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "elapsed": round(monotonic() - start, 3),
        }
    ),
    flush=True,
)
