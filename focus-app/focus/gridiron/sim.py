"""Deterministic, bounded Gridiron simulation. No clock, global random state or I/O.

A pass draws the call, sack/interception/completion, applicable yards, then
target and defender (only rusher on a sack). A run draws twelve uniforms,
checks touchdown and safety before any fumble draw, then picks a tackler
except on touchdowns. The time draw, when applicable, is always last.
Only slot tickets are drawn, independent of the player in each slot.

Timeouts, penalties, fatigue and formations are outside this model.
"""

import itertools
from collections import Counter
from dataclasses import fields
from fractions import Fraction
from hashlib import sha256

from focus.codec import content_sha256
from focus.gridiron.contracts import Franchise, Phase, RatingRunResult, RatingStatus
from focus.gridiron.game_contracts import BoxLine, FixtureSpec, GameLog, GameResult, Play, TeamStrength
from focus.gridiron.identity import gridiron_id
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.roster import Lineup, formation_slots, lineup_sha, select_lineup
from focus.performance import score as canonical

SimPolicy = GridironPolicy
_MASK = (1 << 64) - 1
_SIGNED = (1 << 63) - 1
_PPM = 1_000_000
_PLAY_KEYS = tuple(f.name for f in fields(Play) if f.name != "play_sha")
_ORDER = ("QB", "RB", "WR", "TE", "DL", "LB", "DB", "K", "P")
_OUTCOMES = {
    "KICKOFF": frozenset(("TOUCHBACK", "RETURNED")),
    "PUNT": frozenset(("TOUCHBACK", "PUNTED")),
    "PAT": frozenset(("PAT_GOOD", "PAT_MISSED")),
    "TWO_POINT": frozenset(("TWO_POINT_GOOD", "TWO_POINT_FAILED")),
    "FIELD_GOAL": frozenset(("FIELD_GOAL_GOOD", "FIELD_GOAL_MISSED")),
    "PASS": frozenset(
        ("SACK", "INCOMPLETE", "INTERCEPTION", "GAIN", "SAFETY", "TOUCHDOWN", "TURNOVER_ON_DOWNS")
    ),
    "RUN": frozenset(
        ("GAIN", "NO_GAIN", "LOSS", "FUMBLE_LOST", "SAFETY", "TOUCHDOWN", "TURNOVER_ON_DOWNS")
    ),
}
_POINTS = {"TOUCHDOWN": 6, "SAFETY": 2, "FIELD_GOAL_GOOD": 3, "PAT_GOOD": 1, "TWO_POINT_GOOD": 2}


def _require(condition):
    if not condition:
        raise ValueError("GRIDIRON_SIM_INVARIANT")


class SplitMix64:
    __slots__ = ("state",)

    def __init__(self, seed: int):
        self.state = seed & _MASK

    def next_u64(self) -> int:
        self.state = value = (self.state + 0x9E3779B97F4A7C15) & _MASK
        value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
        value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & _MASK
        return value ^ (value >> 31)

    def uniform_int(self, lo: int, hi: int) -> int:
        n = hi - lo + 1
        if not 1 <= n <= 1 << 64:
            raise ValueError("INVALID_UNIFORM_RANGE")
        limit = (1 << 64) - ((1 << 64) % n)
        while True:
            x = self.next_u64()
            if x < limit:
                return lo + x % n

    def chance(self, ppm: int) -> bool:
        if type(ppm) is not int or not 0 <= ppm <= _PPM:
            raise ValueError("INVALID_PROBABILITY")
        return self.uniform_int(0, _PPM - 1) < ppm


def game_seed(engine, league_id, season_id, week_number, slot) -> int:
    parts = (engine, league_id, season_id, week_number, slot)
    if any("|" in str(part) or not str(part) for part in parts):
        raise ValueError("INVALID_SEED_COMPONENT")
    basis = "gridiron-seed|" + "|".join(map(str, parts))
    return int.from_bytes(sha256(basis.encode()).digest()[:8], "big") & _SIGNED


def adv10(off, def_, mu_off, mu_def, clamp=200) -> int:
    diff = Fraction(off) - Fraction(mu_off) - Fraction(def_) + Fraction(mu_def)
    return max(-clamp, min(clamp, int(canonical.round_half_up(10 * diff, 0))))


def strengths(run: RatingRunResult) -> dict[str, TeamStrength]:
    """Center only on the exact head's usable franchise ratings, including neutral weeks."""
    rated = {}
    for row in run.franchises:
        if row.status in (RatingStatus.READY, RatingStatus.NEUTRAL):
            _require(row.offense is not None and row.defense is not None)
            rated[row.franchise_id] = Fraction(row.offense), Fraction(row.defense)
    if not rated:
        return {}
    offense = sum(pair[0] for pair in rated.values()) / len(rated)
    defense = sum(pair[1] for pair in rated.values()) / len(rated)
    return {team: TeamStrength(off, def_, offense, defense) for team, (off, def_) in rated.items()}


def engine_version(sp: SimPolicy) -> str:
    if (
        sp.seed_derivation != "SHA256_LEAGUE_SEASON_WEEK_MATCHUP_TO_SIGNED_BIGINT"
        or sp.sim_prng != "SPLITMIX64"
        or sp.sim_engine_version != "gridiron-sim-2"
        or not sp.sim_regular_season_ties
        or not 1 <= sp.sim_overtime_rounds <= 3
        or not 1 <= sp.sim_max_plays <= 32767
    ):
        raise ValueError("GRIDIRON_POLICY_INVALID")
    return sp.sim_engine_version


def at_guard(play_count, sp: SimPolicy) -> bool:
    return play_count == sp.sim_max_plays


