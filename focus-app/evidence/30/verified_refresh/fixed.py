"""Rerun the same source programs after restoring an identical synthetic scope."""

import argparse
import sys

from focus.codec import canonical_bytes

from .scope import fixed_scope
from .study import MODES, run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=MODES)
    with fixed_scope():
        result = run(parser.parse_args().arm)
    sys.stdout.buffer.write(canonical_bytes(dict(result, fixed_scope=True)) + b"\n")
