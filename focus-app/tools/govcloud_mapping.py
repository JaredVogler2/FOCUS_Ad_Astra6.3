"""Generate a blank private discovery worksheet from the public registry. No database access."""

import argparse
import json
from pathlib import Path

from focus.codec import content_sha256
from focus.data.registry import REGISTRY

OWNER_GROUPS = {
    "planning and production control": (
        "master_task_list scope_receipt pnet_dag neo_graph_rework rework_classification "
        "flow_budget work_progress cday_op_plan cs_windows"
    ),
    "quality": "buyoff_plan inspection_counts inspection_standards inspection_holds defect_evidence",
    "materials": "etracs_active etracs_history part_events",
    "industrial engineering": "actual_labor labor_shift clock_observations duration_episodes",
    "finance and contracts": (
        "econ_mapping_revision econ_aircraft_mapping econ_scenario econ_contract_assignment "
        "econ_term econ_original_sale_basis econ_liability_checkpoint econ_rate_table "
        "econ_customer_operator"
    ),
    "workforce and qualifications": (
        "soi_cert_requirements cert_course_map mechanic_certs cert_eligibility_matrix "
        "mech_team_inferred dept_team_skill_ref person_team_map attendance_shift shift_roster "
        "availability_exceptions ot_authorizations requirement_census requirement_alternatives "
        "people_directory attendance_evidence"
    ),
    "operations and shift leads": (
        "holding_events carry_in lifecycle_events actual_intervals goal_amendments holding_evidence"
    ),
    "performance governance": "disruption_claims excusal_decisions",
    "FOCUS data engineering": "team_inference",
}


def _contract(spec):
    return {
        "layer": spec.layer,
        "key": list(spec.key_columns),
        "required": spec.required,
        "required_for_evaluation": spec.required_for_evaluation,
        "capabilities": sorted(spec.capabilities),
        "kind": spec.feed_kind,
        "clock": spec.row_clock_column,
        "cutoff": spec.cutoff_column,
        "revision": spec.revision_key,
        "freshness_policy": spec.freshness_key,
        "timezone": spec.timezone,
        "scope_filter": spec.filter_scope,
        "projection": [
            {"name": k, "type": spec.types[k], "nullable": spec.nullable[k]} for k in spec.projection
        ],
    }


def worksheet():
    owners = {}
    for team, names in OWNER_GROUPS.items():
        for name in names.split():
            if name in owners:
                raise ValueError("Duplicate owner assignment", name)
            owners[name] = team
    if owners.keys() != REGISTRY.keys():
        raise ValueError("Review owner coverage against the registry")
    contracts = {key: _contract(spec) for key, spec in sorted(REGISTRY.items())}
    feeds = {}
    for name, contract in contracts.items():
        feeds[name] = {
            "contract": contract,
            "suggested_reviewer": owners[name],
            "status": "untested",
            "owner": None,
            "private_mapping_ref": None,
            "origin": "derived" if contract["layer"] == "DERIVED" else None,
            "grain_and_joins": None,
            "version_and_clock_proof": None,
            "consistency_boundary": None,
            "coverage_and_freshness": None,
            "correction_and_delete_history": None,
            "census_and_duplicate_check": None,
            "missing_data_effect": None,
            "fallback": None,
            "evidence_ref": None,
            "fields": {
                c["name"]: {
                    "source_ref": None,
                    "conversion_and_units": None,
                    "time_basis": None,
                    "null_or_absent": None,
                    "test_ref": None,
                    "status": "untested",
                }
                for c in contract["projection"]
            },
        }
    return {
        "version": 1,
        "template_only": True,
        "contract_sha256": content_sha256(contracts),
        "feeds": feeds,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_file", type=Path)
    path = parser.parse_args(argv).new_file
    body = json.dumps(worksheet(), ensure_ascii=False, indent=2)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(body + "\n")


if __name__ == "__main__":
    main()
