"""Persist exact workforce facts without encoding composite map keys as text."""

from dataclasses import fields


def workforce_document(facts):
    """Numeric/date tuples remain typed arrays. Naive wall clocks retain their source zone."""
    doc = {f.name: getattr(facts, f.name) for f in fields(facts)}
    doc["by_native"] = [
        (ns, native, person) for (ns, native), person in sorted(facts.by_native.items())
    ]
    doc["attendance"] = [facts.attendance[key] for key in sorted(facts.attendance)]
    assignments = []
    for row in facts.assignments:
        item = {f.name: getattr(row, f.name) for f in fields(row)}
        for key in ("raw_from", "raw_to"):
            if item[key] is not None:
                item[key] = item[key].isoformat()
        assignments.append(item)
    doc["assignments"] = assignments
    return doc


def qualifications_document(facts):
    """Keep native person and certificate distinct even when their text contains delimiters."""
    doc = {f.name: getattr(facts, f.name) for f in fields(facts)}
    doc["revocations"] = [
        (person, cert, windows) for (person, cert), windows in sorted(facts.revocations.items())
    ]
    return doc
