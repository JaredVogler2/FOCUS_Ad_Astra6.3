"""Restricted 100k disposition benchmark, run after check_bulk on a disposable database.

Identical source rows and full readback in every run. Values reported as bound bytes
exclude SQL driver escapes, packet framing, encryption and SQL text.
"""

import argparse
import json

from .check_bulk import COUNT, trial


class Profile:
    """Measure deltas around the restricted writer on the same disposable session."""

    def __init__(self, mode):
        self.mode = mode

    def capture(self, cur, target):
        cur.execute("""
            SELECT cpu_time,logical_reads,reads,writes
            FROM sys.dm_exec_sessions WHERE session_id=@@SPID
        """)
        counters = dict(
            zip(("cpu_ms", "logical_reads", "reads", "writes"), cur.fetchone(), strict=True)
        )
        cur.execute("""
            SELECT COALESCE(SUM(t.database_transaction_log_bytes_used),0)
            FROM sys.dm_tran_database_transactions t
            JOIN sys.dm_tran_session_transactions s ON s.transaction_id=t.transaction_id
            WHERE s.session_id=@@SPID AND t.database_id=DB_ID()
        """)
        counters["log_bytes"] = cur.fetchone()[0]
        cur.execute(
            """
            SELECT index_id,leaf_insert_count,leaf_allocation_count,page_io_latch_wait_in_ms
            FROM sys.dm_db_index_operational_stats(DB_ID(),OBJECT_ID(%s),NULL,NULL)
        """,
            (target,),
        )
        for index, inserts, allocations, io in cur.fetchall():
            counters[f"index_{index}_leaf_inserts"] = inserts
            counters[f"index_{index}_leaf_allocations"] = allocations
            counters[f"index_{index}_io_latch_ms"] = io
        cur.execute("""
            SELECT wait_type,wait_time_ms FROM sys.dm_exec_session_wait_stats
            WHERE session_id=@@SPID AND wait_time_ms>0
        """)
        for label, ms in cur.fetchall():
            counters["wait_ms_" + label] = ms
        return counters

    def measure(self, cur, target, before):
        after = self.capture(cur, target)
        return {
            "mode": self.mode,
            "server_delta": {
                name: v - before.get(name, 0) for name, v in after.items() if v != before.get(name, 0)
            },
        }

    def wrap(self, cur, target, fields):
        if self.mode == "direct":
            return cur
        names = ",".join(c.quoted for c in fields)
        columns = ",".join(f"{c.quoted} {c.sql_type}" for c in fields)
        # Table variable is scoped to one batch. Its deferred compilation with
        # RECOMPILE lets SQL see the actual row count before final index maintenance.
        direct = f"INSERT INTO {target} ({names}) "
        suffix = "; SELECT @@ROWCOUNT;"
        order = " ORDER BY [PlanId],[JobId]" if self.mode == "typed_ordered" else ""

        class TypedBatch:
            def execute(self, sql, params=None):
                if params is None:
                    return cur.execute(sql)
                if not sql.startswith(direct) or not sql.endswith(suffix):
                    raise RuntimeError("Unexpected diagnostic insert")
                select = sql[len(direct) : -len(suffix)]
                statement = (
                    f"DECLARE @batch TABLE ({columns}); "
                    f"INSERT @batch ({names}) {select}; "
                    f"{direct} SELECT {names} FROM @batch{order} OPTION (RECOMPILE); "
                    "SELECT @@ROWCOUNT;"
                )
                return cur.execute(statement, params)

            def fetchone(self):
                return cur.fetchone()

        return TypedBatch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 6))
    parser.add_argument(
        "--profile", action="store_true", help="Measure SQL session counters and typed batches"
    )
    args = parser.parse_args()
    if args.profile:
        variants = [
            (False, False, Profile("direct")),
            (True, True, Profile("direct")),
            (True, True, Profile("typed")),
            (True, True, Profile("typed_ordered")),
        ]
    else:
        variants = [(False, False, None), (True, False, None), (True, True, None), (False, True, None)]
    reference = None
    for index in range(args.repeat):
        # Reverse the order on alternate passes to limit systematic warm-up effects.
        for shared, compressed, profile in variants[:: -1 if index % 2 else 1]:
            result = trial(10000, shared=shared, compressed=compressed, profile=profile)
            digest = result["ordered_job_ids_sha256"]
            if reference is None:
                reference = digest
            if digest != reference or result["verified"] != COUNT or result["after_rollback"] != 0:
                raise RuntimeError("Transfer integrity check failed")
            print(json.dumps({"pass_number": index + 1, **result}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
