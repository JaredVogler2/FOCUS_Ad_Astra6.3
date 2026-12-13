"""Deterministic paired and clustered estimates. Leave unidentifiable values missing."""

from collections import defaultdict
from math import ceil
from random import Random
from statistics import correlation, stdev


def mean(values):
    xs = [x for x in values if x is not None]
    return sum(xs) / len(xs) if xs else None


def ranks(values):
    groups = defaultdict(list)
    for i, x in enumerate(sorted(values), start=1):
        groups[x].append(i)
    mapping = {k: mean(group) for k, group in groups.items()}
    return [mapping[x] for x in values]


def spearman(pairs):
    data = [(a, b) for a, b in pairs if a is not None and b is not None]
    if len({a for a, _ in data}) < 2 or len({b for _, b in data}) < 2:
        return None
    return correlation(*(ranks(list(group)) for group in zip(*data)))


def quantile(values, q):
    if not values:
        return None
    return sorted(values)[max(0, ceil(len(values) * q) - 1)]


def bootstrap(values, *, seed=20261101, n=2000, clusters=None):
    """Resample whole teams or complete twin pairs as indivisible blocks."""
    data = defaultdict(list)
    labels = range(len(values)) if clusters is None else clusters
    for key, x in zip(labels, values, strict=True):
        if x is not None:
            data[key].append(float(x))
    blocks = [(sum(g), len(g)) for g in data.values()]
    result = {
        "mean": None,
        "lower": None,
        "upper": None,
        "mcse": None,
        "clusters": len(data),
        "count": sum(len(g) for g in data.values()),
    }
    if not blocks:
        return result
    result["mean"] = sum(a for a, _ in blocks) / result["count"]
    if len(blocks) < 2:
        return result
    rng = Random(seed)
    samples = []
    for _ in range(n):
        group = rng.choices(blocks, k=len(blocks))
        samples.append(sum(a for a, _ in group) / sum(b for _, b in group))
    return {
        **result,
        "lower": quantile(samples, 0.025),
        "upper": quantile(samples, 0.975),
        "mcse": stdev(samples),
    }


def paired(a, b, **kw):
    return bootstrap([x - y if None not in (x, y) else None for x, y in zip(a, b, strict=True)], **kw)


def holm(pvalues):
    result = {}
    highest = 0
    for i, (k, p) in enumerate(sorted(pvalues.items(), key=lambda r: r[1])):
        if not 0 <= p <= 1:
            raise ValueError("INVALID_PVALUE")
        highest = max(highest, p * (len(pvalues) - i))
        result[k] = min(1, highest)
    return result


def sample_size(sigma=0.51, difference=0.5):
    return max(30, ceil(2 * (1.96 + 0.842) ** 2 * sigma**2 / difference**2))
