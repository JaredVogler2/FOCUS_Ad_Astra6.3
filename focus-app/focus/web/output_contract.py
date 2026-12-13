"""Normalized read-model fields exposed by FOCUS, reference 11 §7.

Unavailable responses can omit fields. Nullable properties distinguish missing
measurements or redacted data from a measured zero or a verified empty list.
Exact values travel as rational pairs, decimal text or integer quantities.
"""


def _object(**fields):
    return {"type": "object", "properties": fields}


def _rows(**fields):
    return {"type": "array", "items": _object(**fields)}


def _maybe(shape):
    return {**shape, "type": [shape["type"], "null"]}


TEXT = {"type": "string"}
INTEGER = {"type": "integer"}
BOOL = {"type": "boolean"}
LIST = {"type": "array"}
OBJECT = {"type": "object"}
STR = _maybe(TEXT)
NUM = _maybe(INTEGER)
FLAG = _maybe(BOOL)
VALUES = _maybe(LIST)
RECORD = _maybe(OBJECT)
RATIONAL = _object(num=INTEGER, den={"type": "integer", "minimum": 1})
RATIONAL["required"] = ["num", "den"]
AMOUNT = {"oneOf": [{"type": ["string", "integer", "null"]}, RATIONAL]}
LINE = {"type": ["string", "integer"]}
CREW = _rows(person_id=STR, role=STR, display_name=STR)
GOAL = _maybe(
    _object(
        goal_id=TEXT,
        b0=_maybe(RATIONAL),
        b0_display=AMOUNT,
        units=VALUES,
        versions=_object(amendments=INTEGER),
    )
)
SCORE = _object(
    status=TEXT,
    score=AMOUNT,
    grade=STR,
    reasons=VALUES,
    components=_object(
        b0=AMOUNT,
        b=AMOUNT,
        e=AMOUNT,
        d=AMOUNT,
        cp=AMOUNT,
        u=AMOUNT,
        uc=AMOUNT,
        o=AMOUNT,
        base=AMOUNT,
        final=AMOUNT,
        attainment_a=AMOUNT,
        adherence_h=AMOUNT,
    ),
)
_PLAN = _maybe(
    _object(
        plan_id=TEXT,
        cost_steering=STR,
        message=STR,
        aircraft=NUM,
        cost_known=NUM,
        rate_known=NUM,
        aircraft_without_rate=VALUES,
        due_date_known=NUM,
        aircraft_without_due_date=VALUES,
        past_due_when_planned=VALUES,
        finish_known=NUM,
        finish_conditional=NUM,
        finish_unknown=NUM,
        aircraft_without_finish=VALUES,
        cost_unknown_by_reason=RECORD,
        unplanned_open_jobs=NUM,
        unplanned_open_jobs_by_reason=RECORD,
    )
)
_COST = _maybe(
    _object(
        known_total_cents=AMOUNT,
        conditional_total_cents=AMOUNT,
        controllable_known_cents=AMOUNT,
        unavoidable_cents=AMOUNT,
        unknown_lines=VALUES,
        complete_fleet=FLAG,
    )
)
_POOL = {
    "team": TEXT,
    "shift": INTEGER,
    "date": TEXT,
    "cap": INTEGER,
    "activated": INTEGER,
    "unknown_attendance": INTEGER,
    "planned_duty_minutes": INTEGER,
    "nva_minutes": INTEGER,
    "regular_non_nva_minutes": INTEGER,
    "regular_nva_minutes": INTEGER,
    "max_person_ot_minutes": INTEGER,
    "ot_minutes": INTEGER,
    "available_minutes": INTEGER,
    "capacity_minutes": INTEGER,
    "utilization": _maybe(RATIONAL),
}


