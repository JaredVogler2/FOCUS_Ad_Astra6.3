"""Profile only the first decoder run of the one-aircraft synthetic volume trial."""

import cProfile
import pstats
from collections import Counter
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.engine.max.optimizer.greedy import Decoder


def main():
    trial = import_module("evidence.15.volume_trial")
    original = Decoder.run
    profile = cProfile.Profile()
    profiled = False

    def targeted(self):
        nonlocal profiled
        start = monotonic()
        if profiled:
            result = original(self)
        else:
            result = profile.runcall(original, self)
            profiled = True
        elapsed = monotonic() - start
        reasons = Counter(
            ":".join(s.split(":")[:2]).strip() if s.startswith("NO_FEASIBLE") else s.split(":")[0]
            for s in result.deferred.values()
        )
        print(
            "decode_elapsed_s",
            elapsed,
            "attempts",
            result.attempts,
            "placed",
            len(result.placements),
            "materials",
            len(result.milestones),
            "deferred",
            len(result.deferred),
            "reasons",
            reasons.most_common(24),
            flush=True,
        )
        print(
            "shift_count",
            len(self.ctx.shifts),
            "team_sizes",
            Counter(
                (pool.team, len(self.ctx.pool_members(pool.id))) for pool in self.ctx.pools.values()
            ),
            flush=True,
        )
        return result

    with patch.object(Decoder, "run", targeted), TemporaryDirectory() as directory:
        result = trial.run(Path(directory), 1, 4500, 3000, 100, "interwoven")
        print(canonical_bytes(result).decode(), flush=True)
    pstats.Stats(profile).strip_dirs().sort_stats("cumulative").print_stats(35)


if __name__ == "__main__":
    main()
