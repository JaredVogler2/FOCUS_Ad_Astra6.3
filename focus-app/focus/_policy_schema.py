"""Closed PolicyFile v2 key, unit and JSON type schema (registry §§3–4a).

No policy values are sourced here. This schema stays independent of the files
being validated, including when the application is installed without the docs.
"""

import re
from collections.abc import Callable
from typing import Any

Check = Callable[[Any], bool]


def decimal_text(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value) is not None


def text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _nullable_text(value: Any) -> bool:
    return value is None or text(value)


def _integer(value: Any) -> bool:
    return type(value) is int


def _flag(value: Any) -> bool:
    return type(value) is bool


def _array(check: Check) -> Check:
    return lambda value: isinstance(value, list) and all(map(check, value))


def _mapping(check: Check) -> Check:
    return lambda value: isinstance(value, dict) and all(text(k) and check(v) for k, v in value.items())


def _record(**fields: Check) -> Check:
    return lambda value: (
        isinstance(value, dict)
        and fields.keys() == value.keys()
        and all(check(value[key]) for key, check in fields.items())
    )


def _band(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and text(value[0]) and _integer(value[1])


def _local_time(value: Any) -> bool:
    return text(value) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value) is not None


def _range_pair(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(map(_integer, value))


def _ranges(value: Any) -> bool:
    return _range_pair(value) or _mapping(_range_pair)(value)


def _probability(value: Any) -> bool:
    return _integer(value) or _mapping(_integer)(value)


_strings = _array(text)
_integers = _mapping(_integer)
_decimals = _mapping(decimal_text)
_window = _record(kind=text, offset=_integer, minutes=_integer)
_tickets = _record(
    pass_target=_integers,
    pass_defender=_integers,
    pass_rusher=_integers,
    run_tackler=_integers,
    kick_returner=text,
)


# Unit spelling is part of each key's contract. For example "points" can
# describe an integer, decimal text, or an array of grade boundaries.
SCHEMA: dict[str, dict[str, tuple[str, Check]]] = {
    "rebuild-v1": {
        "scope.all_wip": ("flag", _flag),
        "scope.fixed_line_cap": ("aircraft", lambda value: value is None),
        "scope.default_basis": ("enum", text),
        "scope.status_classes": ("map", _mapping(text)),
        "commitment.enabled": ("flag", _flag),
        "commitment.horizon_calendar_days": ("calendar days", _integer),
        "commitment.attempts": ("list", _strings),
        "commitment.after_attempts": ("enum", text),
        "forecast.hysteresis_days": ("calendar days", _integer),
        "forecast.bad_news_days": ("calendar days", _integer),
        "forecast.confirmation_runs": ("accepted runs", _integer),
        "forecast.tolerance_days": ("calendar days", _integer),
        "forecast.delivery_commitment_purpose": ("enum", text),
        "goals.obligation_days": ("local days", _integer),
        "dispatch.max_source_age_hours": ("hours", _integer),
        "admission.max_source_age_hours": ("hours by dataset", _integers),
        "admission.max_capture_skew_minutes": ("minutes", _integer),
        "admission.live_requires_stage_receipt": ("flag", _flag),
        "crew.rare_holders_max": ("people", _integer),
        "crew.search_bound_combinations": ("combinations", _integer),
        "crew.match_max_nodes": ("nodes", _integer),
        "activation.fraction_numerator": ("integer", _integer),
        "activation.fraction_denominator": ("integer", _integer),
        "activation.minimum_one_exception": ("flag", _flag),
        "activation.counted_duty_kinds": ("list", _strings),
        "travel.same_aircraft_minutes": ("minutes", _integer),
        "travel.changed_aircraft_minutes": ("minutes", _integer),
        "travel.allow_during_protected_windows": ("flag", _flag),
        "travel.unknown_origin_minutes": ("minutes", _integer),
        "travel.shift_start_origin": ("enum", text),
        "tools.reservation_policy": ("enum", text),
        "qa.total_ip_minutes": ("minutes", _integer),
        "qa.final_minutes": ("minutes", _integer),
        "qa.ip_allocation": ("enum", text),
        "qa.unknown_hold_location": ("enum", text),
        "qa.hold_location_source": ("enum", text),
        "qa.crew_during_ip": ("enum", text),
        "qa.standard_includes_inspection_minutes": ("flag", _flag),
        "qa.inspector_team": ("team code", text),
        "qa.inspector_cert_groups": ("AND/OR groups", _array(_strings)),
        "qa.other_buyoff_minutes": ("minutes", _integer),
        "duration.default_statistic": ("enum", text),
        "duration.available_statistics": ("list", _strings),
        "duration.minimum_fixture_sample": ("episodes", _integer),
        "duration.confidence_level": ("probability", decimal_text),
        "duration.stale_after_days": ("days", _integer),
        "duration.rework_classes": ("list", _strings),
        "duration.group_fallback": ("list", _strings),
        "duration.total_mechanics_semantics": ("enum", text),
        "duration.standard_effort_basis": ("enum", text),
        "duration.max_segment_minutes": ("minutes", _integer),
        "duration.tick": ("enum", text),
        "duration.elapsed_episode_source": ("enum", text),
        "calendar.generation_selector": ("enum", text),
        "calendar.working_statuses": ("list", _strings),
        "calendar.nonworking_statuses": ("list", _strings),
        "calendar.coverage_check": ("flag", _flag),
        "calendar.extend_horizon": ("flag", _flag),
        "cs.generation_selector": ("enum", text),
        "cs.date_mode": ("enum", text),
        "cs.offset_day_basis": ("enum", _nullable_text),
        "cs.date_instant": ("enum", text),
        "cs.required_for_scheduling": ("flag", _flag),
        "cs.hard_latest": ("enum", text),
        "due.basis": ("enum", text),
        "due.proxy_station": ("station", text),
        "due.grace_days": ("calendar days", _integer),
        "due.instant": ("enum", text),
        "rework.started_root_hold": ("enum", text),
        "rework.classification_source": ("enum", text),
        "parts.date_only_floor": ("enum", text),
        "parts.timestamp_floor": ("enum", text),
        "parts.executable_requires_confirmed_receipt": ("flag", _flag),
        "parts.unresolved_used_on": ("enum", text),
        "edges.relationship_map": ("map", _mapping(text)),
        "edges.hard_flag_map": ("map", _mapping(text)),
        "edges.advisory_mandatory": ("flag", _flag),
        "edges.concurrent_mode": ("enum", text),
        "edges.nonconcurrent_mode": ("enum", text),
        "qualifications.accepted_date_forms": ("list", _strings),
        "qualifications.inclusive_expiry": ("flag", _flag),
        "qualifications.perpetual_sentinel": ("date text", text),
        "qualifications.active_statuses": ("list", _strings),
        "qualifications.inactive_statuses": ("list", _strings),
        "qualifications.full_bundle_every_member": ("flag", _flag),
        "qualifications.group_by_critical_process": ("flag", _flag),
        "qualifications.no_cert_census_source": ("enum", text),
        "qualifications.projection_horizon_days": ("calendar days", _integer),
        "workforce.assignment_overrides_inference": ("flag", _flag),
        "workforce.inference_window_days": ("days", _integer),
        "workforce.inference_stale_after_days": ("days", _integer),
        "workforce.inference_tie_break": ("enum", text),
        "workforce.executable_availability_bases": ("list", _strings),
        "workforce.forecast_availability_bases": ("list", _strings),
        "workforce.assignment_attendance_feeds": ("enum", text),
        "support.virtual_teams": ("list", _strings),
        "support.virtual_people_per_team_shift": ("people", _integer),
        "support.virtual_cert_union": ("flag", _flag),
        "economics.rate_source": ("enum", text),
        "economics.rate_column": ("column name", text),
        "economics.rate_authority_label": ("enum", text),
        "economics.selector_precedence": ("list", _strings),
        "economics.penalty_curve": ("enum", text),
        "economics.cap_policy": ("enum", text),
        "economics.monetary_tolerance_cents": ("cents", _integer),
        "economics.supported_currencies": ("list", _strings),
        "economics.weight_horizon_days": ("days", _integer),
        "economics.cod_step_minutes": ("minutes", _integer),
        "economics.cod_decay_table": ("enum", text),
        "economics.contract_terms_source": ("enum", text),
        "objective.order": ("list", _strings),
        "optimizer.seed": ("integer", _integer),
        "optimizer.horizon": ("enum", text),
        "optimizer.budget_seconds": ("seconds", _integer),
        "optimizer.budget_seconds_by_purpose": ("seconds by purpose", _integers),
        "optimizer.max_neighborhood_moves": ("moves", _integer),
        "optimizer.max_repairs": ("boosts", _integer),
        "optimizer.first_pass_budget_share": ("ratio (decimal string)", decimal_text),
        "solver.enabled": ("flag", _flag),
        "solver.budget_seconds": ("seconds", _integer),
        "solver.max_probes": ("decodes", _integer),
        "solver.max_memory_mb": ("MB", _integer),
        "solver.num_workers": ("workers", _integer),
        "planning.default_mode": ("enum", text),
        "planning.full_solve_shifts": ("shift numbers", _array(_integer)),
        "planning.cutoff_lead_minutes": ("minutes", _integer),
        "planning.repair_max_incumbent_age_hours": ("hours", _integer),
        "planning.drift_check": ("flag", _flag),
        "pipeline.pre_shift_budget_minutes": ("minutes", _integer),
        "pipeline.window_start": ("enum", text),
        "pipeline.window_end": ("enum", text),
        "pipeline.cut_lead_before_shift_minutes": ("minutes", _integer),
        "pipeline.executable_first": ("flag", _flag),
        "pipeline.forecast_after": ("enum", text),
        "pipeline.step_budget_seconds": ("seconds per step", _integers),
        "pipeline.late_risk_alert_minutes_before_shift": ("minutes", _integer),
        "pipeline.step_max_attempts": ("attempts", _integer),
        "pipeline.lease_seconds": ("seconds", _integer),
        "pipeline.evaluate_after_credit_deadline_minutes": ("minutes", _integer),
        "publication.auto_accept": ("enum", text),
        "publication.signature_domain": ("enum", text),
        "publication.read_model_domain": ("enum", text),
        "publication.fixture_key_prefix": ("text", text),
        "retention.plan_read_model_keep_days": ("days", _integer),
        "retention.plan_read_model_grace_minutes": ("minutes", _integer),
        "retention.snapshot_projection_keep_days": ("days", _integer),
        "retention.unreferenced_source_rows_keep_days": ("days", _integer),
        "retention.candidate_keep_days": ("days", _integer),
        "retention.worker_run_keep_days": ("days", _integer),
        "retention.outbox_keep_days_after_delivery": ("days", _integer),
        "retention.analytics_keep_days": ("days", _integer),
        "retention.minimum_keep_days": ("days", _integer),
        "llm.provider": ("enum", text),
        "explanations.bcai_approval": ("approval ref", _nullable_text),
        "explanations.timeout_seconds": ("seconds", _integer),
        "explanations.max_retries": ("retries", _integer),
        "explanations.max_candidates": ("candidates", _integer),
        "api.page_default": ("rows", _integer),
        "api.page_max": ("rows", _integer),
        "api.cache_entries": ("entries", _integer),
        "api.command_budget_max_seconds": ("seconds", _integer),
        "shift.timezone": ("IANA zone", text),
        "shift.date_label": ("enum", text),
        "shift.numbers": ("list", _array(_integer)),
        "shift.start_local": ("local time", _mapping(_local_time)),
        "shift.wall_minutes": ("minutes", _integers),
        "shift.regular_minutes": ("minutes", _integers),
        "shift.maximum_ot_minutes": ("minutes", _integer),
        "shift.no_start_buffer_minutes": ("minutes", _integer),
        "shift.s3_nonworking_requires_next_working": ("flag", _flag),
        "shift.protected_windows": ("wall minutes from shift start", _mapping(_array(_window))),
        "shift.ot_window": ("map", _record(anchor=text, minutes=_integer)),
        "shift.ot_authorization_source": ("enum", text),
        "shift.dst_regular_cap": ("enum", text),
        "shift.nonexistent_local_time": ("enum", text),
        "shift.ambiguous_local_time": ("enum", text),
        "shift.continuation_across_shifts": ("enum", text),
    },
    "grading-demo-v1": {
        "score.policy_status": ("enum", text),
        "score.attainment_weight": ("ratio", decimal_text),
        "score.adherence_weight": ("ratio", decimal_text),
        "score.oos_rate": ("ratio", decimal_text),
        "score.bands": ("points", _array(_band)),
        "score.round_decimals": ("decimals", _integer),
        "score.rounding": ("enum", text),
        "score.shift_cap": ("points", _integer),
        "score.policy_approval_ref": ("approval ref", _nullable_text),
        "score.personal_grades_enabled": ("flag", _flag),
        "score.approved_addition_raises_expected": ("flag", _flag),
        "disruption.causes": ("list", _strings),
        "disruption.nominally_excusable": ("list", _strings),
        "disruption.notes_required": ("list", _strings),
        "disruption.notes_min_chars": ("characters", _integer),
        "disruption.separate_review": ("list", _strings),
        "disruption.reviewer_roles": ("list", _strings),
        "disruption.self_review_allowed": ("flag", _flag),
        "disruption.overrun_auto_excuse": ("enum", text),
        "disruption.reviewer_identity_mapping": ("mapping ref", _nullable_text),
        "lifecycle.cancel_after_verified_completion": ("enum", text),
        "lifecycle.reopen_after_completion": ("enum", text),
        "observations.plan_of_record_rule": ("enum", text),
        "observations.planned_credit_window": ("enum", text),
        "observations.early_credit": ("flag", _flag),
        "observations.done_before_shift": ("enum", text),
        "observations.feeds": ("list", _strings),
        "observations.max_feed_age_hours": ("hours", _integer),
        "observations.producers": ("producer ref", _nullable_text),
        "offplan.credit_rule": ("enum", text),
        "performance.evidence_retention_days": ("days", _integer),
        "performance.rollup_periods": ("list", _strings),
        "performance.rollup_max_custom_days": ("days", _integer),
        "performance.team_target_score": ("points", _integer),
        "criticality.weights_scores": ("flag", _flag),
        "score.right_work_proposal": ("enum", text),
        "score.sp_part_b_adopted": ("list", _strings),
        "gate.weight": ("percent", _integer),
        "gate.cap_days": ("days", _integer),
        "gate.proxy_grace_days": ("days", _integer),
        "gate.date_basis": ("enum", text),
        "recognition.base_divisor": ("divisor", _integer),
        "xp.level_size": ("XP", _integer),
        "xp.offplan_earns": ("flag", _flag),
        "xp.zero_value_events": ("list", _strings),
        "xp.inflation_alert_awards_per_team_week": ("awards", _integer),
        "badges.steady_shift_run": ("shifts", _integer),
        "badges.steady_shift_min_score": ("points", decimal_text),
        "badges.firebreak_min_unlocked": ("jobs", _integer),
        "badges.skill_steward_max_holders": ("people", _integer),
        "recognition.monthly_tiebreak": ("enum", text),
    },
    "gridiron-v1": {
        "gridiron.enabled": ("flag", _flag),
        "gridiron.player_cards.enabled": ("flag", _flag),
        "gridiron.player_cards.fixture_synthetic_enabled": ("flag", _flag),
        "gridiron.player_cards.opt_in_required": ("flag", _flag),
        "gridiron.player_cards.visibility": ("enum", text),
        "gridiron.individual_leaderboard.enabled": ("flag", _flag),
        "gridiron.week_basis": ("enum", text),
        "gridiron.week_close": ("enum", text),
        "gridiron.neutral_week_rule": ("enum", text),
        "gridiron.unknown_feed_rule": ("enum", text),
        "gridiron.reconciliation": ("enum", text),
        "gridiron.seed_derivation": ("enum", text),
        "gridiron.forbidden_terms": ("list", _strings),
        "gridiron.labor_efficiency_measures": ("flag", _flag),
        "gridiron.criticality_weighting": ("flag", _flag),
        "gridiron.contrast_min_text": ("ratio", decimal_text),
        "gridiron.contrast_min_graphics": ("ratio", decimal_text),
        "gridiron.ratings.algorithm_version": ("enum", text),
        "gridiron.ratings.initial": ("rating", decimal_text),
        "gridiron.ratings.weekly_cap": ("rating points", decimal_text),
        "gridiron.ratings.prior_weight": ("map", _decimals),
        "gridiron.ratings.rounding": ("enum", text),
        "gridiron.attributes.weights.overall": ("map", _decimals),
        "gridiron.units.offense": ("map", _decimals),
        "gridiron.units.defense": ("map", _decimals),
        "gridiron.attributes.unavailable": ("map", _mapping(text)),
        "gridiron.player.attributes": ("list", _strings),
        "gridiron.player.weights.overall": ("map", _decimals),
        "gridiron.player.prior_weight": ("spm", decimal_text),
        "gridiron.player.min_shifts": ("shifts", _integer),
        "gridiron.player.min_minutes": ("spm", _integer),
        "gridiron.positions.fit_weights": ("map", _mapping(_decimals)),
        "gridiron.lineup.formation": ("map", _mapping(_integers)),
        "gridiron.lineup.allow_two_way": ("enum", text),
        "gridiron.lineup.min_ready_players": ("players", _integer),
        "gridiron.identity.token": ("enum", text),
        "gridiron.privacy.alias_source": ("enum", text),
        "gridiron.season.regular_weeks": ("weeks", _integer),
        "gridiron.season.playoff_franchises": ("franchises", _integer),
        "gridiron.season.rating_carryover": ("enum", text),
        "gridiron.week.evidence_lag_hours": ("hours", _integer),
        "gridiron.revision.lookback_days": ("days", _integer),
        "gridiron.worker.lease_seconds": ("seconds", _integer),
        "gridiron.worker.max_attempts": ("attempts", _integer),
        "gridiron.sim.engine_version": ("enum", text),
        "gridiron.sim.prng": ("enum", text),
        "gridiron.sim.max_plays": ("plays", _integer),
        "gridiron.sim.overtime_rounds": ("rounds", _integer),
        "gridiron.sim.regular_season_ties": ("flag", _flag),
        "gridiron.sim.adv_clamp_tenths": ("tenths of a rating point", _integer),
        "gridiron.sim.probabilities": ("map", _mapping(_probability)),
        "gridiron.sim.run_yards": ("map", _integers),
        "gridiron.sim.ranges": ("map", _mapping(_ranges)),
        "gridiron.sim.decisions": ("map", _integers),
        "gridiron.sim.spots": ("map", _integers),
        "gridiron.sim.two_point_margins": ("list", _array(_integer)),
        "gridiron.sim.attribution_tickets": ("map", _tickets),
        "gridiron.awards.mvp_points_weights": ("map", _decimals),
        "gridiron.retention.player_evidence_days": ("days", _integer),
        "gridiron.retention.replay_days": ("days", _integer),
    },
}

# Keep the original score reproducible for sealed demonstration records.
SCHEMA["grading-demo-v2"] = {
    **SCHEMA["grading-demo-v1"],
    "disruption.relief_mode": ("enum", lambda value: value == "VERIFIED_BLOCKERS"),
    "score.oos_denominator": ("enum", lambda value: value == "PLANNED_BEFORE_RELIEF"),
}