def _row(play: Play):
    return {key: getattr(play, key) for key in _PLAY_KEYS}


def play_sha(play: Play) -> str:
    return content_sha256(_row(play))


def play_log_sha(plays) -> str:
    """P25-17 uses complete canonical rows, excluding result ids and per-play hashes."""
    return content_sha256([_row(p) for p in plays])


def box_sha(box) -> str:
    return content_sha256(sorted((row.player_id, row.stat_code, row.stat_value) for row in box))


def _validate_spec(spec: FixtureSpec):
    _require(
        spec.home_franchise_id != spec.away_franchise_id
        and spec.slot >= 1
        and spec.week_number >= 1
        and spec.phase in tuple(Phase)
    )
    if spec.phase == Phase.REGULAR:
        _require(spec.home_seed is None and spec.away_seed is None)
    else:
        _require(
            spec.home_seed is not None
            and spec.away_seed is not None
            and 0 < spec.home_seed < spec.away_seed
        )


def _check_lineups(spec, home, away, sp):
    formation = formation_slots(sp)
    _require(
        home.franchise_id == spec.home_franchise_id and away.franchise_id == spec.away_franchise_id
    )
    seen = set()
    for team in (home, away):
        _require(team.squad_kind in ("AVATAR_SQUAD", "PERSON_SQUAD"))
        _require(sorted((s.side, s.position, s.slot) for s in team.slots) == formation)
        _require(len({(s.side, s.player_id) for s in team.slots}) == len(formation))
        count = Counter(s.player_id for s in team.slots)
        _require(not seen.intersection(count))
        seen.update(count)
        for row in team.slots:
            _require(
                row.squad_kind == team.squad_kind
                and row.franchise_id == team.franchise_id
                and row.two_way == (count[row.player_id] > 1)
                and row.selection_rank >= 1
                and (row.fit is None if team.squad_kind == "AVATAR_SQUAD" else row.fit is not None)
            )


def _squad(lineup, sp):
    slots = {f"{s.position}{s.slot}": s.player_id for s in lineup.slots}
    tickets = {}
    # Ordering is independent of the map iteration order in serialized policy.
    for event, positions in (
        ("pass_target", ("WR1", "WR2", "WR3", "TE1", "RB1")),
        ("pass_defender", ("DB", "LB")),
        ("pass_rusher", ("DL", "LB")),
        ("run_tackler", ("DL", "LB", "DB")),
    ):
        weights = sp.sim_attribution_tickets[event]
        options = []
        for pos in positions:
            for role in sorted(slots):
                if role == pos or role[:-1] == pos:
                    options.extend([role] * weights[pos])
        tickets[event] = tuple(options)
    return slots, tickets


def _chance_at(probabilities, event, adv, y=0):
    curve = probabilities[event]
    value = curve["base"] + curve["per_tenth"] * adv
    if event == "field_goal":
        value += curve["per_yard"] * (y - curve["pivot_yard"])
    return max(curve["min"], min(curve["max"], value))


def _run_yards(rng, curve, adv):
    z = -5_999_994
    for _ in range(12):
        z += rng.uniform_int(0, 999_999)
    value = (curve["mean_milli"] + curve["per_tenth_milli"] * adv) * _PPM + curve["sigma_milli"] * z
    yards = (abs(value) + 500_000_000) // 1_000_000_000
    return max(curve["min"], min(curve["max"], -yards if value < 0 else yards))


def _description(q, clock, down, distance, y, side, actor, target, defender, kind, outcome, yards):
    when = f"Q{q} {clock // 60:02d}:{clock % 60:02d}" if clock is not None else f"OT {q - 4}"
    spot = "midfield" if y == 50 else (f"own {y}" if y < 50 else f"opp {100 - y}")
    if down is not None:
        spot = f"{down}{('st', 'nd', 'rd', 'th')[down - 1]} & {distance} at {spot}"
    team, other = ("Home", "Away") if side == 0 else ("Away", "Home")
    action = f"{team} {actor} {kind.lower().replace('_', ' ')}"
    if target:
        action += f" to {other if kind == 'KICKOFF' else team} {target}"
    if outcome in ("GAIN", "LOSS", "TOUCHDOWN", "SACK", "FUMBLE_LOST", "TURNOVER_ON_DOWNS"):
        action += f" for {yards} yd"
    result = outcome.lower().replace("_", " ")
    if defender:
        result += f" ({other} {defender})"
    return f"{when} · {spot} · {action} · {result}"


