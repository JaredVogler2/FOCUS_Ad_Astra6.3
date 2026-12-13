"""Losslessly encode an already verified canonical snapshot as typed streams.
Standalone bounded sizing experiment, never an app reader or entry point.
"""

import gzip
import json
import re
import struct
import sys
from array import array
from base64 import b64decode, b64encode
from collections import Counter
from hashlib import sha256
from mmap import ACCESS_READ, mmap
from resource import RLIMIT_AS, RUSAGE_SELF, getrusage, setrlimit
from time import perf_counter_ns, process_time_ns

from .source import HERE, INPUT

VERSION = "experiment-2"
BOUND = 536870912
# Match a punctuation / static field-name sequence and one scalar. Preserve
# *every* byte, including UTF-8 escapes. Nonstatic keys are themselves data.
ITEM = re.compile(
    rb'((?:[{}\[\],:]++|"[a-zA-Z_][a-zA-Z_0-9]{0,47}":)*+)("[^"\\]*+(?:\\.[^"\\]*+)*+"|-?[0-9]++|true|false|null)'
)
TAIL = re.compile(rb"[{}\[\],:]*")
DIGEST = re.compile(rb'"((?:[A-Z0-9]{1,12}-)?)([a-f0-9]{64})"')
NAMES = "BHI"
BAND = (256, 65536, 2**32)
LIMITS = {
    "dict": 250000,
    "items": 5000000,
    "columns": 2048,
    "wire": 33554432,
    "raw": 167772160,
    "block": 524288,
}


def check(condition, label):
    if not condition:
        raise ValueError(label)


def canonical(body):
    return json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return sha256(data).hexdigest()


def scan(raw):
    check(0 < len(raw) <= LIMITS["raw"], "source")
    field_ids = {}
    fields = []
    columns = []
    values = {}
    geometry = array("I")
    pos = 0
    scan_item = ITEM.scanner(raw).match
    while match := scan_item():
        field, value = match.groups()
        i = field_ids.setdefault(field, len(fields))
        if i == len(fields):
            fields.append(field)
            columns.append(array("I"))
        geometry.append(i)
        columns[i].append(values.setdefault(value, len(values)))
        pos = match.end()
    tail = raw[pos:]
    check(TAIL.fullmatch(tail) is not None, "unsupported atom")
    check(
        0 < len(values) <= LIMITS["dict"]
        and len(fields) <= LIMITS["columns"]
        and len(geometry) <= LIMITS["items"],
        "dictionary",
    )
    return values, fields, tail, geometry, columns


def dictionary(values):
    # Type 0 is a literal with unsigned 16-bit length. All other types carry
    # exactly 32 digest bytes and a one-byte reference to the namespace.
    types = {}
    kinds = Counter()
    data = bytearray()
    for v in values:
        if match := DIGEST.fullmatch(v):
            prefix = match[1].decode()
            t = types.setdefault(prefix, len(types) + 1)
            kinds[prefix] += 1
            data.append(t)
            data.extend(bytes.fromhex(match[2].decode()))
        else:
            data.extend(struct.pack("<BH", 0, len(v)))
            data.extend(v)
    return list(types), data, kinds


def little(code, values):
    a = array(code, values)
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


def width(n):
    return next(v for b, v in zip(BAND, NAMES) if n < b)


def chunks(raw, size):
    # Use one dictionary of non-overlapping tuples, with a zero-padded tail.
    blocks = {}
    slots = array("I")
    for i in range(0, len(raw), size):
        value = raw[i : i + size]
        slots.append(blocks.setdefault(value, len(blocks)))
    block = (b"".join(blocks)).ljust(len(blocks) * size, b"\0")
    code = width(len(blocks) - 1)
    return [size, len(blocks), code], block + little(code, slots)


