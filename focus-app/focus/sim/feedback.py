"""Apply simulated shop-floor evidence at its business time, visible at the next eligible cut."""

from collections import defaultdict
from datetime import date, timedelta

from focus.sim.traits import stream
from focus.timebase import from_minute


def _soi(job):
    return {"LINE_NUMBER": job.line, "SHOP_ORDER_IDENTIFIER": job.native_id}


def finish(replica, job, start, end):
    """Physical completion includes every required QA operation before release."""
    instant = from_minute(end)
    key = _soi(job)
    row = replica.get("master_task_list", **key)
    row.update(
        SHOP_ORDER_STATUS="COMPLETE",
        ACT_START=replica.local(from_minute(start)),
        ACT_COMP=replica.local(instant),
    )
    replica.upsert(instant, "master_task_list", row)
    buyoff = replica.get("buyoff_plan", **key)
    replica.upsert(instant, "buyoff_plan", dict(buyoff, SHOP_ORDER_STATUS="COMPLETE"))
    if row["IS_REWORK"]:
        child = replica.get("neo_graph_rework", LINE_NUMBER=job.line, CHILD_SOI=job.native_id)
        if child:
            replica.upsert(instant, "neo_graph_rework", dict(child, CHILD_STATUS="COMPLETE"))


def inject_rework(replica, shift, instant, recipient, origin, minutes, evidence, phase):
    """Child ID is scoped to the recipient line, with an explicit root and classification."""
    row = replica.get("master_task_list", **_soi(recipient))
    parent = row["PARENT_SOI"] if row["IS_REWORK"] else recipient.native_id
    n = (
        replica.con.execute(
            "SELECT COUNT(*) FROM exec_defect WHERE kind='REWORK_INJECTION'"
        ).fetchone()[0]
        + 1
    )
    soi = f"SIM-{recipient.line}-{n:08d}"
    line = recipient.line
    team = row["TEAM"]
    replica.con.execute(
        "INSERT INTO exec_defect VALUES (?,?,?,?,?,?,?)",
        (team, shift.id, phase, "REWORK_INJECTION", origin, minutes, evidence),
    )
    replica.upsert(
        instant,
        "master_task_list",
        dict(
            row,
            SHOP_ORDER_IDENTIFIER=soi,
            SHOP_ORDER_DESCRIPTION="Simulated quality rework",
            RECORD_KEY=1_000_000_000 + n,
            IS_REWORK=True,
            PARENT_SOI=parent,
            SHOP_ORDER_STATUS="AVAILABLE",
            ACT_START=None,
            ACT_COMP=None,
        ),
    )
    base = replica.fixture.base
    replica.upsert(
        instant,
        "neo_graph_rework",
        dict(
            base["neo_graph_rework"][0],
            LINE_NUMBER=line,
            PARENT_SOI=parent,
            CHILD_SOI=soi,
            CHILD_STATUS="AVAILABLE",
        ),
    )
    replica.upsert(
        instant,
        "rework_classification",
        {
            "LINE_NUMBER": line,
            "CHILD_SOI": soi,
            "ROOT_SOI": parent,
            "REWORK_CLASS": "NC",
            "DEFECT_ORIGIN_TEAM": origin,
            "EVIDENCE_REF": evidence,
        },
    )
    replica.upsert(
        instant,
        "buyoff_plan",
        dict(
            base["buyoff_plan"][0],
            LINE_NUMBER=line,
            SHOP_ORDER_IDENTIFIER=soi,
            SHOP_ORDER_STATUS="AVAILABLE",
            IN_PROCESS_QUALITY_INSP=0,
            FINAL_QUALITY_INSP=0,
        ),
    )
    replica.upsert(
        instant,
        "flow_budget",
        dict(
            base["flow_budget"][0],
            LINE_NUMBER=line,
            JOB_NUMBER=soi,
            TOTAL_MECHANICS=2,
            CRITICAL_FLOW_MINUTES=(minutes + 1) // 2,
            TOTAL_LABOR_MINUTES=minutes,
            DURATION_SOURCE="SYNTHETIC_FLEET",
        ),
    )
    replica.upsert(
        instant,
        "soi_cert_requirements",
        dict(base["soi_cert_requirements"][0], LINE_NUMBER=line, SOI_ID=soi, CERT_CODE="A"),
    )


