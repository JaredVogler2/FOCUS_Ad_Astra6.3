"""Read-only analysis of synthetic 50-aircraft staged V2 frames. No admission or promotion."""

import json
import resource
import sys
from base64 import b64decode, b64encode
from hashlib import sha256
from pathlib import Path
from time import perf_counter, process_time

from focus.data.digest_window import DigestWindow

N = 1 << 22
width = 32
log = Path(sys.argv[2])
folder = Path(sys.argv[1])


class Cache:
    def __init__(self):
        self.occupied = bytearray(N)
        self.slots = bytearray(N * 32)

    def replace(self, idx, key):
        self.occupied[idx] = 1
        self.slots[idx * 32 : (idx + 1) * 32] = key

    def encode(self, data):
        slots = self.slots
        occupied = self.occupied
        packed = bytearray()
        hits = collisions = 0
        for i in range(0, len(data), 32):
            key = data[i : i + 32]
            idx = int.from_bytes(key[:3], "big") >> 2
            if occupied[idx]:
                if slots[idx * 32 : idx * 32 + 32] == key:
                    packed.extend((0x800000 | idx).to_bytes(3, "big"))
                    hits += 1
                    continue
                collisions += 1
            packed.append(0)
            packed.extend(key)
            self.replace(idx, key)
        return packed, hits, collisions


def emit(kind, **kwargs):
    print(
        json.dumps(
            dict(
                kind=kind,
                **kwargs,
                stats=stats,
                elapsed=round(perf_counter() - start, 3),
                rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            )
        ),
        flush=True,
    )


start = perf_counter()
stats = {"frames": 0, "logical": 0, "v2": 0, "v3": 0, "cpu_encode": 0.0, "cpu_check": 0.0}
enc = Cache()
dec = DigestWindow()
hashes = {v: sha256() for v in [2, 3]}


def add(v, data):
    hashes[v].update(data)
    stats["v" + str(v)] += len(data)


for v in hashes:
    add(v, b'{"codec":"focus-digest-%d","frames":[' % v)
rows = [json.loads(text) for text in log.read_text().splitlines() if text.endswith("}")]
tail = rows[-1]
assert tail["phase"] == "total"
for n, row in enumerate(r for r in rows if r["phase"] == "block"):
    data = (folder / f"{n:04d}.frame").read_bytes()
    prefix = b'{"dictionary":"'
    assert data.startswith(prefix)
    sep = data.index(b'","offset":', len(prefix))
    assert sep - len(prefix) == row["dictionary"]
    raw = b64decode(data[len(prefix) : sep], validate=True)
    assert len(raw) % 32 == 0
    began = process_time()
    packed, hits, collisions = enc.encode(raw)
    stats["cpu_encode"] += process_time() - began
    began = process_time()
    assert dec.unpack(packed, row["size"] // 65) == raw
    stats["cpu_check"] += process_time() - began
    if n:
        add(2, b",")
        add(3, b",")
    add(2, data)
    add(3, prefix)
    add(3, b64encode(packed))
    add(3, memoryview(data)[sep:])
    stats["logical"] += row["size"]
    stats["frames"] += 1
    assert stats["v2"] == row["stored"]
    emit("independent", number=n, digest=hashes[3].hexdigest())
    del raw, data, packed
assert stats["logical"] == tail["logical"]
for v in hashes:
    add(
        v,
        b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":%d}'
        % (tail["logical"], tail["sha"].encode("ascii"), v),
    )
assert stats["v2"] == tail["wire"]
proof = json.loads(Path(sys.argv[3]).read_text())
assert proof["logical_sha256"] == tail["sha"]
for version, digest in hashes.items():
    assert proof[f"v{version}_bytes"] == stats[f"v{version}"]
    assert proof[f"v{version}_sha256"] == digest.hexdigest()
emit("verified_v3", wire_sha={v: hashes[v].hexdigest() for v in hashes}, logical_sha=tail["sha"])
