"""One-way identities and generated display aliases for the optional league."""

import hmac
import re
from hashlib import sha256

from focus.codec import content_sha256

_ADJ = [
    "Amber",
    "Arctic",
    "Azure",
    "Brisk",
    "Bright",
    "Calm",
    "Cobalt",
    "Copper",
    "Daring",
    "Dawn",
    "Deep",
    "Drift",
    "Early",
    "Ember",
    "Golden",
    "Green",
    "Indigo",
    "Jade",
    "Lunar",
    "Neon",
    "Polar",
    "Rapid",
    "Silver",
    "Swift",
]
_NOUN = [
    "Arrow",
    "Atlas",
    "Beacon",
    "Comet",
    "Condor",
    "Crane",
    "Crest",
    "Eagle",
    "Falcon",
    "Finch",
    "Fox",
    "Harrier",
    "Hawk",
    "Kite",
    "Lynx",
    "Meteor",
    "Nova",
    "Orbit",
    "Osprey",
    "Raven",
    "Robin",
    "Spark",
    "Star",
    "Wing",
]
_JERSEYS = {
    "QB": (7,),
    "RB": (22,),
    "WR": (11, 12, 13),
    "TE": (85,),
    "OL": (70, 71, 72, 73, 74),
    "DL": (90, 91, 92, 93),
    "LB": (50, 51, 52),
    "DB": (20, 21, 23, 24),
    "K": (3,),
    "P": (4,),
}


def _join(parts):
    if not parts or any(
        type(p) is bool
        or not isinstance(p, (str, int))
        or not str(p).strip()
        or str(p) != str(p).strip()
        or "|" in str(p)
        or not str(p).isprintable()
        for p in parts
    ):
        raise ValueError("INVALID_ID_COMPONENT")
    return "|".join(map(str, parts)).encode("utf-8")


def gridiron_id(prefix, *parts):
    if not isinstance(prefix, str) or not re.fullmatch("G[A-Z]{2}", prefix):
        raise ValueError("INVALID_ID_PREFIX")
    return prefix + "-" + sha256(_join(parts)).hexdigest()


def identity_token(key: bytes, scope: str, person_id: str) -> bytes:
    if (
        not isinstance(key, bytes)
        or not key
        or not isinstance(scope, str)
        or not isinstance(person_id, str)
    ):
        raise ValueError("INVALID_IDENTITY_INPUT")
    return hmac.digest(key, _join((scope, person_id)), "sha256")


def call_sign(league_id, ordinal):
    """Ordinals are zero based. Refuse exhaustion rather than reusing a name."""
    if type(ordinal) is not int or not 0 <= ordinal < 576:
        raise ValueError("ALIAS_CAPACITY")
    salt = sha256(league_id.encode("utf-8")).digest()[0] % 24
    return f"{_ADJ[(ordinal + salt) % 24]} {_NOUN[(ordinal // 24 + salt) % 24]}"


def avatar_jersey(position, slot):
    if position not in _JERSEYS or type(slot) is not int or not 1 <= slot <= len(_JERSEYS[position]):
        raise ValueError("INVALID_SLOT")
    return _JERSEYS[position][slot - 1]


def avatar_alias(short_name, position, slot):
    avatar_jersey(position, slot)
    if not isinstance(short_name, str) or not re.fullmatch(r"[A-Za-z0-9]{1,16}", short_name):
        raise ValueError("INVALID_SHORT_NAME")
    return f"{short_name}-{position}{slot}"


def membership_receipt(snapshot_id, token, team, basis):
    if (
        not isinstance(token, bytes)
        or len(token) != 32
        or basis not in ("EFFECTIVE_ASSIGNMENT", "INFERRED_NOMINAL")
    ):
        raise ValueError("TEAM_MEMBERSHIP_UNVERIFIED")
    return content_sha256(
        {"snapshot_id": snapshot_id, "token": token.hex(), "team": team, "basis": basis}
    )


def validate_identity_policy(policy):
    if (
        policy.identity_token != "HMAC_SHA256_SCOPE_PERSON"
        or policy.privacy_alias_source != "GENERATED_CALL_SIGN"
    ):
        raise ValueError("GRIDIRON_POLICY_INVALID")
