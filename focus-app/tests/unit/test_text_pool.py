"""Check bounded, exact text sharing at the dataset boundary."""

from decimal import Decimal

from focus.data.source_values import RowHasher, TextPool


def test_sharing_preserves_exact_keys_values_and_digest():
    pool = TextPool()
    key = b"SHOP_ORDER_IDENTIFIER".decode()
    values = ("SOI-01", "soi-01", "SOI-01 ", " SOI-01", "éé", "e\u0301e\u0301", "", "SOI-01")
    raw = RowHasher((key,))
    shared = RowHasher((key,))
    assert pool.share(key) is key
    for text in values:
        other_key = key.encode().decode()
        assert other_key is not key
        pooled_key = pool.share(other_key)
        assert pooled_key is key
        raw.add({other_key: text})
        pooled = pool.share(text)
        assert pooled == text
        assert pool.share(text.encode().decode()) is pooled
        shared.add({pooled_key: pooled})
    assert len(pool) == 1 + len(set(values))
    assert raw.hexdigest() == shared.hexdigest()


def test_pools_are_local_and_only_share_short_plain_strings():
    class Label(str):
        pass

    pool = TextPool()
    for value in (None, True, 0, Decimal("5.00"), b"TEAM", {}, [], Label("TEAM")):
        assert pool.share(value) is value
    short = "🛩" * TextPool.MAX_CHARS
    for size in (1, 4096):
        long = short + "x" * size
        other = long.encode().decode()
        assert long is not other
        assert pool.share(long) is long
        assert pool.share(other) is other
    assert len(pool) == 0
    copy = short.encode().decode()
    assert copy is not short
    assert pool.share(short) is short
    assert pool.share(copy) is short
    assert TextPool().share(copy) is copy
    assert len(pool) == 1


def test_high_cardinality_stops_growth_but_preserves_prior_matches():
    pool = TextPool()
    first = b"TEAM-1".decode()
    assert pool.share(first) is first
    for index in range(10 * TextPool.MAX_ENTRIES):
        text = f"unique-{index}"
        assert pool.share(text) is text
    assert len(pool) == TextPool.MAX_ENTRIES
    assert pool.share(b"TEAM-1".decode()) is first
    new = b"TEAM-2".decode()
    other = b"TEAM-2".decode()
    assert new is not other
    assert pool.share(new) is new
    assert pool.share(other) is other
    assert len(pool) == TextPool.MAX_ENTRIES
