from __future__ import annotations

import argparse
from pathlib import Path

from memory import open_db, save_decision, upsert_fact
from rules import DB_PATH


def seed_wedding(db: object, scenario: str = "wedding") -> None:
    upsert_fact(db, "Wedding is on Saturday", scenario=scenario, is_true=True)
    upsert_fact(db, "Near family", scenario=scenario, is_true=True)
    upsert_fact(db, "Too far from airport", scenario=scenario, is_true=True)
    upsert_fact(
        db,
        "Catering budget under 5k",
        scenario=scenario,
        value=4200,
        threshold=5000,
        op="<",
    )

    # AND-group: needs BOTH Saturday AND budget under 5k
    save_decision(
        db,
        name="Caterer X",
        status="chosen",
        scenario=scenario,
        slot="caterer",
        support_groups=[["Wedding is on Saturday", "Catering budget under 5k"]],
    )
    save_decision(
        db,
        name="Menu tasting",
        status="chosen",
        scenario=scenario,
        depends_on=["Caterer X"],
    )
    save_decision(
        db,
        name="Hall A",
        status="rejected",
        scenario=scenario,
        slot="venue",
        blocked_by=["Wedding is on Saturday"],
    )
    save_decision(
        db,
        name="Hall B",
        status="chosen",
        scenario=scenario,
        slot="venue",
        support_groups=[["Near family"]],
    )
    save_decision(
        db,
        name="Hall C",
        status="rejected",
        scenario=scenario,
        slot="venue",
        blocked_by=["Wedding is on Saturday", "Too far from airport"],
    )


def seed_honeymoon(db: object, scenario: str = "honeymoon") -> None:
    upsert_fact(
        db,
        "Honeymoon budget under 3k",
        scenario=scenario,
        value=2600,
        threshold=3000,
        op="<",
    )
    upsert_fact(db, "Direct flight available", scenario=scenario, is_true=True)
    save_decision(
        db,
        name="Bali Resort",
        status="chosen",
        scenario=scenario,
        slot="destination",
        support_groups=[["Honeymoon budget under 3k", "Direct flight available"]],
    )
    save_decision(
        db,
        name="Local Cabin",
        status="rejected",
        scenario=scenario,
        slot="destination",
        blocked_by=["Honeymoon budget under 3k"],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Second Chance scenarios.")
    parser.add_argument("--reset", action="store_true", help="Recreate second_chance.rl")
    args = parser.parse_args()

    if DB_PATH.exists() and not args.reset:
        print(f"{DB_PATH.name} already exists. Pass --reset to overwrite.")
        return

    if DB_PATH.exists():
        Path(DB_PATH).unlink()

    db = open_db(DB_PATH)
    try:
        seed_wedding(db)
        seed_honeymoon(db)
        print(f"Seeded 'wedding' and 'honeymoon' scenarios into {DB_PATH}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
