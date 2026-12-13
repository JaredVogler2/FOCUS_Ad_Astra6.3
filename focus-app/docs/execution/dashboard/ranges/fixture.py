"""Deterministic synthetic SQLite data. Entirely separate from the application schema."""

from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from itertools import batched

from lab import CAUSES

START = date(2021, 1, 1)
DAYS = 1461
TEAMS = 32
JOBS = 375_000
DDL = """
CREATE TABLE state(revision INTEGER, first TEXT, last TEXT);
CREATE TABLE grants(subject TEXT, building TEXT, team TEXT,
   PRIMARY KEY(subject,building,team)) WITHOUT ROWID;
CREATE TABLE obligations(
   id INTEGER PRIMARY KEY, slot INTEGER NOT NULL, day TEXT NOT NULL, shift INTEGER NOT NULL,
   building TEXT NOT NULL, team TEXT NOT NULL, position INTEGER NOT NULL, policy TEXT NOT NULL,
   frozen INTEGER NOT NULL CHECK(frozen>=0), added INTEGER NOT NULL CHECK(added>=0)
);
CREATE TABLE inventory(
   id INTEGER NOT NULL, job INTEGER NOT NULL, line INTEGER NOT NULL,
   soi TEXT NOT NULL, minutes INTEGER NOT NULL, added INTEGER NOT NULL,
   PRIMARY KEY(id,job)
) WITHOUT ROWID;
CREATE TABLE summary(
   id INTEGER NOT NULL, revision INTEGER NOT NULL,
   verified INTEGER NOT NULL, unknown INTEGER NOT NULL, pending INTEGER NOT NULL,
   unresolved INTEGER NOT NULL, parts_or_kit INTEGER, predecessor INTEGER, inspection INTEGER,
   tooling INTEGER, rework_tag INTEGER, no_reason INTEGER,
   PRIMARY KEY(id,revision)
) WITHOUT ROWID;
CREATE TABLE outcomes(
   id INTEGER NOT NULL, revision INTEGER NOT NULL, job INTEGER NOT NULL, line INTEGER NOT NULL,
   soi TEXT NOT NULL, minutes INTEGER NOT NULL, status TEXT NOT NULL, cause TEXT,
   PRIMARY KEY(id,revision,job)
) WITHOUT ROWID;
"""
INDEXES = """
CREATE INDEX building_day ON obligations(building,day,id);
CREATE INDEX team_day ON obligations(building,team,day,id);
CREATE INDEX position_day ON obligations(building,position,day,id);
ANALYZE;
"""


def generate(days=DAYS, teams=TEAMS, jobs=JOBS):
    """Each task is assigned to exactly one team, shift and position, including additions."""
    slots = days * teams * 3
    if jobs < slots or jobs > JOBS or days > DAYS or not 1 <= teams <= TEAMS:
        raise ValueError("INVALID_FIXTURE")
    for slot in range(slots):
        d, within = divmod(slot, teams * 3)
        team, sh = divmod(within, 3)
        shift = sh + 1
        day = (START + timedelta(days=d)).isoformat()
        # Team 20 moved at the beginning of 2024. Membership is copied onto each slice.
        building = "A" if team < 24 and not (team == 20 and day >= "2024-01-01") else "B"
        policy = "P1" if day < "2023-01-01" else "P2"
        ids = range(slot * jobs // slots, (slot + 1) * jobs // slots)
        split = slot % 9 == 0 and len(ids) > 1
        for segment in range(2 if split else 1):
            items = ids if not split else ids[:-1] if not segment else ids[-1:]
            position = -1 if slot % 719 == 13 else (team // 6 + segment) % 4
            identity = slot * 2 + segment + 1
            original, added = 0, 0
            units = []
            for job in items:
                line, local = divmod(job, 7500)
                line += 1301
                soi = f"B{local:04}" if local < 4500 else f"R{line}-{local - 4500:04}"
                minutes = (1 + (job * 37) % 24) * 5
                if job % 37 == 5:
                    added += minutes
                else:
                    original += minutes
                units.append((job, line, soi, minutes))
            obligation = (
                identity,
                slot,
                day,
                shift,
                building,
                f"T{team:02}",
                position,
                policy,
                original,
                added,
            )
            summaries = []
            details = []
            if identity % 487 != 0:
                for revision in (1, 2) if identity % 101 == 0 else (1,):
                    observed = Counter()
                    for job, line, soi, minutes in units:
                        if job % 1777 == 123:
                            status = "UNKNOWN"
                        elif d == days - 1 and shift == 3 and job % 3 == 0:
                            status = "PENDING"
                        elif (job % 7 == 2) != (revision == 2):
                            status = "MISSED"
                        else:
                            status = "VERIFIED"
                        reason = CAUSES[(job // 7) % len(CAUSES)] if status == "MISSED" else None
                        details.append((identity, revision, job, line, soi, minutes, status, reason))
                        if status in ("UNKNOWN", "PENDING"):
                            observed[status] += 1
                            observed["unresolved"] += minutes
                        else:
                            observed[reason or status] += minutes
                    summaries.append(
                        (
                            identity,
                            revision,
                            observed["VERIFIED"],
                            observed["UNKNOWN"],
                            observed["PENDING"],
                            observed["unresolved"],
                            *(observed[c] for c in CAUSES),
                        )
                    )
            yield (
                obligation,
                summaries,
                details,
                [(identity, *unit, int(unit[0] % 37 == 5)) for unit in units],
            )


def build(db, days=DAYS, teams=TEAMS, jobs=JOBS):
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(DDL)
    with db:
        db.execute(
            "INSERT INTO state VALUES(?,?,?)",
            (2, START.isoformat(), (START + timedelta(days=days - 1)).isoformat()),
        )
        grants = [("director-A", "A", f"T{i:02}") for i in range(24)]
        grants += [("director-B", "B", f"T{i:02}") for i in (20, *range(24, 32))]
        grants += [
            ("manager-A", "A", "T00"),
            ("manager-moved", "A", "T20"),
            ("manager-moved", "B", "T20"),
        ]
        db.executemany("INSERT INTO grants VALUES(?,?,?)", grants)
    for batch in batched(generate(days, teams, jobs), 1000):
        with db:
            db.executemany(
                "INSERT INTO obligations VALUES(?,?,?,?,?,?,?,?,?,?)", (o for o, _, _, _ in batch)
            )
            db.executemany(
                "INSERT INTO inventory VALUES(?,?,?,?,?,?)",
                (row for _, _, _, rows in batch for row in rows),
            )
            db.executemany(
                "INSERT INTO summary VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (row for _, rows, _, _ in batch for row in rows),
            )
            db.executemany(
                "INSERT INTO outcomes VALUES(?,?,?,?,?,?,?,?)",
                (row for _, _, rows, _ in batch for row in rows),
            )
    db.executescript(INDEXES)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