class _Game:
    """Private per-game state shared by audited play and calibration sampling."""

    def __init__(self, spec, advantages, squads, sp, seed, *, audit=True):
        self.spec = spec
        self.teams = (spec.home_franchise_id, spec.away_franchise_id)
        self.advantages = advantages
        self.squads = squads
        self.sp = sp
        self.prob = sp.sim_probabilities
        self.spots = sp.sim_spots
        self.ranges = sp.sim_ranges
        self.rules = sp.sim_decisions
        self.rng = SplitMix64(seed)
        self.plays = []
        self.audit = audit
        self.points = [0, 0]
        self.q = 1
        self.clock = 900
        self.pending_try = False
        self.pending_kick = True
        self.second = False
        self.side = self.y = self.down = self.t = 0

    def _emit(
        self,
        kind,
        outcome,
        actor,
        *,
        target=None,
        defender=None,
        tick=None,
        end=None,
        gained=0,
        points=0,
        first=False,
    ):
        side = self.side
        if points:
            credited = 1 - side if outcome == "SAFETY" else side
            self.points[credited] += points
            scoring = self.teams[credited]
        else:
            scoring = None
        down = distance = None
        if kind not in ("KICKOFF", "PAT", "TWO_POINT"):
            down, distance = self.down, self.t
        if tick and self.clock is not None:
            elapsed = self.rng.uniform_int(*self.ranges["tick_seconds"][tick])
            self.clock = max(0, self.clock - elapsed)
        offense = self.squads[side][0]
        defense = self.squads[1 - side][0]
        digest = description = fingerprint = ""
        if self.audit:
            digest = sha256(self.rng.state.to_bytes(8, "big")).hexdigest()[:16]
            description = _description(
                self.q,
                self.clock,
                down,
                distance,
                self.y,
                side,
                actor,
                target,
                defender,
                kind,
                outcome,
                gained,
            )
        values = (
            len(self.plays) + 1,
            self.q,
            self.clock,
            self.teams[side],
            self.teams[1 - side],
            down,
            distance,
            self.y,
            self.y if end is None else end,
            kind,
            outcome,
            gained,
            first,
            points,
            scoring,
            self.points[0],
            self.points[1],
            offense[actor],
            (defense if kind == "KICKOFF" else offense).get(target),
            defense.get(defender),
            digest,
            description,
        )
        if self.audit:
            fingerprint = content_sha256(dict(zip(_PLAY_KEYS, values, strict=True)))
        self.plays.append(Play(*values, fingerprint))

    def _first_down(self, side, y):
        self.side, self.y, self.down, self.t = side, y, 1, min(10, 100 - y)

    def _kickoff(self):
        self.pending_kick = False
        self.y = self.spots["kickoff"]
        if self.rng.chance(self.prob["touchback"]):
            receiving_spot = self.spots["kickoff_touchback"]
            self._emit("KICKOFF", "TOUCHBACK", "K1", end=100 - receiving_spot)
        else:
            receiving_spot = self.rng.uniform_int(*self.ranges["kickoff_return_spot"])
            self._emit(
                "KICKOFF",
                "RETURNED",
                "K1",
                target=self.sp.sim_attribution_tickets["kick_returner"],
                tick="kickoff_return",
                end=100 - receiving_spot,
                gained=receiving_spot,
            )
        self._first_down(1 - self.side, receiving_spot)

    def _margin(self):
        return self.points[self.side] - self.points[1 - self.side]

    def _try(self):
        self.pending_try = False
        if self.q >= 4 and self._margin() in self.sp.sim_two_point_margins:
            self.y = self.spots["two_point"]
            good = self.rng.chance(_chance_at(self.prob, "two_point", self.advantages[self.side]))
            self._emit(
                "TWO_POINT",
                "TWO_POINT_GOOD" if good else "TWO_POINT_FAILED",
                "QB1",
                points=2 if good else 0,
            )
        else:
            self.y = self.spots["pat"]
            good = self.rng.chance(self.prob["pat"])
            self._emit("PAT", "PAT_GOOD" if good else "PAT_MISSED", "K1", points=int(good))
        self.pending_kick = True

    def _fourth_call(self):
        r = self.rules
        in_range = self.y >= r["field_goal_min_yard"]
        margin = self._margin()
        if self.q > 4:
            if in_range and (not self.second or margin >= -3):
                return "FIELD_GOAL"
            return "GO" if self.second and margin < 0 else "PUNT"
        if (self.t <= r["go_for_it_max_distance"] and self.y >= r["go_for_it_min_yard"]) or (
            self.q == 4
            and self.clock <= r["late_game_seconds"]
            and 0 < -margin <= r["late_trailing_go_max"]
        ):
            return "GO"
        return "FIELD_GOAL" if in_range else "PUNT"

    def _pass_ppm(self):
        if self.q >= 4 and -self._margin() >= self.rules["pass_trailing_min_margin"]:
            return self.prob["pass_trailing"]
        if self.q == 4 and self.clock <= self.rules["late_game_seconds"] and self._margin() > 0:
            return self.prob["pass_protect_lead"]
        return self.prob["pass_long" if self.t >= 5 else "pass_short"]

    def _pick(self, event):
        tickets = self.squads[self.side if event == "pass_target" else 1 - self.side][1][event]
        return tickets[self.rng.uniform_int(0, len(tickets) - 1)]

    def _pass(self, adv):
        rng = self.rng
        if rng.chance(_chance_at(self.prob, "sack", adv)):
            end = max(0, self.y - rng.uniform_int(*self.ranges["sack_loss_yards"]))
            return (
                ("SACK" if end else "SAFETY"),
                end,
                None,
                self._pick("pass_rusher"),
                "run_complete_sack",
            )
        if rng.chance(_chance_at(self.prob, "interception", adv)):
            end = max(1, self.y - rng.uniform_int(*self.ranges["interception_return_yards"]))
            outcome, tick = "INTERCEPTION", "interception"
        elif rng.chance(_chance_at(self.prob, "completion", adv)):
            gain = rng.uniform_int(*self.ranges["completion_yards"])
            if rng.chance(self.prob["explosive"]):
                gain += rng.uniform_int(*self.ranges["explosive_bonus_yards"])
            end = min(100, self.y + gain)
            outcome, tick = ("TOUCHDOWN" if end == 100 else "GAIN"), "run_complete_sack"
        else:
            end, outcome, tick = self.y, "INCOMPLETE", "incomplete"
        return outcome, end, self._pick("pass_target"), self._pick("pass_defender"), tick

    def _run(self, adv):
        end = self.y + _run_yards(self.rng, self.sp.sim_run_yards, adv)
        if end >= 100:
            return "TOUCHDOWN", 100, None, None, "run_complete_sack"
        if end <= 0:
            outcome, end = "SAFETY", 0
        elif self.rng.chance(self.prob["fumble"]):
            outcome = "FUMBLE_LOST"
        else:
            outcome = "GAIN" if end > self.y else ("NO_GAIN" if end == self.y else "LOSS")
        return outcome, end, None, self._pick("run_tackler"), "run_complete_sack"

    def _scrimmage(self):
        """Return whether the possession ends, including the play before a try."""
        adv = self.advantages[self.side]
        call = self._fourth_call() if self.down == 4 else "GO"
        if call == "FIELD_GOAL":
            good = self.rng.chance(_chance_at(self.prob, "field_goal", adv, self.y))
            self._emit(
                "FIELD_GOAL",
                "FIELD_GOAL_GOOD" if good else "FIELD_GOAL_MISSED",
                "K1",
                points=3 if good else 0,
                tick="punt_field_goal",
            )
            if good:
                self.pending_kick = True
            else:
                self._first_down(1 - self.side, 100 - self.y)
            return True
        if call == "PUNT":
            gross = self.rng.uniform_int(*self.ranges["punt_yards"])
            end = min(100, self.y + gross)
            self._emit(
                "PUNT",
                "TOUCHBACK" if end == 100 else "PUNTED",
                "P1",
                tick="punt_field_goal",
                end=end,
                gained=gross,
            )
            self._first_down(1 - self.side, self.spots["punt_touchback"] if end == 100 else 100 - end)
            return True
        if self.rng.chance(self._pass_ppm()):
            kind, actor = "PASS", "QB1"
            outcome, end, target, defender, tick = self._pass(adv)
        else:
            kind, actor = "RUN", "RB1"
            outcome, end, target, defender, tick = self._run(adv)
        gained = end - self.y
        first = gained >= self.t and outcome != "FUMBLE_LOST"
        if not first and self.down == 4 and outcome not in ("INTERCEPTION", "FUMBLE_LOST", "SAFETY"):
            outcome = "TURNOVER_ON_DOWNS"
        points = 6 if outcome == "TOUCHDOWN" else 2 if outcome == "SAFETY" else 0
        self._emit(
            kind,
            outcome,
            actor,
            target=target,
            defender=defender,
            tick=tick,
            end=end,
            gained=gained,
            points=points,
            first=first,
        )
        if outcome == "TOUCHDOWN":
            self.pending_try = True
        elif outcome == "SAFETY":
            self.pending_kick = True
        elif outcome in ("FUMBLE_LOST", "INTERCEPTION", "TURNOVER_ON_DOWNS"):
            self._first_down(1 - self.side, 100 - end)
        elif first:
            self._first_down(self.side, end)
            return False
        else:
            self.down += 1
            self.t -= gained
            self.y = end
            return False
        return True

    def _overtime(self):
        limit = self.sp.sim_max_plays
        for rnd in range(self.sp.sim_overtime_rounds):
            if len(self.plays) >= limit or self.points[0] != self.points[1]:
                return
            self.q, self.clock = 5 + rnd, None
            for side in (rnd % 2, 1 - rnd % 2):
                self.second = side != rnd % 2
                self._first_down(side, self.spots["overtime_start"])
                while len(self.plays) < limit:
                    if self._scrimmage():
                        if self.pending_try and len(self.plays) < limit:
                            self._try()
                        break

    def run(self):
        first_receiver = self.rng.uniform_int(0, 1)
        self.side = 1 - first_receiver
        while len(self.plays) < self.sp.sim_max_plays:
            if self.pending_try:
                self._try()
            elif self.pending_kick:
                self._kickoff()
            else:
                self._scrimmage()
            # A try is untimed, including a touchdown at 0:00. Cancel pending
            # kicks at halftime or regulation end, never an earned try.
            if self.clock == 0 and not self.pending_try:
                if self.q == 4:
                    break
                if self.q == 2:
                    self.side, self.pending_kick = first_receiver, True
                self.q, self.clock = self.q + 1, 900
        if self.spec.phase != Phase.REGULAR:
            self._overtime()
        return tuple(self.plays)


