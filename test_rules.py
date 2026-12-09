"""Checks for the two rules. Run:  python test_rules.py"""
import relate

import rules


def db_with(cards):
    db = relate.connect(":memory:")
    db.execute(cards)
    return db


def test_chain_of_four_steps():
    db = db_with("""CREATE (f:Fact {name:'f', is_true:true}),
      (a:Decision {name:'A', status:'chosen'}), (b:Decision {name:'B', status:'chosen'}),
      (c:Decision {name:'C', status:'chosen'}), (d:Decision {name:'D', status:'chosen'}),
      (a)-[:SUPPORTED_BY]->(f), (b)-[:DEPENDS_ON]->(a), (c)-[:DEPENDS_ON]->(b), (d)-[:DEPENDS_ON]->(c)""")
    assert rules.in_doubt(db) == {}
    rules.set_fact(db, "f", False)
    assert set(rules.in_doubt(db)) == {"A", "B", "C", "D"}


def test_one_good_reason_is_enough():
    db = db_with("""CREATE (x:Fact {name:'x', is_true:true}), (y:Fact {name:'y', is_true:true}),
      (h:Decision {name:'H', status:'chosen'}), (h)-[:SUPPORTED_BY]->(x), (h)-[:SUPPORTED_BY]->(y)""")
    rules.set_fact(db, "x", False)
    assert rules.in_doubt(db) == {}
    rules.set_fact(db, "y", False)
    assert set(rules.in_doubt(db)) == {"H"}


def test_rejected_needs_every_blocker_gone():
    db = db_with("""CREATE (x:Fact {name:'x', is_true:true}), (y:Fact {name:'y', is_true:true}),
      (r:Decision {name:'R', status:'rejected'}), (r)-[:BLOCKED_BY]->(x), (r)-[:BLOCKED_BY]->(y)""")
    rules.set_fact(db, "x", False)
    assert rules.second_chances(db) == {}
    rules.set_fact(db, "y", False)
    assert set(rules.second_chances(db)) == {"R"}


def test_no_reasons_means_no_alarm():
    db = db_with("""CREATE (:Decision {name:'C', status:'chosen'}), (:Decision {name:'R', status:'rejected'})""")
    assert rules.in_doubt(db) == {} and rules.second_chances(db) == {}


def test_changes_are_reversible():
    db = db_with("""CREATE (f:Fact {name:'f', is_true:true}), (d:Decision {name:'D', status:'chosen'}),
      (d)-[:SUPPORTED_BY]->(f)""")
    rules.set_fact(db, "f", False)
    assert set(rules.in_doubt(db)) == {"D"}
    rules.set_fact(db, "f", True)
    assert rules.in_doubt(db) == {}


def test_circle_does_not_hang():
    db = db_with("""CREATE (f:Fact {name:'f', is_true:false}),
      (a:Decision {name:'A', status:'chosen'}), (b:Decision {name:'B', status:'chosen'}),
      (a)-[:SUPPORTED_BY]->(f), (a)-[:DEPENDS_ON]->(b), (b)-[:DEPENDS_ON]->(a)""")
    assert set(rules.in_doubt(db)) == {"A", "B"}


def test_chosen_depending_on_rejected_is_in_doubt():
    db = db_with("""CREATE (r:Decision {name:'R', status:'rejected'}), (c:Decision {name:'C', status:'chosen'}),
      (c)-[:DEPENDS_ON]->(r)""")
    assert set(rules.in_doubt(db)) == {"C"}


def test_unknown_fact_gives_clear_error():
    db = db_with("CREATE (:Fact {name:'f', is_true:true})")
    try:
        rules.set_fact(db, "nope", False)
    except ValueError as error:
        assert "nope" in str(error)
    else:
        raise AssertionError("should have failed")


if __name__ == "__main__":
    tests = [t for name, t in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"\nAll {len(tests)} checks passed.")