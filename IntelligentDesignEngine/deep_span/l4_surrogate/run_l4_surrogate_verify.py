"""Wave 1B command line. Run from the project root with Python -B -X utf8."""
from __future__ import annotations

import argparse
from time import perf_counter

from .study_data import DOCS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="single-process real FEA campaign")
    mode.add_argument("--offline", action="store_true", help="verify published evidence without solving")
    parser.add_argument("--resume", action="store_true", help="verify and reuse completed campaign stages")
    parser.add_argument("--doe-only", action="store_true", help="stop after verifying the real DOE")
    args = parser.parse_args(argv)
    start = perf_counter()
    if args.run:
        from .experiments.doe import build_doe
        doe = build_doe(DOCS, resume=args.resume)
        if args.doe_only:
            print("PASS Wave 1B DOE", len(doe["records"]), "engineering_release=false")
            return 0
        from .experiments.campaign import run_study
        result = run_study(DOCS, doe, resume=args.resume)
    elif args.resume or args.doe_only:
        parser.error("--resume and --doe-only are run options")
    else:
        from .audit import verify_offline
        result = verify_offline(DOCS)
    print("PASS Wave 1B", result, f"{perf_counter()-start:.3f}s", "engineering_release=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