def _event(replica, shift, row, kind):
    replica.con.execute(
        "INSERT INTO exec_supply VALUES (?,?,?,?,?,?)",
        (shift.id, row["LINE_NUMBER"], row["USED_ON"], row["ITEM_NUMBER"], kind, row["ETRAC_ECD"]),
    )


def supply(replica, shift, seed, floor):
    """Dated arrivals move out of the active shortage feed. Shared parts use a single draw."""
    when = from_minute(shift.start)
    day = shift.start_date
    short = {}
    for row in replica.rows("etracs_active"):
        key = row["LINE_NUMBER"], row["USED_ON"]
        item = row["ITEM_NUMBER"]
        eta = row["ETRAC_ECD"]
        if eta is None:
            if stream(seed, "dating", item, shift.id).random() < floor.dating:
                row["ETRAC_ECD"] = (day + timedelta(days=1)).isoformat()
                _event(replica, shift, row, "DATED")
                replica.upsert(when, "etracs_active", row)
        elif date.fromisoformat(eta) <= day:
            if stream(seed, "slip", item, shift.id).random() < floor.part_slip:
                delay = stream(seed, "slip_days", item, shift.id).randint(1, 3)
                row["ETRAC_ECD"] = (day + timedelta(days=delay)).isoformat()
                unannounced = (
                    stream(seed, "unannounced", item, shift.id).random() < floor.unannounced_slip
                )
                _event(replica, shift, row, "UNANNOUNCED_SLIP" if unannounced else "SLIPPED")
                replica.upsert(when, "etracs_active", row)
            else:
                replica.remove(when, "etracs_active", row)
                _event(replica, shift, row, "ARRIVED")
                continue
        short[key] = item
    lines = {
        line
        for line in replica.fixture.aircraft
        if stream(seed, "new_undated", line, shift.id).random() < floor.new_undated
    }
    if lines:
        candidates = defaultdict(list)
        for job in replica.rows("master_task_list"):
            line = job["LINE_NUMBER"]
            if (
                line in lines
                and job["SHOP_ORDER_STATUS"] != "COMPLETE"
                and (line, job["SHOP_ORDER_IDENTIFIER"]) not in short
            ):
                candidates[line].append(job)
        n = replica.con.execute("SELECT COUNT(*) FROM exec_supply WHERE kind='NEW_UNDATED'").fetchone()[
            0
        ]
        for line, options in sorted(candidates.items()):
            job = stream(seed, "shortage_job", line, shift.id).choice(options)
            n += 1
            soi = job["SHOP_ORDER_IDENTIFIER"]
            item = f"SIM-KIT-{line}-{n}"
            row = dict(
                replica.fixture.base["etracs_active"][0],
                RECORD_ID=1_000_000_000 + n,
                LINE_NUMBER=line,
                MINOR_MODEL_IDENT=job["MINOR_MODEL_IDENT"],
                USED_ON=soi,
                TEAM=job["TEAM"],
                ITEM_NUMBER=item,
                ETRAC_ECD=None,
                REASON_CODE="LATE_KIT",
            )
            _event(replica, shift, row, "NEW_UNDATED")
            replica.upsert(when, "etracs_active", row)
            short[line, soi] = item
    return short


def attendance(replica, shift, seed, floor):
    """Late absence is never known to the plan just published."""
    unplanned = set()
    absent = defaultdict(int)
    for row in replica.roster:
        if row["SHIFT_NUMBER"] != shift.number:
            continue
        person = row["PERSON_KEY"]
        leave = person in replica.leave
        if not leave and stream(seed, "absence", person, shift.id).random() < floor.late_absence:
            unplanned.add(person)
        present = not leave and person not in unplanned
        if not present:
            absent[row["TEAM"]] += 1
        instant = from_minute(shift.start)
        replica.upsert(
            instant,
            "attendance_shift",
            {
                "BEMS_ID": person,
                "HOURS": None,
                "LOAD_TIMESTAMP": replica.local(instant),
                "PRESENT": present,
                "PRODUCTION_DAY": shift.start_date.isoformat(),
                "SHIFT_NUMBER": shift.number,
                "SOURCE": "DEMO",
            },
        )
    return unplanned, absent
