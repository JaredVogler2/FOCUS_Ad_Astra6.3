"""Private, append-only groups of completed synthetic timing measurements."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from focus.codec import canonical_bytes, content_sha256, strict_loads


class PairRecords:
    """An interrupted pair cannot contribute one arm to a later comparison.

    These user-owned records detect accidental changes. They carry no trust or
    authority outside this offline experiment.
    """

    def __init__(self, folder, report):
        if report.get("dirty") is not False or not report.get("commit"):
            raise ValueError("CLEAN_REFERENCE_REQUIRED")
        self.folder = Path(folder)
        self.folder.mkdir(mode=0o700, exist_ok=True, parents=True)
        self.key = content_sha256(report)
        self.next = 0
        manifest = self.folder / "study.json"
        if not manifest.exists():
            self._write(manifest, report)
        if manifest.read_bytes() != canonical_bytes(report):
            raise ValueError("CHANGED_EXPERIMENT")

    @staticmethod
    def _write(path, doc):
        with NamedTemporaryFile(dir=path.parent) as tmp:
            tmp.write(canonical_bytes(doc))
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(tmp.name, path)

    def read(self, index):
        if index != self.next:
            raise ValueError("OUT_OF_ORDER")
        path = self.folder / f"group-{index}.json"
        if not path.exists():
            if any(int(p.stem[6:]) > index for p in self.folder.glob("group-*.json")):
                raise ValueError("MISSING_GROUP")
            return None
        doc = strict_loads(path.read_bytes())
        key = content_sha256((self.key, index, doc["rows"]))
        if doc["digest"] != key:
            raise ValueError("CHANGED_GROUP")
        self.key = key
        self.next += 1
        return doc["rows"]

    def write(self, index, rows):
        if index != self.next or len(rows) != (2 if index else 3):
            raise ValueError("INCOMPLETE_GROUP")
        key = content_sha256((self.key, index, rows))
        self._write(self.folder / f"group-{index}.json", {"rows": rows, "digest": key})
        self.key = key
        self.next += 1