def encode_series(values):
    n = len(values)
    check(n > 0, "empty")
    low = min(values)
    high = max(values)
    if high == low:
        return [n, "constant", low], b""
    best = None
    for method in ("index", "local"):
        symbols = b""
        if method == "index":
            code = width(high)
            raw = little(code, values)
        else:
            lookup = {}
            local = array("I", (lookup.setdefault(v, len(lookup)) for v in values))
            code = width(len(lookup) - 1)
            symbols = little("I", lookup)
            raw = little(code, local)
        desc = [n, method, code, len(symbols)]
        if not best or len(symbols) + len(raw) < len(best[1]):
            best = desc, symbols + raw
        if n >= 128:
            for k in (8, 24):
                metadata, packed = chunks(raw, k * struct.calcsize("<" + code))
                if len(symbols) + len(packed) < len(best[1]):
                    best = desc + metadata, symbols + packed
    return best


def pack(raw):
    values, fields, tail, grammar, columns = scan(raw)
    types, data, kinds = dictionary(values)
    dictionary_size = len(data)
    streams = []
    details = []
    for i, series in enumerate([grammar, *columns]):
        desc, body = encode_series(series)
        streams.append(desc)
        data.extend(body)
        details.append(
            {"prefix": fields[i - 1].decode() if i else None, "descriptor": desc, "bytes": len(body)}
        )
    header = {
        "source_bytes": len(raw),
        "source_sha256": digest(raw),
        "version": VERSION,
        "types": types,
        "dictionary_count": len(values),
        "dictionary_bytes": dictionary_size,
        "fields": [f.decode() for f in fields],
        "tail": tail.decode(),
        "streams": streams,
        "payload_sha256": digest(data),
    }
    document = canonical(dict(header, payload=b64encode(data).decode()))
    metrics = {
        "dictionary_count": len(values),
        "typed_digests": dict(kinds),
        "dictionary_bytes": dictionary_size,
        "prefixes": len(fields),
        "items": len(grammar),
        "grammar_bytes": details[0]["bytes"],
        "value_index_bytes": len(data) - dictionary_size - details[0]["bytes"],
        "binary_payload_bytes": len(data),
        "wire_bytes": len(document),
        "largest_columns": sorted(details, key=lambda v: -v["bytes"])[:20],
    }
    return document, metrics


class Reader:
    def __init__(self, data):
        self.data = memoryview(data)
        self.offset = 0

    def take(self, n):
        end = self.offset + n
        check(0 <= n and end <= len(self.data), "truncated")
        chunk = self.data[self.offset : end]
        self.offset = end
        return chunk

    def done(self):
        check(self.offset == len(self.data), "trailing")


def count(value, maximum, minimum=1):
    check(type(value) is int and minimum <= value <= maximum, "count")
    return value


def read_dictionary(reader, n, types):
    check(len(types) == len(set(types)) <= 255, "types")
    prefixes = []
    for t in types:
        check(re.fullmatch(r"(?:[A-Z0-9]{1,12}-)?", t), "type")
        prefixes.append(b'"' + t.encode())
    values = []
    for _ in range(n):
        tag = reader.take(1)[0]
        if tag == 0:
            size = int.from_bytes(reader.take(2), "little")
            value = bytes(reader.take(size))
            check(size and not DIGEST.fullmatch(value), "literal")
        else:
            check(tag <= len(types), "namespace")
            value = prefixes[tag - 1] + reader.take(32).hex().encode() + b'"'
        values.append(value)
    reader.done()
    check(len(set(values)) == n, "duplicate atom")
    return values


def size_of(code):
    check(code in tuple(NAMES), "code")
    return struct.calcsize("<" + code)


def untile(reader, code, n, extra):
    size = size_of(code) * n
    if not extra:
        return reader.take(size)
    block_size, k, index_code = extra
    check(block_size in (8 * size_of(code), 24 * size_of(code)), "block")
    length = (size + block_size - 1) // block_size
    count(k, length)
    tiles = reader.take(k * block_size)
    indices = numbers(index_code, reader.take(length * size_of(index_code)))
    check(max(indices) < k, "tile index")
    result = bytearray()
    for index in indices:
        start = index * block_size
        result.extend(tiles[start : start + block_size])
    check(not any(result[size:]), "padding")
    return memoryview(result)[:size]