def _positions(slots):
    """Two-way players keep the position appropriate to the credited side."""
    positions = {}
    for s in slots:
        positions[s.franchise_id, s.side, s.player_id] = (s.position, s.slot)
    return positions


def box_from_plays(slots, plays) -> tuple[BoxLine, ...]:
    """Reconstruct only from replayable rows. Fourth-down sacks retain no target."""
    stats = Counter()
    positions = _positions(slots)
    order = {}
    for p in plays:
        kind, outcome = p.play_type, p.outcome
        td = outcome == "TOUCHDOWN"
        actor_side = "SPECIAL" if kind in ("PUNT", "FIELD_GOAL", "PAT", "KICKOFF") else "OFFENSE"
        expected = {
            "PASS": "QB",
            "RUN": "RB",
            "TWO_POINT": "QB",
            "PUNT": "P",
            "KICKOFF": "K",
            "FIELD_GOAL": "K",
            "PAT": "K",
        }.get(kind)
        _require(positions.get((p.possession, actor_side, p.actor)) == (expected, 1))
        target_team = p.defense if kind == "KICKOFF" else p.possession
        if p.target is not None:
            receiver = positions.get((target_team, "OFFENSE", p.target))
            _require(
                receiver is not None
                and (
                    (kind == "KICKOFF" and receiver == ("WR", 3))
                    or (kind == "PASS" and receiver[0] in ("WR", "TE", "RB"))
                )
            )
        if p.defender is not None:
            defense = positions.get((p.defense, "DEFENSE", p.defender))
            allowed = (
                ("DL", "LB", "DB")
                if kind == "RUN"
                else (("DL", "LB") if p.target is None else ("DB", "LB"))
            )
            _require(kind in ("RUN", "PASS") and defense is not None and defense[0] in allowed)

        def credit(subject, stat, value=1, *, p=p, actor_side=actor_side, target_team=target_team):
            if subject == "actor":
                team, side, player = p.possession, actor_side, p.actor
            elif subject == "target":
                team, side, player = target_team, "OFFENSE", p.target
            else:
                team, side, player = p.defense, "DEFENSE", p.defender
            _require(player is not None)
            pos, slot = positions[team, side, player]
            key = player, team, stat
            order[key] = team != slots[0].franchise_id, _ORDER.index(pos), slot, stat
            stats[key] += value

        if kind == "PASS":
            _require(p.defender is not None)
            if p.target is None:
                _require(outcome in ("SACK", "SAFETY", "TURNOVER_ON_DOWNS") and p.yards < 0)
                credit("actor", "sacked")
                credit("defender", "sacks")
                credit("defender", "tackles")
            else:
                credit("actor", "pass_att")
                if outcome == "INTERCEPTION":
                    credit("actor", "int_thrown")
                    credit("defender", "def_int")
                elif p.yards > 0:
                    credit("actor", "pass_cmp")
                    credit("actor", "pass_yds", p.yards)
                    credit("target", "rec")
                    credit("target", "rec_yds", p.yards)
                    if td:
                        credit("actor", "pass_td")
                        credit("target", "rec_td")
                    else:
                        credit("defender", "tackles")
        elif kind == "RUN":
            credit("actor", "rush_att")
            credit("actor", "rush_yds", p.yards)
            if td:
                credit("actor", "rush_td")
            else:
                credit("defender", "tackles")
                if outcome == "FUMBLE_LOST":
                    credit("actor", "fumbles_lost")
                    credit("defender", "forced_fumbles")
        elif kind in ("FIELD_GOAL", "PAT", "TWO_POINT"):
            prefix = {"FIELD_GOAL": "fg", "PAT": "xp", "TWO_POINT": "two_pt"}[kind]
            credit("actor", prefix + "_att")
            if p.points:
                credit("actor", prefix + "_made")
        elif kind == "PUNT":
            credit("actor", "punts")
            credit("actor", "punt_yds", p.yards)
        elif kind == "KICKOFF" and outcome == "RETURNED":
            credit("target", "kick_returns")
            credit("target", "kick_return_yds", p.yards)
    return tuple(BoxLine(*key, stats[key], i) for i, key in enumerate(sorted(stats, key=order.get), 1))


