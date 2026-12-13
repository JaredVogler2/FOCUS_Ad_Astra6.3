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
ECON = "46fc14ade1ccefbe7ce65425edd0fc0d01b56e6bc74363e3913564cc51a201b9"
COMMITMENTS = "442f4d7122f4814baf92eeda6b4b73fb368fc4e7a89eda38c9fa6c99fd14f8fa"
VALIDATION = "d955fc9a6f483d950308cc1948c9f285329030986293ee741d1e20b97a5afc82"
PUBLICATION = "7c56e56bcb7d0cc2c26b90e9845afffe92e1e656d2848e8aca5415750d96eb01"
PIPELINE = "b11d3b5da7bf09f31c4c7c3139fdaeee64c4904c6e22b1ac965cc2f0b4b4792f"
REVIEW = ["--installer", "ci", "--confirm-manifest", MANIFEST]
PERFORMANCE = "26a216a229f8d90932ab3f538ff496fe89c0650b17cbad6f3b691005fe483fba"
GRIDIRON = "c42feb2b47bdc49ed47316e3dab21aaeca8c996213e0af955e53020dca2f5af4"
WEEK_EVENTS = "dacaedf531bd571f3f030b6f2000360008d1fddba3b71a8a263ceb9c9ed91fa7"
UPGRADES = {
    2: PATCH,
    3: TRAVEL,
    4: ECON,
    5: COMMITMENTS,
    6: VALIDATION,
    7: PUBLICATION,
    8: PIPELINE,
    9: PERFORMANCE,
    10: GRIDIRON,
    11: WEEK_EVENTS,
    12: "f18da0d5d6d1fb46d9efb81edfc205d1ddd197444fb43b95ca22c545b0ff208a",
}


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
        assert out["manifest_sha256"] == {f"v{v}": sha for v, sha in UPGRADES.items()}.get(
            label.split()[0], MANIFEST
        )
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
    history = [(1, MANIFEST, "ci")]
    for version, digest in UPGRADES.items():
        label = f"v{version}"
        select = ("--version", str(version))
        approved = (*select, "--installer", "ci", "--confirm-manifest", digest)
        invoke(
            label + " preview",
            "--plan",
            *select,
            "--catalog",
            "disposable",
            state="PENDING",
            changed=False,
        )
        invoke(
            label + " wrong approval",
            "--apply",
            *approved[:-1],
            MANIFEST,
            code="MANIFEST_NOT_CONFIRMED",
        )
        invoke(label + " install", "--apply", *approved, state="APPLIED", changed=True)
        invoke(label + " verify", "--verify", *select, state="APPLIED", changed=False)
        invoke(label + " auto verify", "--verify", state="APPLIED", changed=False)
        invoke(
            label + " auto preview", "--plan", "--catalog", "disposable", state="APPLIED", changed=False
        )
        invoke(label + " retry", "--apply", *approved, state="APPLIED", changed=False)
        history.append((version, digest, "ci"))
        with store.transaction() as cursor:
            cursor.execute(
                f"SELECT Version, ManifestSha, InstallerSubject FROM {ledger} ORDER BY Version"
            )
            assert cursor.fetchall() == history
            cursor.execute("SELECT COUNT_BIG(*) FROM " + store.resolve("focus.Policy"))
            assert cursor.fetchone() == (3,)
    print(
        json.dumps(
            {
                "manifest_sha256": MANIFEST,
                **{f"v{v}": sha for v, sha in UPGRADES.items()},
                "seeded": 3,
                "passed": True,
            }
        )
    )


if __name__ == "__main__":
    main()
