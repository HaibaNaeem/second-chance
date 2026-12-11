"""Rule-engine tests (in-memory Relate, no files touched)."""
import pytest

from memory import GraphValidationError, open_db, remove_node, save_decision, update_fact_state, upsert_fact
from rules import evaluate_fact, evaluate_plan, find_similar_name


@pytest.fixture
def db():
    d = open_db(":memory:")
    yield d
    d.close()


def names(rows, key="decision"):
    return {r[key] for r in rows}


def test_numeric_operators():
    for op, v, t, want in [("<", 4, 5, True), ("<", 5, 5, False), ("<=", 5, 5, True),
                           (">", 6, 5, True), (">=", 4, 5, False), ("==", 5, 5, True)]:
        assert evaluate_fact({"value": v, "threshold": t, "op": op}) is want


def test_boolean_fact_fallback():
    assert evaluate_fact({"is_true": True}) is True
    assert evaluate_fact({"is_true": False}) is False


def test_similar_name_guard():
    existing = ["Wedding is on Saturday", "Hall A"]
    assert find_similar_name("Saturday wedding", existing) == "Wedding is on Saturday"
    assert find_similar_name("Wedding is on Saturday", existing) is None   # exact reuse is fine
    assert find_similar_name("Hall B", existing) is None                   # distinct label
    assert find_similar_name("Totally different", existing) is None


def test_and_group_needs_all_facts(db):
    upsert_fact(db, "Saturday", scenario="w")
    upsert_fact(db, "Budget ok", scenario="w", value=4000, threshold=5000, op="<")
    save_decision(db, "Caterer X", "chosen", scenario="w", support_groups=[["Saturday", "Budget ok"]])
    assert evaluate_plan(db, "w")["in_doubt"] == []
    rep = update_fact_state(db, "Budget ok", scenario="w", value=5800)
    assert names(rep["in_doubt"]) == {"Caterer X"}


def test_or_groups_any_group_suffices(db):
    upsert_fact(db, "Near family", scenario="w")
    upsert_fact(db, "Cheap", scenario="w", is_true=False)
    save_decision(db, "Hall B", "chosen", scenario="w", support_groups=[["Near family"], ["Cheap"]])
    assert evaluate_plan(db, "w")["in_doubt"] == []
    rep = update_fact_state(db, "Near family", scenario="w", is_true=False)
    assert names(rep["in_doubt"]) == {"Hall B"}


def test_multihop_path(db):
    upsert_fact(db, "F", scenario="w")
    save_decision(db, "Caterer X", "chosen", scenario="w", support_groups=[["F"]])
    save_decision(db, "Menu tasting", "chosen", scenario="w", depends_on=["Caterer X"])
    rep = update_fact_state(db, "F", scenario="w", is_true=False)
    paths = {x["decision"]: x["path"] for x in rep["in_doubt"]}
    assert paths["Menu tasting"] == ["Menu tasting", "Caterer X"]


def test_second_chance_needs_all_blockers_cleared_and_flags_slot(db):
    upsert_fact(db, "Saturday", scenario="w", is_true=False)
    upsert_fact(db, "Far", scenario="w", is_true=True)
    upsert_fact(db, "Near family", scenario="w")
    save_decision(db, "Hall A", "rejected", scenario="w", slot="venue", blocked_by=["Saturday"])
    save_decision(db, "Hall C", "rejected", scenario="w", slot="venue", blocked_by=["Saturday", "Far"])
    save_decision(db, "Hall B", "chosen", scenario="w", slot="venue", support_groups=[["Near family"]])
    sc = evaluate_plan(db, "w")["second_chance"]
    assert names(sc) == {"Hall A"}
    assert sc[0]["competing_chosen"] == ["Hall B"]


def test_scenarios_are_isolated(db):
    upsert_fact(db, "Budget", scenario="a", value=1, threshold=5, op="<")
    upsert_fact(db, "Budget", scenario="b", value=9, threshold=5, op="<")
    save_decision(db, "Plan", "chosen", scenario="a", support_groups=[["Budget"]])
    save_decision(db, "Plan", "chosen", scenario="b", support_groups=[["Budget"]])
    assert evaluate_plan(db, "a")["in_doubt"] == []
    assert names(evaluate_plan(db, "b")["in_doubt"]) == {"Plan"}


def test_dry_run_does_not_persist(db):
    upsert_fact(db, "F", scenario="w")
    save_decision(db, "D", "chosen", scenario="w", support_groups=[["F"]])
    preview = update_fact_state(db, "F", scenario="w", is_true=False, dry_run=True)
    assert names(preview["in_doubt"]) == {"D"}
    assert evaluate_plan(db, "w")["in_doubt"] == []


def test_validation_errors(db):
    upsert_fact(db, "F", scenario="w")
    save_decision(db, "A", "chosen", scenario="w")
    save_decision(db, "Bee", "chosen", scenario="w", depends_on=["A"])
    with pytest.raises(GraphValidationError):          # cycle
        save_decision(db, "A", "chosen", scenario="w", depends_on=["Bee"])
    with pytest.raises(GraphValidationError):          # unknown dependency
        save_decision(db, "Cee", "chosen", scenario="w", depends_on=["Nope"])
    with pytest.raises(GraphValidationError):          # bad status
        save_decision(db, "Dee", "maybe", scenario="w")
    with pytest.raises(GraphValidationError):          # numeric update on boolean fact
        update_fact_state(db, "F", scenario="w", value=3)


def test_remove_node(db):
    upsert_fact(db, "F", scenario="w")
    assert remove_node(db, "F", scenario="w") is True
    assert remove_node(db, "F", scenario="w") is False