def _winner(spec, home, away, ot):
    if home == away:
        return (None, None) if spec.phase == Phase.REGULAR else (spec.home_franchise_id, "HIGHER_SEED")
    return (
        spec.home_franchise_id if home > away else spec.away_franchise_id,
        "OVERTIME" if ot else None,
    )


def _validate_plays(spec, plays, sp):
    home, away = spec.home_franchise_id, spec.away_franchise_id
    total = {home: 0, away: 0}
    _require(0 < len(plays) <= sp.sim_max_plays)
    previous = None
    for i, p in enumerate(plays, 1):
        _require(p.play_type in _OUTCOMES and p.outcome in _OUTCOMES[p.play_type])
        _require(p.number == i and {p.possession, p.defense} == {home, away})
        _require(0 <= p.yard_line <= 100 and 0 <= p.end_yard_line <= 100 and -99 <= p.yards <= 100)
        _require(1 <= p.quarter <= 4 + sp.sim_overtime_rounds)
        if p.quarter > 4:
            _require(p.clock is None and spec.phase != Phase.REGULAR)
        else:
            _require(p.clock is not None and 0 <= p.clock <= 900)
        if previous is None:
            _require(p.quarter == 1 and p.play_type == "KICKOFF")
        elif previous.quarter != p.quarter:
            _require(previous.quarter + 1 == p.quarter and previous.clock in (0, None))
            if p.quarter == 3:
                _require(p.play_type == "KICKOFF" and p.possession == plays[0].defense)
            if p.quarter > 4:
                _require(
                    total[home] == total[away]
                    and p.down == 1
                    and p.possession == (home if p.quarter % 2 else away)
                    and p.yard_line == sp.sim_spots["overtime_start"]
                )
        elif p.quarter <= 4:
            _require(p.clock <= previous.clock)
        is_try = p.play_type in ("PAT", "TWO_POINT")
        _require(is_try == (previous is not None and previous.outcome == "TOUCHDOWN"))
        if is_try:
            _require(
                previous.possession == p.possession
                and p.quarter == previous.quarter
                and p.clock == previous.clock
            )
        if p.play_type in ("PUNT", "FIELD_GOAL") or p.outcome == "TURNOVER_ON_DOWNS":
            _require(p.down == 4)
        if p.play_type not in ("PASS", "RUN"):
            _require(not p.first_down)
        if p.play_type == "KICKOFF":
            _require(p.quarter <= 4 and (p.target is not None) == (p.outcome == "RETURNED"))
            receiving = p.yards if p.target is not None else sp.sim_spots["kickoff_touchback"]
            _require(p.end_yard_line == 100 - receiving)
        previous = p
        if p.play_type in ("KICKOFF", "PAT", "TWO_POINT"):
            _require(
                p.down is None
                and p.distance is None
                and p.yard_line == sp.sim_spots[p.play_type.lower()]
            )
        else:
            _require(
                p.down is not None
                and 1 <= p.down <= 4
                and p.distance is not None
                and 1 <= p.distance <= 99
            )
        if p.play_type in ("PASS", "RUN"):
            _require(p.yards == p.end_yard_line - p.yard_line)
            _require(p.first_down == (p.yards >= p.distance and p.outcome != "FUMBLE_LOST"))
            _require((p.outcome == "TOUCHDOWN") == (p.end_yard_line == 100))
            _require((p.outcome == "SAFETY") == (p.end_yard_line == 0))
        _require(p.points == _POINTS.get(p.outcome, 0))
        if p.points:
            credited = p.defense if p.outcome == "SAFETY" else p.possession
            _require(p.scoring_franchise == credited)
            total[credited] += p.points
        else:
            _require(p.scoring_franchise is None)
        _require(p.home_after == total[home] and p.away_after == total[away])
    if not at_guard(len(plays), sp):
        _require(plays[-1].outcome != "TOUCHDOWN")
        if spec.phase != Phase.REGULAR and total[home] == total[away]:
            _require(plays[-1].quarter == 4 + sp.sim_overtime_rounds)
        _require(plays[-1].quarter > 4 or (plays[-1].quarter == 4 and plays[-1].clock == 0))
    return total[home], total[away]


