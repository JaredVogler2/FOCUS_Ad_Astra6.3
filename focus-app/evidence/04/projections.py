"""SQL volume experiment only. No source admission, business decisions or scheduling.

Emit one aircraft at a time. These are already-shaped rows for exercising storage.
All choices below describe test data, never fallbacks for missing production facts.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from focus.data.payloads import encode_payload
from focus.ids import JobKey, PhaseKey, digest_id
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
# Historical evidence is bound to its archived policy, even after the planner advances.
EVIDENCE_ROOT = Path(__file__).resolve().parent
# Synthetic foreign keys from SQL smoke test 01. They never refer to a real cut.
RUN = "RUN-" + "1" * 64
POLICY = "POL-" + "a" * 64
START = datetime(2026, 10, 26, 10, tzinfo=UTC)
# See 14_SYNTHETIC_FIXTURES §8a. Extra phase links are included explicitly.
BASE = 4500
REWORK = 3000
OPEN_REWORK = REWORK * 30 // 100
TOTAL = BASE + REWORK
OPEN = BASE + OPEN_REWORK
PARTS = OPEN // 5
TEMPLATE = 22000
KEYS = {
    "Aircraft": "LineNumber",
    "Job": "JobId",
    "Phase": "PhaseId",
    "ReworkLink": "ChildJobId",
    "ReleaseMilestone": "MilestoneId",
    "PartShortage": "RecordId",
    "Edge": "EdgeId",
}


def _edge(snap, line, src, dst, pred, succ, basis, kind="FS"):
    template = basis == "SOURCE_PNET"
    raw = "FINISH <= START" if kind == "FS" else "START <= START"
    return {
        "SnapshotId": snap,
        "EdgeId": digest_id("EDG", (src, dst, kind, 0, basis)),
        "FromNodeId": src,
        "ToNodeId": dst,
        "FromJobId": pred,
        "ToJobId": succ,
        "LineNumber": line,
        "EdgeType": kind,
        "LagMinutes": 0,
        "IsHard": True,
        "Basis": basis,
        "RawRelationshipType": raw if template else None,
        "RawIsHard": "Y" if template else None,
        "EvidenceRefsJson": '["synthetic"]',
    }


class Case:
    """A bounded stress case. The upper bound protects the disposable test volume."""

    def __init__(self, aircraft):
        if type(aircraft) is not int or not 1 <= aircraft <= 50:
            raise ValueError("SQL rehearsal supports 1 to 50 lines")
        self.policy = load_policy(EVIDENCE_ROOT, "rebuild-v1")
        self.seed = self.policy.int("optimizer.seed")
        self.lines = range(1201, 1201 + aircraft)
        self.spec = {
            "experiment": "stage04.projections.v1",
            "aircraft": aircraft,
            "synthetic": True,
            "policy": self.policy.policy_id,
            "seed": self.seed,
            "baseline_per_line": BASE,
            "rework_per_line": REWORK,
            "open_rework_per_line": OPEN_REWORK,
            "part_holds_per_line": PARTS,
            "template_edges_per_line": TEMPLATE,
        }
        self.payload = encode_payload(self.spec)
        self.snapshot = "SNP-" + self.payload.content_sha

    def header(self):
        count = len(self.lines)
        return {
            "SnapshotId": self.snapshot,
            "SourceRunId": RUN,
            "PolicyId": POLICY,
            "Namespace": "FIXTURE",
            "CensusAircraft": count,
            "CensusJobs": TOTAL * count,
            "AdmittedJobs": TOTAL * count,
            "BlockedJobs": 0,
            "QuarantinedJobs": 0,
            "ExcludedJobs": 0,
            "ContentSha": self.payload.content_sha,
            "PayloadGzip": self.payload.payload_gzip,
        }

    def line(self, line):
        if line not in self.lines:
            raise ValueError("Line outside this sample")
        tables = {name: [] for name in KEYS}
        snap = self.snapshot
        tables["Aircraft"].append(
            {
                "SnapshotId": snap,
                "LineNumber": line,
                "Site": "DEMO",
                "Program": "787",
                "SourceRows": TOTAL,
                "DuplicateSourceRows": 0,
                "CensusJobs": TOTAL,
                "AdmittedOpenJobs": OPEN,
                "VerifiedCompleteJobs": TOTAL - OPEN,
                "BlockedJobs": 0,
                "QuarantinedJobs": 0,
                "ExcludedJobs": 0,
                "ExecutableOnlyJobs": PARTS,
                "ConditionalJobs": PARTS,
                "StatusCountsJson": json.dumps({"AVAILABLE": OPEN, "COMPLETE": TOTAL - OPEN}),
                "ScopeAdmission": "ADMIT",
                "CalendarStatus": "MISSING",
                "CalendarHoles": 0,
                "CalendarConflictDays": 0,
                "DueState": "UNKNOWN",
                "DueUnknownReason": "CS_WINDOW_GAP",
            }
        )
        jobs, edges = tables["Job"], tables["Edge"]
        for index in range(TOTAL):
            key = JobKey("DEMO", "787", line, f"DEMO-{line}-{index:04}", None, None, None, None)
            job = key.id
            rework = index >= BASE
            done = index >= OPEN
            # Shared labels across lines. No workforce or real dispatch eligibility is inferred.
            team = f"PROD-{(index + line + self.seed) % 30:02}"
            qa = not done and index % 10 == 0
            held = not done and index % 5 == 0
            minutes = 52 if rework else 30 + (self.seed + index + line) % 91
            root = jobs[index - BASE] if rework else None
            soi = key.native_id
            status = "COMPLETE" if done else "AVAILABLE"
            release = PhaseKey(key, "RELEASE", 0).id
            start = release if done else PhaseKey(key, "WORK", 0).id
            reason = '["PART_NOT_RECEIVED"]' if held else None
            jobs.append(
                {
                    "SnapshotId": snap,
                    "JobId": job,
                    "Site": "DEMO",
                    "Program": "787",
                    "LineNumber": line,
                    "Soi": soi,
                    "SourceStatus": status,
                    "StatusClass": "TERMINAL_COMPLETE" if done else "OPEN",
                    "Team": team,
                    "IsRework": rework,
                    "ReworkClass": "NC" if rework else None,
                    "ParentSoi": root["Soi"] if root else None,
                    "RootSoi": root["Soi"] if root else soi,
                    "ActualCompleteUtc": START - timedelta(days=1) if done else None,
                    "CrewDemand": None if done else 2,
                    "FinalQaRequired": qa,
                    "InProcessQaRequired": False,
                    "StartPhaseId": start,
                    "FinishPhaseId": release,
                    "Disposition": "VERIFIED_COMPLETE" if done else "ADMITTED",
                    "ExecutableEligible": not (done or held),
                    "ExecutableOnlyReasonsJson": reason,
                    "ConditionalReasonsJson": reason,
                    "SourceEvidenceRef": f"synthetic:{line}#{index}",
                }
            )
            previous = None
            kinds = (
                ["RELEASE"]
                if done
                else (["WORK", "FINAL_QA", "RELEASE"] if qa else ["WORK", "RELEASE"])
            )
            for seq, kind in enumerate(kinds):
                if kind == "WORK":
                    node, elapsed, crew, role, pool = start, minutes, 2, "MECHANIC", team
                elif kind == "FINAL_QA":
                    node = PhaseKey(key, kind, 0).id
                    elapsed, crew, role, pool = (
                        self.policy.int("qa.final_minutes"),
                        1,
                        "INSPECTOR",
                        "QA-1",
                    )
                else:
                    node, elapsed, crew, role, pool = release, 0, 0, "NONE", None
                tables["Phase"].append(
                    {
                        "SnapshotId": snap,
                        "PhaseId": node,
                        "JobId": job,
                        "LineNumber": line,
                        "PhaseKind": kind,
                        "Ordinal": 0,
                        "SequenceInJob": seq,
                        "IsParallelBranch": False,
                        "ElapsedMinutes": elapsed,
                        "StandardPersonMinutes": elapsed * crew,
                        "ParentElapsedMinutes": 0 if done else minutes,
                        "CrewDemand": crew,
                        "RoleCode": role,
                        "DemandTeam": pool,
                        "Status": "COMPLETE" if done else "OPEN",
                        "Label": f"{soi} {kind}",
                    }
                )
                if previous:
                    basis = "AND_RELEASE" if kind == "RELEASE" else "PHASE_CHAIN"
                    edges.append(_edge(snap, line, previous, node, job, job, basis))
                previous = node
            if root:
                tables["ReworkLink"].append(
                    {
                        "SnapshotId": snap,
                        "ChildJobId": job,
                        "LineNumber": line,
                        "ChildSoi": soi,
                        "RootSoi": root["Soi"],
                        "ParentSoi": root["Soi"],
                        "RootJobId": root["JobId"],
                        "ReworkClass": "NC",
                        "ChildSourceStatus": status,
                        "LinkStatus": "LINKED",
                        "InjectionBasis": "NONE" if done else "REWORK_INJECTED",
                    }
                )
                if not done:
                    edges.append(
                        _edge(
                            snap,
                            line,
                            release,
                            root["StartPhaseId"],
                            job,
                            root["JobId"],
                            "REWORK_INJECTED",
                        )
                    )
            if held:
                record = line * 10000 + index
                milestone = digest_id("REL", ("PART", line, record))
                eta = START + timedelta(days=1 + (self.seed + index + line) % 14)
                tables["ReleaseMilestone"].append(
                    {
                        "SnapshotId": snap,
                        "MilestoneId": milestone,
                        "NativeKey": f"R:PART:{record}",
                        "Kind": "PART",
                        "LineNumber": line,
                        "Label": f"Part for {soi}",
                        "ReleaseStatus": "CONDITIONAL",
                        "FloorPrecision": "TIMESTAMP",
                        "ForecastFloorUtc": eta,
                        "SourceRecordId": record,
                        "ScopeJobIdsJson": json.dumps([job]),
                        "ReasonCodesJson": reason,
                        "EvidenceRefsJson": '["synthetic"]',
                    }
                )
                tables["PartShortage"].append(
                    {
                        "SnapshotId": snap,
                        "RecordId": record,
                        "LineNumber": line,
                        "ScopeJobCount": 1,
                        "UsedOnSoi": soi,
                        "UsedOnJobId": job,
                        "RootJobId": root["JobId"] if root else job,
                        "ShortageStatus": "LINKED",
                        "EtaUtc": eta,
                        "ReleaseMilestoneId": milestone,
                        "ReasonCodesJson": reason,
                        "SourceEvidenceRef": f"synthetic:{record}",
                    }
                )
                edges.append(_edge(snap, line, milestone, start, None, job, "PART_RELEASE"))

        # Forward arcs only. Source PNET rows are distinct from internal phase links.
        for i in range(TEMPLATE):
            distance, source = divmod(i, BASE - 5)
            pred, succ = jobs[source], jobs[source + distance + 1]
            kind = "SS" if i % 50 == 0 else "FS"
            origin = pred["StartPhaseId" if kind == "SS" else "FinishPhaseId"]
            edges.append(
                _edge(
                    snap,
                    line,
                    origin,
                    succ["StartPhaseId"],
                    pred["JobId"],
                    succ["JobId"],
                    "SOURCE_PNET",
                    kind,
                )
            )
        for table, rows in tables.items():
            rows.sort(key=lambda row: row[KEYS[table]])
        return tables