def numbers(code, data):
    if sys.byteorder == "little":
        return memoryview(data).cast(code)
    result = array(code, data.tobytes())
    result.byteswap()
    return result


def read_series(reader, desc, limit):
    n, mode, *rest = desc
    count(n, LIMITS["items"])
    if mode == "constant":
        (value,) = rest
        return array("I", [count(value, limit - 1, 0)]) * n
    check(mode in ("index", "local"), "mode")
    code, symbol_bytes, *tiles = rest
    count(symbol_bytes, 4 * min(n, limit), 0)
    check(symbol_bytes % 4 == 0 and (mode == "local") == bool(symbol_bytes), "symbols")
    symbols = numbers("I", reader.take(symbol_bytes))
    if symbols:
        check(max(symbols) < limit and len(set(symbols)) == len(symbols), "local index")
    values = numbers(code, untile(reader, code, n, tiles))
    check(max(values) < (len(symbols) or limit), "index")
    return array("I", (symbols[i] for i in values)) if symbols else values


def unpack(document, source, expected_hash):
    """Read typed arrays, compare reconstructed bytes incrementally to the source."""
    check(len(document) <= LIMITS["wire"], "wire")
    header = json.loads(document)
    check(
        header.keys()
        == {
            "source_bytes",
            "source_sha256",
            "version",
            "types",
            "dictionary_count",
            "dictionary_bytes",
            "fields",
            "tail",
            "streams",
            "payload_sha256",
            "payload",
        }
        and canonical(header) == document,
        "header",
    )
    check(header["version"] == VERSION, "version")
    check(
        count(header["source_bytes"], LIMITS["raw"]) == len(source)
        and header["source_sha256"] == expected_hash,
        "source",
    )
    encoded = header.pop("payload")
    payload = b64decode(encoded, validate=True)
    check(
        b64encode(payload).decode() == encoded and digest(payload) == header["payload_sha256"],
        "payload",
    )
    del encoded
    reader = Reader(payload)
    words = read_dictionary(
        Reader(reader.take(count(header["dictionary_bytes"], len(payload)))),
        count(header["dictionary_count"], LIMITS["dict"]),
        header["types"],
    )
    fields = [field.encode() for field in header["fields"]]
    k = count(len(fields), LIMITS["columns"])
    check(len(set(fields)) == k and len(header["streams"]) == k + 1, "columns")
    order_desc, *series = header["streams"]
    order = read_series(reader, order_desc, k)
    lengths = Counter(order)
    check(len(lengths) == k, "unused fields")
    values = []
    for i, desc in enumerate(series):
        check(count(desc[0], LIMITS["items"]) == lengths[i], "length")
        values.append(iter(read_series(reader, desc, len(words))))
    reader.done()

    state = sha256()
    pos = 0
    output = bytearray()

    def consume():
        nonlocal pos
        end = pos + len(output)
        check(end <= len(source) and source[pos:end] == output, "different bytes")
        state.update(output)
        pos = end
        output.clear()

    for key in order:
        output.extend(fields[key])
        output.extend(words[next(values[key])])
        if len(output) >= LIMITS["block"]:
            consume()
    output.extend(header["tail"].encode())
    consume()
    check(pos == len(source) and state.hexdigest() == expected_hash, "round trip")
    return {"restored_bytes": pos, "restored_sha256": state.hexdigest()}