def _slots(home, away):
    return tuple(
        s
        for team in (home, away)
        for s in sorted(team.slots, key=lambda row: (row.side, row.position, row.slot))
    )


def replay_lineups(result):
    def team(franchise_id):
        rows = tuple(s for s in result.slots if s.franchise_id == franchise_id)
        _require(rows)
        return Lineup(franchise_id, rows[0].squad_kind, rows)

    return team(result.spec.home_franchise_id), team(result.spec.away_franchise_id)


def _advantages(home, away, sp):
    _require(home.mu_off == away.mu_off and home.mu_def == away.mu_def)
    return tuple(
        adv10(a.offense, b.defense, a.mu_off, a.mu_def, sp.sim_adv_clamp_tenths)
        for a, b in ((home, away), (away, home))
    )


def simulate_game(
    spec: FixtureSpec,
    home: TeamStrength,
    away: TeamStrength,
    home_lineup: Lineup,
    away_lineup: Lineup,
    sp: SimPolicy,
    seed: int,
) -> GameLog:
    engine_version(sp)
    _validate_spec(spec)
    _require(type(seed) is int and 0 <= seed <= _SIGNED)
    _check_lineups(spec, home_lineup, away_lineup, sp)
    squads = _squad(home_lineup, sp), _squad(away_lineup, sp)
    game = _Game(spec, _advantages(home, away, sp), squads, sp, seed)
    plays = game.run()
    final = _validate_plays(spec, plays, sp)
    _require(final == tuple(game.points))
    ot = plays[-1].quarter > 4
    box = box_from_plays(_slots(home_lineup, away_lineup), plays)
    return GameLog(
        plays,
        box,
        *final,
        ot,
        *_winner(spec, *final, ot),
        play_log_sha(plays),
        box_sha(box),
        lineup_sha(home_lineup, away_lineup),
        at_guard(len(plays), sp),
    )


def validate_result(result: GameResult, sp: SimPolicy) -> None:
    """Verify the complete unpurged transport record before persistence."""
    spec = result.spec
    _validate_spec(spec)
    _require(result.id == gridiron_id("GGR", spec.id, result.revision) and result.revision >= 1)
    _require(spec.id == gridiron_id("GFX", spec.season_id, spec.week_number, spec.slot))
    prior = gridiron_id("GGR", spec.id, result.revision - 1) if result.revision > 1 else None
    _require(result.supersedes == prior and result.engine_version == engine_version(sp))
    if result.outcome != "SIMULATED":
        _require(
            (
                result.outcome == "VOIDED"
                and result.revision > 1
                and result.reason_code == "VOIDED_BY_REVIEW"
            )
            or (
                result.outcome == "RATING_UNKNOWN"
                and result.reason_code
                in ("HOME_RATING_UNKNOWN", "AWAY_RATING_UNKNOWN", "BOTH_RATINGS_UNKNOWN")
            )
        )
        _require(not (result.slots or result.plays or result.box or result.guard_reached))
        _require(
            all(
                value is None
                for value in (
                    result.seed,
                    result.home_points,
                    result.away_points,
                    result.play_count,
                    result.play_log_sha,
                    result.box_sha,
                    result.lineup_sha,
                    result.went_to_overtime,
                )
            )
        )
        expected = (
            (None, None)
            if spec.phase == Phase.REGULAR or result.outcome == "VOIDED"
            else (spec.home_franchise_id, "HIGHER_SEED_BY_VOID")
        )
        _require((result.winner_franchise_id, result.tiebreak_rule) == expected)
        return
    _require(result.reason_code is None and type(result.seed) is int and 0 <= result.seed <= _SIGNED)
    home, away = replay_lineups(result)
    _check_lineups(spec, home, away, sp)
    _require(result.slots == _slots(home, away) and result.lineup_sha == lineup_sha(home, away))
    plays = result.plays
    _require(result.play_count == len(plays) and result.guard_reached == at_guard(len(plays), sp))
    final = _validate_plays(spec, plays, sp)
    _require(final == (result.home_points, result.away_points))
    ot = plays[-1].quarter > 4
    _require(ot == result.went_to_overtime)
    _require(_winner(spec, *final, ot) == (result.winner_franchise_id, result.tiebreak_rule))
    _require(result.box and box_from_plays(result.slots, plays) == result.box)
    _require(result.box_sha == box_sha(result.box) and result.play_log_sha == play_log_sha(plays))
    _require(
        all(
            p.play_sha == play_sha(p) and 0 < len(p.description) <= 200 and len(p.rng_digest) == 16
            for p in plays
        )
    )


