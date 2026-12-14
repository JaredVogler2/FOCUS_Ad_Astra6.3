"""Plan decoding depends on storage readers. Candidate hashing stays independent."""

from focus.data.dense_snapshot import _Reader, framed_blocks


class _PlanReader(_Reader):
    """Consume the whole stream, even for a lookup of only incumbent facts."""

    # Compare the complete canonical spelling of a bounded group at a time.
    # Each publication also receives the independent, fully typed byte check.
    _group_plan_rows = True

    def __init__(self, wire, start, batch, incumbent_only, *, publication, frame_bytes, max_items):
        super().__init__(wire, set(), batch, source=framed_blocks(wire, start, frame_bytes))
        self.incumbent_only = incumbent_only
        self.item_limit = max_items
        # Descend through these mappings to bound each individual row.
        self.branches = {(), ("receipt",)}
        if publication:
            self.branches = {(), ("plan",), ("plan", "receipt"), ("labels",), ("incumbent",)}
        self.branches.update(p[:i] for p in self.paths for i in range(len(p)))

    def _retain(self, path):
        return not self.incumbent_only or not path or path[0] == "incumbent"
