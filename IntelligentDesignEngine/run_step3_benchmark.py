"""Run or deterministically reconstruct the Step 3 controlled study."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from IntelligentDesignEngine.live_llm_provider import IntegrityError, LiveError
from IntelligentDesignEngine.step3_benchmark_runner import finish


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Resume only missing calls and solve new final designs")
    mode.add_argument("--offline", action="store_true", help="Read-only replay with no HTTP or MAPDL launch")
    args = parser.parse_args(argv)
    try:
        finish(live=args.live)
    except LiveError as exc:
        print("Live transport stopped:", exc, file=sys.stderr)
        return 2
    except IntegrityError as exc:
        print("Integrity check failed:", exc, file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

