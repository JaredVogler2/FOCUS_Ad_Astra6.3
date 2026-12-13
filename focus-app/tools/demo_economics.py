"""Build the demo's synthetic aircraft mapping and planning terms from supplied rate files."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from focus.codec import canonical_bytes, content_sha256
from focus.economics.rate_file import load_customer_map, load_rate_table, penalty_terms, scenario_row

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT / "fixtures/economics"
AS_OF = "2026-10-01T00:00:00Z"


def mapping_rows(aircraft):
    """Produce explicit mappings only in the synthetic source generator."""
    keys = sorted(aircraft)
    if len(keys) != len({line for line, _, _ in keys}):
        raise ValueError("DUPLICATE_MAPPING")
    revision = str(uuid5(NAMESPACE_URL, "focus:demo:mapping:" + content_sha256(keys)))
    rows = [
        {
            "MappingRevisionId": revision,
            "LineNumber": line,
            "CustomerCode": code,
            "MinorModel": model,
            "SourceStart": None,
            "SourceEnd": None,
            "RevisionDate": "2026-10-01",
            "ShopCompleteDate": None,
            "AssemblyLocation": None,
            "SourceContentSha256": content_sha256((line, code, model)),
            "ImportedAtUtc": AS_OF,
        }
        for line, code, model in keys
    ]
    predicate = "All synthetic demo aircraft with a supplied customer and model"
    return {
        "econ_aircraft_mapping": rows,
        "econ_mapping_revision": [
            {
                "MappingRevisionId": revision,
                "SourceName": "Synthetic aircraft register",
                "SourcePredicate": predicate,
                "QuerySha256": content_sha256(predicate),
                "ContentSha256": content_sha256(rows),
                "RowCount": len(rows),
                "ImportedAtUtc": AS_OF,
                "CoverageJson": canonical_bytes({"lines": [k[0] for k in keys]}).decode(),
                "IsCurrent": True,
            }
        ],
    }


def economics_rows(jobs):
    rates = load_rate_table(OWNER / "airline_economic_proxy.csv")
    customers = load_customer_map(OWNER / "customer_operator_map.csv")
    # Use the approved rate file as a synthetic scenario over this historical
    # test calendar. The November owner revision and SQL seed are unchanged.
    scenario = scenario_row("SYNTHETIC-OCT-2026", AS_OF, "fixture")
    terms = penalty_terms(rates, customers, scenario=scenario, include_estimates=False)
    aircraft = {(r["LINE_NUMBER"], r["CUSTOMER_CODE"], int(r["MINOR_MODEL_IDENT"])) for r in jobs}
    return {
        **mapping_rows(aircraft),
        "econ_scenario": [dict(scenario, CreatedAtUtc=AS_OF, IsActive=True)],
        "econ_term": [
            dict(term, CreatedAtUtc=AS_OF, DailyRate=format(Decimal(term["DailyRate"]), ".4f"))
            for term in terms
        ],
    }
