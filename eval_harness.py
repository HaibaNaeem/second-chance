from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from memory import GraphValidationError, open_db, save_decision, update_fact_state, upsert_fact
from rules import evaluate_plan


@dataclass
class EvalCase:
    name: str
    scenario: str
    setup_calls: list[tuple[str, dict[str, Any]]]
    expected_in_doubt: set[str]
    expected_second_chance: set[str]
    expect_error: bool = False


CASES = [
    EvalCase(
        name="and_group_partial_failure",
        scenario="wedding",
        setup_calls=[
            ("fact", {"name": "Wedding is on Saturday", "is_true": True}),
            ("fact", {"name": "Budget under 5k", "value": 5500, "threshold": 5000, "op": "<"}),
            (
                "decision",
                {
                    "name": "Caterer X",
                    "status": "chosen",
                    "support_groups": [["Wedding is on Saturday", "Budget under 5k"]],
                },
            ),
            ("decision", {"name": "Menu tasting", "status": "chosen", "depends_on": ["Caterer X"]}),
        ],
        expected_in_doubt={"Caterer X", "Menu tasting"},
        expected_second_chance=set(),
    ),
    EvalCase(
        name="slot_competition_second_chance",
        scenario="wedding",
        setup_calls=[
            ("fact", {"name": "Wedding is on Saturday", "is_true": False}),
            ("fact", {"name": "Near family", "is_true": True}),
            ("decision", {"name": "Hall A", "status": "rejected", "slot": "venue", "blocked_by": ["Wedding is on Saturday"]}),
            ("decision", {"name": "Hall B", "status": "chosen", "slot": "venue", "support_groups": [["Near family"]]}),
        ],
        expected_in_doubt=set(),
        expected_second_chance={"Hall A"},
    ),
    EvalCase(
        name="duplicate_fact_refusal",
        scenario="wedding",
        setup_calls=[
            ("fact", {"name": "Wedding is on Saturday", "is_true": True}),
            ("fact", {"name": "Saturday wedding", "is_true": True}),
        ],
        expected_in_doubt=set(),
        expected_second_chance=set(),
        expect_error=True,
    ),
]


def run_eval() -> None:
    passed = 0
    for case in CASES:
        db = open_db(":memory:")
        try:
            errored = False
            for kind, kwargs in case.setup_calls:
                try:
                    if kind == "fact":
                        upsert_fact(db, scenario=case.scenario, **kwargs)
                    elif kind == "decision":
                        save_decision(db, scenario=case.scenario, **kwargs)
                    elif kind == "change":
                        update_fact_state(db, scenario=case.scenario, **kwargs)
                except GraphValidationError:
                    errored = True
                    break

            if case.expect_error:
                assert errored, f"{case.name}: expected GraphValidationError"
            else:
                assert not errored, f"{case.name}: unexpected GraphValidationError"
                rep = evaluate_plan(db, scenario=case.scenario)
                got_doubt = {x["decision"] for x in rep["in_doubt"]}
                got_sc = {x["decision"] for x in rep["second_chance"]}
                assert got_doubt == case.expected_in_doubt, f"{case.name}: {got_doubt} != {case.expected_in_doubt}"
                assert got_sc == case.expected_second_chance, f"{case.name}: {got_sc} != {case.expected_second_chance}"

            passed += 1
            print(f"[PASS] {case.name}")
        finally:
            db.close()

    print(f"\nEval score: {passed}/{len(CASES)} passed")


if __name__ == "__main__":
    run_eval()
