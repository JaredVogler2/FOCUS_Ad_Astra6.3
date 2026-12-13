"""Compare a fresh pymssql migration against the separately installed sqlcmd catalog."""

import json
import subprocess
import sys
from time import monotonic_ns
from unittest.mock import patch

from focus import migrations
from focus.config import load_settings
from focus.data.source_store import seed_policies
from focus.migrations import _installer

MANIFEST = "1e4136e76dc9f7c14b7649b3aed2754f6565a344bad31a741f8f9e842d20cd37"
PATCH = "86f35f7b8583ebd5e723c088b3c7a0530e59ba8339025c68a9ea6adc5365a754"
TRAVEL = "ffbf3de464d3d9f6e0b19e16184c82f6548fb0bfe5f15b1dead1794771066a39"
REVIEW = ["--installer", "ci", "--confirm-manifest", MANIFEST]


def invoke(label, *args, code=None, **fields):
    started = monotonic_ns()
    result = subprocess.run(
        [sys.executable, "-m", "focus.cli", "migrate", *args], capture_output=True, check=False
    )
    out = json.loads(result.stdout)
    if code is not None:
        assert result.returncode == 1 and out.get("code") == code, out
    else:
        assert result.returncode == 0 and out["status"] == "ok", out
        assert out["manifest_sha256"] == {"v2": PATCH, "v3": TRAVEL}.get(label.split()[0], MANIFEST)
    for key, val in fields.items():
        assert out[key] == val, key
    print(
        json.dumps(
            {
                "case": label,
                "result": code or "ok",
                "ms": (monotonic_ns() - started) // 1_000_000,
                **fields,
                "drift": out.get("drift", []),
            },
            sort_keys=True,
        ),
        flush=True,
    )


def main():
    cfg = load_settings()
    store = _installer(cfg)
    invoke("build", "--build", "--version", "1", "--name", "baseline", database_probed=False)
    invoke("preview", "--dry-run", "--catalog", "disposable", state="PENDING", changed=False)
    invoke("unconfirmed", "--apply", *REVIEW[:-1], "0" * 64, code="MANIFEST_NOT_CONFIRMED")
    invoke("empty", "--verify", code="MIGRATION_OBJECTS_MISSING")
    # Inject a crash just after all DDL batches, before the ledger write.
    # The next independent session must see an empty managed catalog.
    real_check = migrations.verify_catalog

    def interrupt(cursor, expected):
        real_check(cursor, expected)
        if expected["tables"]:
            raise InterruptedError("simulated disconnect before ledger")

    with patch.object(migrations, "verify_catalog", interrupt):
        try:
            migrations.apply(cfg, migrations.build_baseline(cfg.app_root), "ci", MANIFEST)
        except InterruptedError:
            pass
        else:
            raise AssertionError("failed apply unexpectedly committed")
    invoke("aborted install", "--dry-run", "--catalog", "disposable", state="PENDING", changed=False)
    invoke("install", "--apply", *REVIEW, changed=True, state="APPLIED")
    invoke("verify", "--verify", changed=False, state="APPLIED")
    invoke("retry", "--apply", *REVIEW, changed=False, state="APPLIED")
    ledger = store.resolve("focus.SchemaVersion")
    with store.transaction() as cursor:
        cursor.execute(f"SELECT Version, ManifestSha, InstallerSubject FROM {ledger}")
        assert cursor.fetchall() == [(1, MANIFEST, "ci")]
        cursor.execute(f"ALTER TABLE {ledger} ADD ProbeColumn int NULL")
    invoke("added column", "--verify", code="SCHEMA_DRIFT")
    invoke("drift blocks replay", "--apply", *REVIEW, code="SCHEMA_DRIFT")
    with store.transaction() as cursor:
        cursor.execute(f"ALTER TABLE {ledger} DROP COLUMN ProbeColumn")
    invoke("rollback", "--rollback", "1", *REVIEW, changed=True, state="PENDING")
    invoke("verify clean", "--dry-run", "--catalog", "disposable", state="PENDING", changed=False)
    invoke("reinstall", "--apply", *REVIEW, changed=True, state="APPLIED")
    ids = seed_policies(store, cfg.app_root)
    assert len(set(ids)) == 3 and seed_policies(store, cfg.app_root) == ids
    invoke("protect seeded data", "--rollback", "1", *REVIEW, code="ROLLBACK_NONEMPTY")
    invoke("still installed", "--verify", changed=False, state="APPLIED")
    with store.transaction() as cursor:
        cursor.execute("SELECT COUNT_BIG(*) FROM " + store.resolve("focus.Policy"))
        assert cursor.fetchone() == (3,)
    invoke("v3 missing predecessor", "--verify", "--version", "3", code="MIGRATION_OBJECTS_MISSING")
    version = ("--version", "2")
    approved = (*version, "--installer", "ci", "--confirm-manifest", PATCH)
    invoke("v2 preview", "--plan", *version, "--catalog", "disposable", state="PENDING", changed=False)
    invoke("v2 wrong approval", "--apply", *approved[:-1], MANIFEST, code="MANIFEST_NOT_CONFIRMED")
    invoke("v2 install", "--apply", *approved, state="APPLIED", changed=True)
    invoke("v2 verify", "--verify", *version, state="APPLIED", changed=False)
    invoke("v2 auto verify", "--verify", state="APPLIED", changed=False)
    invoke("v2 auto preview", "--plan", "--catalog", "disposable", state="APPLIED", changed=False)
    invoke("v2 retry", "--apply", *approved, state="APPLIED", changed=False)
    with store.transaction() as cursor:
        cursor.execute(f"SELECT Version, ManifestSha, InstallerSubject FROM {ledger} ORDER BY Version")
        assert cursor.fetchall() == [(1, MANIFEST, "ci"), (2, PATCH, "ci")]
        cursor.execute("SELECT COUNT_BIG(*) FROM " + store.resolve("focus.Policy"))
        assert cursor.fetchone() == (3,)
    version = ("--version", "3")
    approved = (*version, "--installer", "ci", "--confirm-manifest", TRAVEL)
    invoke("v3 preview", "--plan", *version, "--catalog", "disposable", state="PENDING", changed=False)
    invoke("v3 wrong approval", "--apply", *approved[:-1], MANIFEST, code="MANIFEST_NOT_CONFIRMED")
    invoke("v3 install", "--apply", *approved, state="APPLIED", changed=True)
    invoke("v3 verify", "--verify", *version, state="APPLIED", changed=False)
    invoke("v3 auto verify", "--verify", state="APPLIED", changed=False)
    invoke("v3 auto preview", "--plan", "--catalog", "disposable", state="APPLIED", changed=False)
    invoke("v3 retry", "--apply", *approved, state="APPLIED", changed=False)
    with store.transaction() as cursor:
        cursor.execute(f"SELECT Version, ManifestSha, InstallerSubject FROM {ledger} ORDER BY Version")
        assert cursor.fetchall() == [(1, MANIFEST, "ci"), (2, PATCH, "ci"), (3, TRAVEL, "ci")]
        cursor.execute("SELECT COUNT_BIG(*) FROM " + store.resolve("focus.Policy"))
        assert cursor.fetchone() == (3,)
    print(
        json.dumps(
            {"manifest_sha256": MANIFEST, "v2": PATCH, "v3": TRAVEL, "seeded": 3, "passed": True}
        )
    )


if __name__ == "__main__":
    main()
