from __future__ import annotations

from memory import format_plan_report, list_scenarios, open_db, update_fact_state
from rules import evaluate_plan
from seed import seed_honeymoon, seed_wedding


def main() -> None:
    db = open_db(":memory:")
    try:
        seed_wedding(db)
        seed_honeymoon(db)

        print("=== ACTIVE SCENARIOS ===")
        for sc in list_scenarios(db):
            print(f"- {sc['scenario']}: {sc['node_count']} nodes")

        print("\n=== 1. WEDDING: WHAT IF CATERING BUDGET JUMPS TO $5,800? (AND-GROUP + NUMERIC) ===")
        preview = update_fact_state(
            db,
            name="Catering budget under 5k",
            scenario="wedding",
            value=5800,
            dry_run=True,
        )
        print(format_plan_report(preview))

        print("\n=== 2. WEDDING: SAVED CHANGE — MOVE OFF SATURDAY ===")
        saved = update_fact_state(
            db,
            name="Wedding is on Saturday",
            scenario="wedding",
            is_true=False,
            dry_run=False,
        )
        print(format_plan_report(saved))

        print("\n=== 3. HONEYMOON SCENARIO REMAINS ISOLATED ===")
        hm = evaluate_plan(db, scenario="honeymoon")
        print(format_plan_report(hm))
    finally:
        db.close()


if __name__ == "__main__":
    main()
