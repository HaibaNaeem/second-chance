"""Print stored scenarios from the Second Chance database (read-only)."""
import argparse
import sys

from memory import format_plan_report, list_scenarios, open_db
from rules import DB_PATH, evaluate_plan


def main() -> int:
    p = argparse.ArgumentParser(description="Show Second Chance scenarios.")
    p.add_argument("scenario", nargs="?", help="Scenario name (default: all scenarios)")
    p.add_argument("--db", default=str(DB_PATH), help="Path to the .rl database")
    args = p.parse_args()

    try:
        db = open_db(args.db, read_only=True)
    except RuntimeError as exc:
        print(f"{exc}\nTip: run `python seed.py --reset` first.", file=sys.stderr)
        return 1
    try:
        targets = [args.scenario] if args.scenario else [r["scenario"] for r in list_scenarios(db)]
        if not targets:
            print("No scenarios stored yet.")
        for sc in targets:
            print(format_plan_report(evaluate_plan(db, scenario=sc)))
            print()
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
