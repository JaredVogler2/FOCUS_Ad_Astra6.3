"""Measure source identities in the ordinary isolated SQL worker. Never copy a source row."""

from unittest.mock import patch

from focus.data.source_store import Sources
from tools import benchmark_cycle as cycle


def worker():
    put = Sources.put_dataset
    source = cycle._source
    feeds = {}

    def capture(repo, ds, data, **kwargs):
        cycle._require(ds.name not in feeds)
        saved = put(repo, ds, data, **kwargs)
        feeds[ds.name] = [
            ds.rows_captured,
            ds.receipt_status,
            ds.query_sha,
            ds.schema_sha,
            ds.content_sha,
        ]
        return saved

    def measured(services, admission, size):
        settings = services.settings
        cycle._require(settings.mode == "fixture" and settings.role == "source" and size == 50)
        result = source(services, admission, size)
        cycle._require(len(feeds) == 46 and feeds["master_task_list"][0] == 135000)
        return dict(
            result, observed_pull={"first_pull_utc": admission["first_pull_utc"], "feeds": feeds}
        )

    with patch.object(Sources, "put_dataset", capture), patch.object(cycle, "_source", measured):
        cycle._main()


if __name__ == "__main__":
    worker()