DATA = {
    "get_plan": _object(
        plan_id=TEXT,
        accepted=BOOL,
        verified=BOOL,
        current=BOOL,
        purpose=TEXT,
        capability=STR,
        accepted_at=STR,
        key_id=STR,
        signature_domain=STR,
        head_version=NUM,
        source_run_id=TEXT,
        snapshot_id=TEXT,
        policy_id=TEXT,
        policy_sha=STR,
        planned_for_shift=STR,
        frozen_goal_ids=VALUES,
        validations=_object(final=RECORD, detached=RECORD, readback=RECORD),
        candidate=RECORD,
        manifest=_object(sha=STR, row_counts=RECORD, verified=BOOL),
    ),
    "list_pipeline_runs": _object(
        runs=_rows(
            pipeline_id=TEXT,
            target_shift=STR,
            mode=TEXT,
            status=TEXT,
            cutoff_utc=STR,
            window_minutes_used=AMOUNT,
            within_budget=FLAG,
            accepted_after_shift_start=FLAG,
            cost_steering=RECORD,
        )
    ),
    "list_source_runs": _object(
        runs=_rows(
            source_run_id=TEXT,
            status=TEXT,
            mode=TEXT,
            cutoff_utc=STR,
            capture_skew_minutes=AMOUNT,
            datasets=RECORD,
            reject_reason=STR,
        )
    ),
    "get_objective": _object(plans=_object(EXECUTABLE=_PLAN, FORECAST=_PLAN), window=RECORD),
    "get_criticality": _object(
        aircraft=INTEGER,
        known=INTEGER,
        unknown=INTEGER,
        states=OBJECT,
        highest_cost_per_day_usd=AMOUNT,
        lines=_rows(line=LINE, state=TEXT, cost_per_day_usd=AMOUNT, weight=AMOUNT),
    ),
    "list_readiness_gaps": _object(
        totals_by_code=_rows(code=TEXT, effect=STR, decision_ref=STR, count=INTEGER),
        gaps=_rows(
            seq=INTEGER,
            code=TEXT,
            scope=TEXT,
            effect=TEXT,
            dataset=STR,
            decision_ref=STR,
            line=NUM,
            entity_key=STR,
            detail=STR,
        ),
    ),
    "get_fleet": _object(
        aircraft=_rows(
            line=LINE,
            model=STR,
            customer=STR,
            open_jobs=NUM,
            dispositions=RECORD,
            finish_state=STR,
            finish_utc=STR,
            due_utc=STR,
            minutes_late=NUM,
            cost_state=STR,
            controllable_cost_cents=AMOUNT,
            criticality_state=STR,
        ),
        totals=_object(
            aircraft=NUM,
            jobs=NUM,
            verified_complete=NUM,
            completion_known=NUM,
            completion_conditional=NUM,
            completion_unknown=NUM,
        ),
        cutoff=STR,
        forecast_plan_id=STR,
        executable_plan_id=STR,
        economics_visible=BOOL,
        burndown=_maybe(_rows(day=TEXT, finishing=NUM, remaining=NUM)),
        gaps=VALUES,
    ),
    "get_aircraft": _object(
        line=LINE,
        census=RECORD,
        jobs=VALUES,
        cs=RECORD,
        calendar=RECORD,
        forecast_completion=RECORD,
        executable_completion=RECORD,
        cost=RECORD,
        economics=_maybe(_object(rate_authority=STR, rate_cents=AMOUNT, due_basis=STR)),
        shortages=VALUES,
        timeline=VALUES,
        timeline_purpose=STR,
        completion_history=VALUES,
    ),
    "list_jobs": _object(
        jobs=_rows(
            job_id=TEXT,
            line=LINE,
            soi=STR,
            description=STR,
            team=STR,
            status=STR,
            admission=STR,
            disposition=STR,
            reason_code=STR,
            release_utc=STR,
        ),
        total=NUM,
    ),
    "get_job": _object(
        job=OBJECT,
        phases=VALUES,
        predecessors=VALUES,
        successors=VALUES,
        internal_edges=VALUES,
        releases=VALUES,
        inspection=RECORD,
        duration=RECORD,
        requirement=RECORD,
        actual=RECORD,
        shortages=VALUES,
        plan_outcome=RECORD,
        assignments=VALUES,
    ),
    "get_standards": _object(
        durations=VALUES, requirements=VALUES, inference=VALUES, review_queue=VALUES, lines=VALUES
    ),
    "list_ie_reviews": _object(reviews=LIST),
    "get_team_lead": _object(
        team=TEXT,
        date=TEXT,
        shift=INTEGER,
        shift_id=STR,
        assessed_at=STR,
        actions=_rows(
            assignment_id=TEXT,
            rank=NUM,
            job=STR,
            soi=STR,
            description=STR,
            phase_kind=STR,
            line=LINE,
            start=STR,
            end=STR,
            crew=CREW,
            crew_count=NUM,
            dispatchable=FLAG,
            reasons=VALUES,
            checked_at=STR,
            commitment_outcome=STR,
            criticality=STR,
        ),
        counts=_object(actions=NUM, dispatchable=NUM, blocked=NUM),
        goal=GOAL,
        proposals=VALUES,
        proposal_reasons=VALUES,
        commitment_outcomes=RECORD,
    ),
    "get_shiftbook": _object(
        team=TEXT,
        date=TEXT,
        shift=INTEGER,
        shift_id=STR,
        assignments=LIST,
        goal=GOAL,
        evaluation=RECORD,
        crew_count=NUM,
    ),
    "get_myday": _object(
        person=TEXT,
        teams=LIST,
        date=TEXT,
        duties=_rows(
            seq=INTEGER,
            kind=TEXT,
            start=STR,
            end=STR,
            line=NUM,
            from_line=NUM,
            to_line=NUM,
            assignment=STR,
            job=STR,
            phase_id=STR,
            phase_kind=STR,
            predecessors=_rows(job_id=TEXT, line=NUM, soi=STR),
            crewmates=VALUES,
            regular_minutes=AMOUNT,
            ot_minutes=AMOUNT,
            readiness=RECORD,
        ),
        carry_in=VALUES,
        totals_minutes=RECORD,
        current_duty_id=STR,
        first_arrival=STR,
        last_release=STR,
        certifications=_maybe(
            _rows(
                cert_code=TEXT, valid_from=STR, valid_to=STR, status=STR, readiness=STR, assessed_at=STR
            )
        ),
    ),
    "get_gantt": _object(
        date=TEXT, team=STR, purpose=TEXT, shifts=VALUES, people=_rows(person_id=STR, rows=LIST)
    ),
    "get_turnover": _object(
        team=TEXT,
        shift_id=STR,
        next_shift_id=STR,
        goal_id=STR,
        evaluation=RECORD,
        open_units=VALUES,
        open_work=VALUES,
        pending_claims=VALUES,
        next_shift_actions=VALUES,
        open_quality_holds=VALUES,
        carry_in_next_shift=VALUES,
    ),
    "get_workforce": _object(
        date=TEXT,
        skill_basis=TEXT,
        totals=_object(
            activated=INTEGER,
            n_executable=INTEGER,
            cap_executable=INTEGER,
            n_forecast=INTEGER,
            cap_forecast=INTEGER,
            virtual_count=INTEGER,
            unknown_attendance=INTEGER,
        ),
        pools=_rows(
            **_POOL,
            n_executable=INTEGER,
            cap_executable=INTEGER,
            n_forecast=INTEGER,
            cap_forecast=INTEGER,
            virtual_count=INTEGER,
            present=INTEGER,
            absent=INTEGER,
            leave=INTEGER,
            eligibility_projected=BOOL,
            skill_demand=_rows(cert=TEXT, demanded=INTEGER, alternative_slots=INTEGER, qualified=NUM),
        ),
    ),
    "get_capacity": _object(date=TEXT, pools=_rows(**_POOL), unscheduled_reason_codes=RECORD),
    "get_budget": _object(
        date=TEXT,
        team_shift_scope=TEXT,
        team_shifts=_rows(**_POOL, standard_person_minutes=AMOUNT),
        jobs=_rows(
            job=TEXT,
            soi=STR,
            team=STR,
            line=LINE,
            flow_budget_minutes=NUM,
            crew_demand=NUM,
            planned_elapsed=NUM,
            crew=NUM,
        ),
        lines={"type": "array", "items": LINE},
    ),
    "get_shortages": _object(
        shortages=_rows(
            record_id=TEXT,
            line=LINE,
            item=STR,
            used_on=STR,
            root_job=STR,
            descendants=VALUES,
            ecd=STR,
            receipt_status=STR,
            shortage_status=STR,
            forecast_floor_utc=STR,
            release_status=STR,
            blocked_jobs=VALUES,
            affected=VALUES,
            affected_count=NUM,
            blocked_count=NUM,
            descendant_count=NUM,
            details_truncated=FLAG,
            criticality=STR,
            weight=AMOUNT,
            due_utc=STR,
            cost_state=STR,
            aircraft_controllable_cents=AMOUNT,
        ),
        scope_limited=FLAG,
        outcome_plan_id=STR,
        by_status=RECORD,
        total=NUM,
    ),
    "get_quality": _object(
        holds=_rows(
            job=TEXT,
            phase_kind=TEXT,
            minutes=AMOUNT,
            location_known=FLAG,
            scheduled=FLAG,
            inspector_pool=STR,
            phase=TEXT,
            line=LINE,
            calls=VALUES,
            criticality=STR,
            blocked_reasons=VALUES,
        ),
        demand_minutes_by_shift=RECORD,
        qa_pools=VALUES,
        competition=VALUES,
        counts=_object(total=NUM, scheduled=NUM, blocked=NUM),
    ),
    "get_commitments": _object(delivery=VALUES, tasks=VALUES, task_outcomes=RECORD),
    "get_economics": _object(
        plans=_object(EXECUTABLE=_COST, FORECAST=_COST),
        lines=_rows(
            line=LINE,
            rate_authority=STR,
            daily_rate_cents=AMOUNT,
            due_utc=STR,
            finish_utc=STR,
            minutes_late=NUM,
            controllable_cents=AMOUNT,
            unavoidable_cents=AMOUNT,
            marginal_day_cents=AMOUNT,
            cost_state=STR,
            reason=STR,
        ),
        terms_note=STR,
    ),
    "list_scenarios": _object(scenarios=LIST, inputs=RECORD),
    "get_scenario": _object(
        status=TEXT,
        capability=TEXT,
        changes=VALUES,
        baseline_valid=FLAG,
        scenario_valid=FLAG,
        notes=VALUES,
        comparison=RECORD,
    ),
    "get_performance": _object(
        shift_id=TEXT,
        team=STR,
        goals=_rows(
            goal_id=TEXT,
            team=TEXT,
            **SCORE["properties"],
            attainment_a=AMOUNT,
            adherence_h=AMOUNT,
            units=VALUES,
            offplan=VALUES,
            oos=VALUES,
        ),
        pooled=SCORE,
        diagnostics=RECORD,
        policy=RECORD,
    ),
    "get_performance_history": _object(
        series=_rows(shift_id=TEXT, score=AMOUNT, status=TEXT, revision=INTEGER)
    ),
    "get_performance_rollup": _object(
        revision_stamp=TEXT,
        level=TEXT,
        node=STR,
        choices=VALUES,
        team_shifts=INTEGER,
        unscored=INTEGER,
        official=SCORE,
        partial=_maybe(SCORE),
        children=VALUES,
        series=VALUES,
        spread=RECORD,
        diagnostics=RECORD,
        attribution_notes=VALUES,
        period=_object(start=TEXT, end=TEXT, kind=TEXT),
    ),
    "get_performance_jobs": _object(
        revision_stamp=TEXT,
        jobs=_rows(
            soi=STR,
            description=STR,
            line=NUM,
            planned_minutes=AMOUNT,
            done=AMOUNT,
            missed=AMOUNT,
            excused=AMOUNT,
            unplanned=AMOUNT,
            out_of_sequence=AMOUNT,
            causes=RECORD,
        ),
        team_shifts=INTEGER,
        totals=RECORD,
    ),
    "list_disruption_claims": _object(
        goals=_rows(
            goal_id=TEXT,
            team=TEXT,
            shift_id=TEXT,
            of_record=BOOL,
            units=VALUES,
            claims=_rows(
                claim_id=TEXT,
                own_claim=FLAG,
                cause=TEXT,
                status=TEXT,
                unit_ids=LIST,
                reported_at=STR,
                attribution=TEXT,
                supersedes=STR,
                evidence_count=INTEGER,
            ),
            decisions=_rows(
                decision_id=TEXT,
                decision=TEXT,
                review_track=TEXT,
                claim_ids=LIST,
                unit_ids=LIST,
                decided_at=STR,
                supersedes=STR,
            ),
            decision_version=INTEGER,
        ),
        known_at=STR,
    ),
    "get_recognition": _object(
        events=_rows(type=TEXT, team=TEXT, value=AMOUNT, units=VALUES, created_at=STR, revision=INTEGER)
    ),
    "get_progression": _object(
        teams=_rows(team=TEXT, xp=AMOUNT, level=INTEGER, next_threshold=AMOUNT, badges=LIST),
        inflation=RECORD,
    ),
    "get_arena": _object(standings=LIST, recent_events=VALUES),
    "get_development": _object(
        proposals=VALUES,
        skill_gaps=_rows(
            cert=TEXT,
            demanded_slots=INTEGER,
            alternative_slots=INTEGER,
            qualified_people=NUM,
            expiring_30d=NUM,
        ),
        progression=RECORD,
    ),
    "get_history": _object(
        plans=LIST, evaluation_series=VALUES, revisions=VALUES, corrections=NUM, delivery_changes=VALUES
    ),
    "get_twin": _object(
        twin_key=STR,
        built_at=STR,
        reconciliation=RECORD,
        cells=VALUES,
        totals=RECORD,
        unknown=RECORD,
        frozen_recognition=RECORD,
        inventory_by_line=VALUES,
        behind_station=RECORD,
    ),
    "get_explanation": _object(items=VALUES, outcome=STR, provider=STR, audit=RECORD),
}