def checks():
    phase = "PHS-" + "1a" * 32
    edge = "EDG-" + "1a" * 32
    body = {
        phase: {
            "id": edge,
            "items": [
                {"n": -17, "v": False},
                {"n": 0, "v": None},
                {"n": -17, "v": True},
                {"n": 0, "v": '雪,\\"x'},
            ]
            * 500,
            "notes": ["", "a" * 1024, "{}[]", None, False, 0, "0"],
        }
    }
    raw = canonical(body)
    good, metrics = pack(raw)
    expected = digest(raw)
    unpack(good, raw, expected)
    check(metrics["typed_digests"] == {"PHS-": 1, "EDG-": 1}, "namespaces")
    cases = {}

    def reject(name, document, reason):
        try:
            unpack(document, raw, expected)
        except ValueError as exc:
            check(str(exc) == reason, "unexpected failure " + name + " " + str(exc))
            cases[name] = reason
        else:
            raise RuntimeError("accepted " + name)

    record = json.loads(good)
    reject("wrong_version", canonical(dict(record, version="other")), "version")
    reject("unknown_field", canonical(dict(record, extra=None)), "header")
    reject("duplicate_field", b'{"version":"x",' + good[1:], "header")
    reject("forged_scalar_count", canonical(dict(record, dictionary_count=True)), "count")
    reject("wrong_snapshot", canonical(dict(record, source_sha256="0" * 64)), "source")
    reject("altered_suffix", canonical(dict(record, tail="!")), "different bytes")
    corrupted = bytearray(b64decode(record["payload"]))
    corrupted[0] = 255
    reject(
        "unchecked_tamper", canonical(dict(record, payload=b64encode(corrupted).decode())), "payload"
    )

    def with_bytes(data):
        return canonical(dict(record, payload=b64encode(data).decode(), payload_sha256=digest(data)))

    reject("unknown_id_type", with_bytes(corrupted), "namespace")
    payload = b64decode(record["payload"])
    reject("truncated", with_bytes(payload[:-1]), "truncated")
    reject("trailing", with_bytes(payload + b"!"), "trailing")
    desc = record["streams"][0]
    desc[0] = LIMITS["items"] + 1
    reject("excess_items", canonical(record), "count")
    try:
        read_series(Reader(b"\x02"), [1, "index", "B", 0], 2)
    except ValueError as exc:
        check(str(exc) == "index", "index test")
        cases["out_of_bounds_index"] = str(exc)
    else:
        raise RuntimeError("accepted invalid index")
    return cases


def timed(fn, *args):
    wall = perf_counter_ns()
    cpu = process_time_ns()
    value = fn(*args)
    return value, {
        "wall_ns": perf_counter_ns() - wall,
        "cpu_ns": process_time_ns() - cpu,
        "peak_rss_kib_so_far": getrusage(RUSAGE_SELF).ru_maxrss,
    }


def main():
    setrlimit(RLIMIT_AS, (1_950_000_000, 1_950_000_000))
    metadata = json.loads((HERE / "source.json").read_text())
    timings = {}
    cases = checks()
    with INPUT.open("rb") as f, mmap(f.fileno(), 0, access=ACCESS_READ) as source:
        source_sha, timings["verify_source"] = timed(digest, source)
        check(metadata["raw_bytes"] == len(source) and metadata["raw_sha256"] == source_sha, "source")
        (doc, sizes), timings["encode"] = timed(pack, source)
        original_sha = digest(doc)
        restored, timings["decode_check"] = timed(unpack, doc, source, source_sha)
        compressed, timings["gzip6"] = timed(
            lambda data: len(gzip.compress(data, compresslevel=6, mtime=0)), doc
        )
        del doc
        (doc2, sizes2), timings["repeat_encode"] = timed(pack, source)
        check(digest(doc2) == original_sha and sizes == sizes2, "repeatability")
        restored2, timings["repeat_decode_check"] = timed(unpack, doc2, source, source_sha)
        check(restored2 == restored, "restoration")
    report = {
        "synthetic": True,
        "python": sys.version,
        "version": VERSION,
        "source_sha256": source_sha,
        "raw_bytes": metadata["raw_bytes"],
        "wire_sha256": original_sha,
        "repeat_wire_sha256": digest(doc2),
        "gzip6_bytes": compressed,
        "timings": timings,
        "rejected": cases,
        "sizing_only_50x_raw_wire_bytes": 50 * len(doc2),
        "single_payload_limit": BOUND,
        "experiment_limits": LIMITS,
        **sizes,
        **restored,
    }
    text = json.dumps(report, indent=2, sort_keys=True)
    (HERE / "result.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
