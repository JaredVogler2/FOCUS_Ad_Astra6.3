#!/usr/bin/env bash
# Synthetic parity only. A missing export cannot turn this job into a skipped suite.
set -euo pipefail
export PYTHONPATH=".${PYTHONPATH:+:$PYTHONPATH}"
python -c 'from focus_native import PROTOCOL, DigestWindow, checked_ascii_group, candidate_starts, canonical_bytes, content_sha256, digest_tokens, restore_digest_tokens
from focus.native import PROTOCOL as expected
if type(PROTOCOL) is not int or PROTOCOL != expected or not __debug__:
    raise RuntimeError("NATIVE_PARITY_UNAVAILABLE")'
python -m pytest -q tests/native evidence/30/fragment_next/test_fragment.py
python -B evidence/30/native/paired30.py
