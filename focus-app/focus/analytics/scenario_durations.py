"""Select persisted elapsed statistics without changing crew, progress, or QA requirements."""

from dataclasses import replace
from math import ceil
from types import MappingProxyType

from focus.codec import content_sha256
from focus.contracts.runs import DurationEstimate
from focus.data.duration_gauge import duration_method
from focus.data.durations import standard_effort_basis
from focus.data.graph_rules import materialize
from focus.data.phase_checks import check_phase_model
from focus.data.phases import expand_phases
from focus.data.quality import _performed


def select_statistic(snapshot, sections, policy, book):
    """Rebuild remaining work using the exact cohort already chosen for each job."""
    from focus.analytics.scenario_changes import ScenarioChangeError

    durations = sections["durations"]
    name, _, _, _, method_sha = duration_method(policy)
    elapsed_effort = standard_effort_basis(policy) == "ELAPSED_TIMES_CREW"
    statistics = {}
    for stat in durations.statistics:
        selected = getattr(stat, name.lower())
        if stat.policy_id != policy.policy_id or (stat.usable and (selected is None or selected <= 0)):
            raise ScenarioChangeError()
        statistics[stat.id] = replace(
            stat,
            method_sha=method_sha,
            selected_statistic=name,
            selected_minutes=selected,
            scheduled_ticks=ceil(selected) if stat.usable else None,
        )
    estimates = dict(durations.estimates)
    inspections = sections["inspections"]
    triggers = dict(inspections.triggers)
    for job, old in durations.estimates.items():
        if not isinstance(old, DurationEstimate) or old.basis != "ELAPSED_ACTIVE_EPISODES":
            continue
        stat = statistics.get(old.statistic_id)
        if not stat or not stat.usable:
            raise ScenarioChangeError()
        if old.statistic == name:
            continue
        ticks = stat.scheduled_ticks
        effort = ticks * old.crew_size if elapsed_effort else old.standard_person_minutes
        estimates[job] = replace(
            old,
            elapsed_minutes=ticks,
            precise_elapsed=stat.selected_minutes,
            standard_person_minutes=effort,
            statistic=name,
            source_hash=content_sha256((old.source_hash, method_sha, stat.selected_minutes, effort)),
        )
        # Shorter estimates may no longer reach a sourced inspection. Do not
        # remove the hold or shift it earlier to manufacture feasibility.
        trigger = triggers.get(job)
        if (
            trigger
            and trigger.ip_hold_status == "SOURCED"
            and any(h.after_work_minutes >= ticks for h in trigger.ip_holds)
        ):
            triggers[job] = replace(trigger, ip_hold_status="POSITION_INVALID")
            book.add(
                job,
                "BLOCKED",
                f"IP_HOLD_POSITION_INVALID: hold must be strictly inside {ticks} production minutes",
            )

    sections["durations"] = replace(
        durations, estimates=MappingProxyType(estimates), statistics=tuple(statistics.values())
    )
    sections["inspections"] = replace(inspections, triggers=MappingProxyType(triggers))
    progress = _performed(snapshot)
    requirements = {job: req.bundle for job, req in sections["qualifications"].requirements.items()}
    phases, index, chain = expand_phases(
        snapshot.census,
        estimates,
        requirements,
        triggers,
        inspections.buyoff_minutes,
        policy,
        book,
        cutoff=snapshot.cutoff,
        job_facts=snapshot.job_facts,
        progress=progress,
    )
    graph = sections["graph"]
    edges = materialize(graph.topology, graph.part_links, index, chain)
    if check_phase_model(
        phases,
        triggers,
        estimates,
        policy,
        census=snapshot.census,
        requirements=requirements,
        buyoff_minutes=inspections.buyoff_minutes,
        edges=edges,
        progress=progress,
        index=index,
        job_facts=snapshot.job_facts,
        cutoff=snapshot.cutoff,
    ):
        raise ScenarioChangeError("SNAPSHOT_INVARIANT_FAILED")
    sections.update(
        phases=phases,
        phase_index=index,
        graph=replace(graph, edges=edges),
        role_demands=MappingProxyType({p.id: p.role_demands for p in phases}),
    )
