"""Step 3B sealed benchmark. Online access requires an explicit mode."""
import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from IntelligentDesignEngine.step3b_runner import double_smoke, ll, run_case


def main(argv=None):
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group(required=True)
    for name in ("smoke","live","offline"):
        group.add_argument("--"+name, action="store_true")
    p.add_argument("--supplement",action="store_true",help="Verify the separately sealed follow-up with --offline")
    p.add_argument("--case", help="Explicit trial ID for leg 2")
    p.add_argument("--arm", choices=("B1-Direct","B4-Cold"), default="B4-Cold")
    p.add_argument("--repeat", type=int, choices=(1,2,3), default=1)
    args = p.parse_args(argv)
    if args.supplement and (not args.offline or args.case):
        p.error("Supplementary evidence requires --offline without --case")
    if args.smoke and args.case:
        p.error("Smoke is isolated from trial mode")
    try:
        if args.supplement:
            from IntelligentDesignEngine._step3b_publication import replay_supplement
            print(ll.encode(replay_supplement()).decode())
            return 0
        if args.case:
            row = run_case(args.case, args.arm, args.repeat, live=args.live)
            print(ll.encode(dict(arm=args.arm, seals=row["transcript_seals"], engineering_release=False,
                                 passed=row.get("passed",row.get("observation",{}).get("passed")))).decode())
            return 0
        if not args.smoke:
            from IntelligentDesignEngine._step3b_publication import execute
            print(ll.encode(execute(live=args.live)).decode())
            return 0
        result = double_smoke(live=True)
        print(ll.encode(result).decode())
        return 0 if result["records"]["smoke_text"]["ok"] else 2
    except Exception as exc:
        print("Step 3B stopped safely", type(exc).__name__)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())

