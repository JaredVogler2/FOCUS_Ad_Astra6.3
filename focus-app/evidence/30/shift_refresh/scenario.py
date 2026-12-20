"""Two successive synthetic shifts. Both cuts include every released job on 50 active lines."""

from dataclasses import replace

from focus.config import load_settings
from focus.data.fullscale_fixture import build_fleet
from focus.data.scale_fixture import CUTOFF, _mapping
from focus.policy import load_policy_set
from focus.simulation.released_fleet import check_inventory, fleet_spec
from tools.benchmark_cycle import _require
from tools.template_pair import _next_cut

NEXT = _next_cut(CUTOFF, load_policy_set(load_settings({})).planning)
PILOT = 389
PRIMARY = 135_000
SCENARIOS = ("prior", "quiet", "high")
RETRO = (1201, "B-10-00003")
WITHDRAWN = "W-1201-00001"
REISSUED = "R-1201-00001"


class Cut:
    """Source simulator only. It cannot read a plan or supply assignments."""

    synthetic = True

    def __init__(self, size, scenario):
        _require(type(size) is int and size in (PILOT, PRIMARY) and scenario in SCENARIOS)
        self.size = size
        self.scenario = scenario
        self.prior = scenario == "prior"
        self.cutoff = CUTOFF if self.prior else NEXT
        self.spec = fleet_spec(PRIMARY)
        if size == PILOT:
            self.spec = replace(self.spec, baseline_tasks=8, rework_tasks=8, horizon_days=90)
        self.fixture = build_fleet(self.spec, cutoff=self.cutoff)
        if size == PRIMARY:
            check_inventory(size, self.fixture.inventory_summary())
        self.affected = self.fixture.affected
        self.receipt = self.fixture.receipt
        self.columns = self.fixture.columns
        # The economic register outlives either active population. Keep one immutable
        # revision for the union. Only the 50 aircraft in this cut supply active work.
        aircraft = self.fixture.aircraft
        self.register = {"econ_mapping_revision": [], "econ_aircraft_mapping": []}
        _mapping(self.register, self.fixture.base, {**aircraft, 1251: aircraft[1250]})

    def iter_rows(self, name):
        if name in self.register:
            yield from self.register[name]
            return
        for source in self.fixture.iter_rows(name):
            line = source.get("LINE_NUMBER")
            if self.prior and line in (1201, 1250):
                row = dict(source)
                if line == 1250:
                    row["LINE_NUMBER"] = 1251
                for key, value in row.items():
                    if value == REISSUED:
                        row[key] = WITHDRAWN
                    elif line == 1250 and key == "EVIDENCE_REF":
                        row[key] = value.replace("1250", "1251")
                yield row
            elif not self.prior and name in ("master_task_list", "buyoff_plan", "flow_budget"):
                yield self._advance(name, source, line)
            else:
                yield source

    def _advance(self, name, source, line):
        row = dict(source)
        soi = row.get("SHOP_ORDER_IDENTIFIER", row.get("JOB_NUMBER"))
        retro = (line, soi) == RETRO
        complete = (line, soi) == (1201, "B-10-00002")
        if name == "flow_budget":
            # A duration correction changes an input to real scheduling as well as
            # the reporting row. Never infer it from the description or a timestamp.
            if retro or (self.scenario == "high" and soi.endswith("7")):
                row["CRITICAL_FLOW_MINUTES"] += 5
                row["TOTAL_LABOR_MINUTES"] += 5 * row["TOTAL_MECHANICS"]
            return row
        if complete:
            row["SHOP_ORDER_STATUS"] = "COMPLETE"
        if name == "master_task_list":
            if complete:
                row.update(ACT_START="2026-10-26T06:15:00", ACT_COMP="2026-10-26T06:35:00")
            revised = self.scenario == "high" and row["RECORD_KEY"] % 5 < 3
            if retro or revised:
                row["SHOP_ORDER_DESCRIPTION"] += " corrected"
            if retro or not (complete or revised or soi == REISSUED or line == 1250):
                # No timestamp advance for the backdated correction, even in a busy cut.
                row["LOAD_TIMESTAMP"] = "2026-10-26T05:35:00"
        return row