def build_result(
    spec: FixtureSpec,
    league_id,
    run: RatingRunResult,
    home_lineup,
    away_lineup,
    sp: SimPolicy,
    *,
    revision=1,
    supersedes=None,
) -> GameResult:
    _require(spec.week_id == run.week_id)
    rated = strengths(run)
    home, away = rated.get(spec.home_franchise_id), rated.get(spec.away_franchise_id)
    base = {
        "id": gridiron_id("GGR", spec.id, revision),
        "spec": spec,
        "revision": revision,
        "rating_run_id": run.id,
        "engine_version": engine_version(sp),
        "supersedes": supersedes,
    }
    if home is None or away is None:
        reason = (
            "BOTH_RATINGS_UNKNOWN"
            if home is away
            else ("HOME_RATING_UNKNOWN" if home is None else "AWAY_RATING_UNKNOWN")
        )
        playoff = spec.phase != Phase.REGULAR
        result = GameResult(
            **base,
            outcome="RATING_UNKNOWN",
            reason_code=reason,
            winner_franchise_id=spec.home_franchise_id if playoff else None,
            tiebreak_rule="HIGHER_SEED_BY_VOID" if playoff else None,
        )
    else:
        _require(home_lineup is not None and away_lineup is not None)
        seed = game_seed(base["engine_version"], league_id, spec.season_id, spec.week_number, spec.slot)
        log = simulate_game(spec, home, away, home_lineup, away_lineup, sp, seed)
        result = GameResult(
            **base,
            outcome="SIMULATED",
            seed=seed,
            play_count=len(log.plays),
            slots=_slots(home_lineup, away_lineup),
            **{f.name: getattr(log, f.name) for f in fields(log)},
        )
    validate_result(result, sp)
    return result


# Midpoints rounded half away from zero in tenths, P25-19. Each pair is
# centered on the synthetic two-team league. Its away advantage is opposite.
_BUCKETS = ((-200, -101), (-100, -1), (0, 0), (1, 100), (101, 200))


def _pair(sp, bucket):
    codes = ("HOM", "AWY")
    teams = [
        Franchise(gridiron_id("GFR", "CAL", c), "CAL", c, c, c, c, "#18293E", "#FFFFFF") for c in codes
    ]
    spec = FixtureSpec(
        gridiron_id("GFX", "CAL", 1, 1),
        "CAL",
        gridiron_id("GWK", "CAL", 1),
        1,
        1,
        Phase.REGULAR,
        teams[0].id,
        teams[1].id,
    )
    lineups = tuple(select_lineup(team, (), (), sp, persons_enabled=False) for team in teams)
    _check_lineups(spec, *lineups, sp)
    squads = tuple(_squad(l, sp) for l in lineups)
    midpoint = int(canonical.round_half_up(Fraction(sum(bucket), 2), 0))
    # Offense varies symmetrically, defense stays centered.
    strengths = tuple(
        TeamStrength(Fraction(70) + Fraction(x, 10), Fraction(70), Fraction(70), Fraction(70))
        for x in (midpoint, -midpoint)
    )
    return spec, _advantages(*strengths, sp), squads


def _tally(totals, points, game):
    home, away = game.points
    points[home] += 1
    points[away] += 1
    totals["games"] += 1
    totals["points"] += home + away
    totals["wins" if home > away else "losses" if home < away else "ties"] += 1
    totals["plays"] += len(game.plays)
    for p in game.plays:
        if p.play_type == "PASS":
            totals["dropbacks"] += 1
            if p.target is None:
                totals["sacks"] += 1
            else:
                totals["attempts"] += 1
                if p.yards > 0:
                    totals["completions"] += 1
        if p.outcome in ("INTERCEPTION", "FUMBLE_LOST"):
            totals["turnovers"] += 1
        elif p.play_type == "FIELD_GOAL":
            totals["field_goals"] += 1
            totals["field_goals_made"] += int(p.points > 0)
        elif p.play_type == "TWO_POINT":
            totals["two_point_attempts"] += 1
    if home == away:
        # Paired playoff continuation from the same regulation state. Do not
        # count OT plays or points twice in regulation distributions.
        game._overtime()
        totals["overtime_rounds"] += game.q - 4
        totals["higher_seed"] += int(game.points[0] == game.points[1])
    totals["guard_hits"] += int(at_guard(len(game.plays), game.sp))


def _percentile(histogram, rank):
    for value, count in sorted(histogram.items()):
        rank -= count
        if rank <= 0:
            return value
    raise ValueError("EMPTY_CALIBRATION")


