"""Immutable evidence of an actual ordering conflict. Resolution never deletes it."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from focus.codec import Record
from focus.ids import PhaseKey, require_id


@dataclass(frozen=True, slots=True)
class SequenceViolation(Record):
    id: str
    work: PhaseKey
    effective_at: datetime
    trigger_kind: Literal["START", "FINISH"]
    trigger_source: Literal["EVENT", "INTERVAL"]
    trigger_id: str
    is_discretionary: bool | None
    classification: str
    graph_snapshot_id: str
    detected_at: datetime
    incomplete: tuple[PhaseKey, ...]

    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.id, "SQV")
        require_id(self.graph_snapshot_id, "SNP")
        require_id(self.trigger_id, "EVT" if self.trigger_source == "EVENT" else "AIV")
        if not self.incomplete or any(p.job.line != self.work.job.line for p in self.incomplete):
            raise ValueError("INVALID_SEQUENCE_PREREQUISITE")
        if self.effective_at > self.detected_at:
            raise ValueError("FUTURE_TRIGGER")
        options = {
            "UNCLASSIFIED": None,
            "DIRECTED": False,
            "RELIED_ON_RECORDED_COMPLETION": False,
            ("STARTED" if self.trigger_kind == "START" else "FINISHED")
            + "_WITH_KNOWN_INCOMPLETE_PREDECESSOR": True,
        }
        if (
            self.classification not in options
            or self.is_discretionary is not options[self.classification]
        ):
            raise ValueError("INVALID_SEQUENCE_CLASSIFICATION")

    @property
    def phase_id(self):
        return self.work.transport_id

    @property
    def trigger_event_id(self):
        return self.trigger_id if self.trigger_source == "EVENT" else None

    @property
    def trigger_interval_id(self):
        return self.trigger_id if self.trigger_source == "INTERVAL" else None
