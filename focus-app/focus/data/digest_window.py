"""Exact, fixed-memory sharing of 32-byte values across ordered V3 frames.

Every slot has one presence byte and a full SHA-256 value. A prefix selects
storage only. An occupied slot is reused on a full match and replaced on a
collision. The reader must reject a second spelling of an existing reference.
"""

from focus.codec import CodecError

_SLOTS = 1 << 22
_WIDTH = 33
_MARK = 1 << 23


def _slot(key):
    return int.from_bytes(key[:3], "big") >> 2


def _require(valid):
    if not valid:
        raise CodecError("SNAPSHOT_REBUILD_MISMATCH")


class DigestWindow:
    """One window per encode or read operation. Never shared between cuts."""

    def __init__(self):
        self._cells = bytearray()

    def _literal(self, slot, key):
        if not self._cells:
            self._cells = bytearray(_WIDTH * _SLOTS)
        start = slot * _WIDTH
        if self._cells[start] and self._cells.startswith(key, start + 1):
            return False
        self._cells[start] = 1
        self._cells[start + 1 : start + _WIDTH] = key
        return True

    def pack(self, raw):
        _require(len(raw) % 32 == 0)
        result = bytearray()
        for pos in range(0, len(raw), 32):
            key = raw[pos : pos + 32]
            slot = _slot(key)
            if self._literal(slot, key):
                result.append(0)
                result.extend(key)
            else:
                result.extend((_MARK | slot).to_bytes(3, "big"))
        return bytes(result)

    def unpack(self, data, max_ids):
        pos = 0
        out = bytearray()
        while pos < len(data):
            _require(len(out) < max_ids * 32)
            if data[pos] == 0:
                _require(pos + _WIDTH <= len(data))
                key = data[pos + 1 : pos + _WIDTH]
                _require(self._literal(_slot(key), key))
                out.extend(key)
                pos += _WIDTH
            else:
                _require(pos + 3 <= len(data))
                slot = int.from_bytes(data[pos : pos + 3], "big") - _MARK
                _require(0 <= slot < _SLOTS and self._cells and self._cells[slot * _WIDTH])
                index = slot * _WIDTH
                out.extend(self._cells[index + 1 : index + _WIDTH])
                pos += 3
        return bytes(out)