def _rates(totals, histogram):
    games = totals["games"]

    def rate(key, denominator):
        if not denominator:
            return None
        return str(canonical.round_half_up(Fraction(totals[key], denominator), 6))

    return {
        "counts": {
            key: totals[key]
            for key in (
                "games",
                "points",
                "wins",
                "losses",
                "ties",
                "plays",
                "attempts",
                "completions",
                "dropbacks",
                "sacks",
                "turnovers",
                "field_goals",
                "field_goals_made",
                "two_point_attempts",
                "overtime_rounds",
                "higher_seed",
                "guard_hits",
            )
        },
        "home_win_rate": rate("wins", games),
        "home_loss_rate": rate("losses", games),
        "tie_rate": rate("ties", games),
        "points_per_team": rate("points", 2 * games),
        "points_p10": _percentile(histogram, (2 * games + 9) // 10),
        "points_p90": _percentile(histogram, (18 * games + 9) // 10),
        "plays_per_game": rate("plays", games),
        "completion_rate": rate("completions", totals["attempts"]),
        "sack_rate": rate("sacks", totals["dropbacks"]),
        "turnovers_per_game": rate("turnovers", games),
        "field_goal_rate": rate("field_goals_made", totals["field_goals"]),
        "two_point_attempts": totals["two_point_attempts"],
        "overtime_rounds": totals["overtime_rounds"],
        "higher_seed_rate": rate("higher_seed", games),
        "guard_hits": totals["guard_hits"],
    }


def calibrate(sp: SimPolicy, games: int, seed: int) -> dict:
    """Collect exact counters in bounded space with the real play loop.

    Presentation and hashing are omitted during sampling. All avatar attribution
    and clock draws are identical to a stored regular game with the same inputs.
    """
    engine = engine_version(sp)
    if type(games) is not int or games < 1 or type(seed) is not int:
        raise ValueError("INVALID_CALIBRATION")
    pooled, histogram = Counter(), Counter()
    rows = []
    wins = []
    for index, bucket in enumerate(_BUCKETS, 1):
        spec, advantages, squads = _pair(sp, bucket)
        totals, points = Counter(), Counter()
        for i in range(1, games + 1):
            value = game_seed("calibration", "CAL", str(seed), index, i)
            game = _Game(spec, advantages, squads, sp, value, audit=False)
            game.run()
            _tally(totals, points, game)
        rows.append(
            {
                "bucket": index,
                "low": bucket[0],
                "high": bucket[1],
                "home_adv10": advantages[0],
                "away_adv10": advantages[1],
                **_rates(totals, points),
            }
        )
        wins.append(totals["wins"])
        pooled.update(totals)
        histogram.update(points)

    def between(key, denominator, low, high, factor=1):
        for item in [pooled, *(row["counts"] for row in rows)]:
            den = item[denominator] * factor
            if not den or not low * den <= 100 * item[key] <= high * den:
                return False
        return True

    n = pooled["games"]
    checks = {
        "sample_size": games >= 10000,
        "home_wins_increasing": all(a < b for a, b in itertools.pairwise(wins)),
        "outer_underdog_wins": wins[0] > 0 and rows[-1]["counts"].get("losses", 0) > 0,
        "points_per_team": between("points", "games", 1400, 2600, 2),
        "plays_per_game": between("plays", "games", 14000, 22000),
        "completion_rate": between("completions", "attempts", 55, 68),
        "sack_rate": between("sacks", "dropbacks", 3, 8),
        "turnovers_per_game": between("turnovers", "games", 100, 300),
        "field_goal_rate": between("field_goals_made", "field_goals", 70, 90),
        "tie_rate": between("ties", "games", 0, 5),
        "higher_seed_rate": between("higher_seed", "games", 0, 2),
        "guard_hits": pooled["guard_hits"] == 0,
    }
    return {
        "engine": engine,
        "seed": seed,
        "games_per_bucket": games,
        "games_total": n,
        "buckets": rows,
        "pooled": _rates(pooled, histogram),
        "checks": checks,
        "passed": all(checks.values()),
    }


def calibration_markdown(report):
    """Server-side rendering of the measured synthetic distribution."""
    rate = report.get("games_per_second")
    rows = [
        "# Synthetic Gridiron calibration",
        "",
        (
            f"**{'Passed' if report['passed'] else 'Incomplete or outside targets'}** · {report['games_total']:,} games"
            f" · Seed {report['seed']} · {report['engine']}"
        ),
        "",
        (
            "Each row uses opposite advantages at a bucket midpoint rounded to the nearest tenth. "
            "The underdog checks use the two outermost buckets (P25-19)."
        ),
        "",
        "| Home / away tenths | Home wins | Losses | Ties | Mean points per team | P10 | P90 | Plays |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in [*report["buckets"], report["pooled"]]:
        label = f"{item['home_adv10']} / {item['away_adv10']}" if "bucket" in item else "All"
        rows.append(
            f"| {label} | {item['home_win_rate']} | {item['home_loss_rate']} | {item['tie_rate']} | "
            f"{item['points_per_team']} | {item['points_p10']} | {item['points_p90']} | {item['plays_per_game']} |"
        )
    rows.extend(
        [
            "",
            "| Tenths | Completions | Sacks | Turnovers/game | FG made | Two-point tries | OT rounds | Higher seed | Guard |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for item in [*report["buckets"], report["pooled"]]:
        rows.append(
            f"| {item.get('home_adv10', 'All')} | {item['completion_rate']} | {item['sack_rate']} | "
            f"{item['turnovers_per_game']} | {item['field_goal_rate']} | {item['two_point_attempts']} | "
            f"{item['overtime_rounds']} | {item['higher_seed_rate']} | {item['guard_hits']} |"
        )
    rows.extend(["", "## Acceptance checks", ""])
    rows.extend(
        f"- {'Pass' if report['checks'][key] else 'Fail'} · {key.replace('_', ' ')}"
        for key in (
            "sample_size",
            "home_wins_increasing",
            "outer_underdog_wins",
            "points_per_team",
            "plays_per_game",
            "completion_rate",
            "sack_rate",
            "turnovers_per_game",
            "field_goal_rate",
            "tie_rate",
            "higher_seed_rate",
            "guard_hits",
        )
    )
    rows.extend(
        [
            "",
            (
                "Distribution targets use regulation counts in every bucket and across all games. Rates are fractions. "
                "Turnovers count interceptions and lost fumbles. Each tie also plays out as a playoff game. "
                "The higher-seed rate counts games still tied after overtime divided by all games."
            ),
            "",
            (
                "Seeds use bucket and game numbers starting at one. "
                "The sampler keeps the same event, clock and avatar draws and skips replay formatting and hashes. "
                "Timeouts, penalties, fatigue and formations are outside this model."
            ),
        ]
    )
    if rate is not None:
        rows.extend(["", f"Measured throughput was {rate} games per second."])
    return "\n".join(rows) + "\n"
