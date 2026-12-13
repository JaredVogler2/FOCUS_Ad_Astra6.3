"""Use exactly the behavior definitions the simulation will execute."""

from dataclasses import replace

from focus.sim.traits import mixed_assignment, stream, trait_by_name

CHOICE = tuple(f"TB{i}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 11, 12))
SKIP = {"TB2", "TB3", "TB4", "TB7", "TB11"}
CAUSES = (
    "LATE_PART",
    "CAPACITY_SHORTAGE",
    "SKILL_SHORTAGE",
    "CROSS_TEAM_PREDECESSOR",
    "REWORK_INJECTION",
)


def thirds(sizes):
    teams = sorted(sizes, key=lambda team: (sizes[team], team))
    return tuple(teams[i * len(teams) // 3 : (i + 1) * len(teams) // 3] for i in range(3))


def assignments(spec, sizes, seed, cell_seed):
    teams = sorted(sizes)
    experiment = spec["id"].split("_")[0]
    base = {team: trait_by_name("TB0") for team in teams}
    if experiment in ("tiny", "smoke"):
        named = spec["archetypes"]
        if len(teams) != len(named):
            raise ValueError("LAB_TEAM_COUNT_MISMATCH")
        yield "mixed", {a: trait_by_name(b) for a, b in zip(teams, named, strict=True)}, [], {}
    elif experiment == "ex1":
        mapping = mixed_assignment(sizes, spec["seeds"], cell_seed)
        yield "mixed", {a: mapping[seed, a] for a in teams}, [], {}
    elif experiment == "ex3b":
        profile = spec["archetypes"]
        if len(profile) != 3 or not set(profile) <= {"TB0", *CHOICE}:
            raise ValueError("INVALID_BEST_RESPONSE")
        assignment = {
            team: trait_by_name(profile[i]) for i, cohort in enumerate(thirds(sizes)) for team in cohort
        }
        yield "-".join(profile), assignment, [], {}
    elif experiment == "ex4":
        rng = stream(seed, "shortrun")
        for method in ("efficiency", "skip"):
            traits = base.copy()
            designated = []
            for cohort in thirds(sizes):
                for pct, team in zip((2, 5, 10), rng.sample(cohort, 3), strict=True):
                    opts = (
                        {"efficiency": 1 / (1 + pct / 100)}
                        if method == "efficiency"
                        else {"skip_share": pct / 100}
                    )
                    traits[team] = replace(base[team], name=f"{method}-{pct}", **opts)
                    designated.append(team)
            yield method, traits, designated, {}
    elif experiment in ("ex2", "ex5", "ex6"):
        designated = [
            stream(seed, "designation", i).choice(group) for i, group in enumerate(thirds(sizes))
        ]
        yield "TB0", base, designated, {}
        if experiment == "ex5":
            for cause in CAUSES:
                yield cause, base, designated, dict.fromkeys(designated, cause)
        else:
            for name in spec["archetypes"]:
                if name != "TB0":
                    yield (
                        name,
                        {**base, **dict.fromkeys(designated, trait_by_name(name))},
                        designated,
                        {},
                    )
    else:
        raise ValueError("UNKNOWN_EXPERIMENT")
