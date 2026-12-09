import relate

DB = "second_chance.rl"


def set_fact(db, name, is_true):
    """Mark one fact as true or false."""
    found = list(db.execute(
        "MATCH (f:Fact {name: $name}) SET f.is_true = $value RETURN f.name AS name",
        {"name": name, "value": is_true},
    ))
    if not found:
        raise ValueError(f"No fact called '{name}'")


def in_doubt(db):
    """Chosen decisions that lost all their reasons, or depend on one that did."""
    results = {}

    # Rule 1: it had reasons, and none of them is true any more
    for row in db.execute("""
        MATCH (d:Decision {status: 'chosen'})-[:SUPPORTED_BY]->(f:Fact)
        WITH d, collect(f.name) AS reasons, collect(f.is_true) AS truths
        WHERE NOT true IN truths
        RETURN d.name AS name, reasons
    """):
        results[row["name"]] = "no longer true: " + ", ".join(row["reasons"])

    # It relies on a decision that has since been rejected
    for row in db.execute("""
        MATCH (d:Decision {status: 'chosen'})-[:DEPENDS_ON]->(x:Decision {status: 'rejected'})
        RETURN d.name AS name, x.name AS other
    """):
        results.setdefault(row["name"], f"depends on {row['other']}, now rejected")

    # Rule 2: follow DEPENDS_ON arrows, however long the chain is (*1..)
    for broken in list(results):
        for row in db.execute("""
            MATCH (d:Decision {status: 'chosen'})-[:DEPENDS_ON*1..]->(:Decision {name: $name})
            RETURN DISTINCT d.name AS name
        """, {"name": broken}):
            results.setdefault(row["name"], f"depends on {broken}")

    return results


def second_chances(db):
    """Rejected options whose every blocking reason is gone."""
    results = {}
    for row in db.execute("""
        MATCH (d:Decision {status: 'rejected'})-[:BLOCKED_BY]->(f:Fact)
        WITH d, collect(f.name) AS reasons, collect(f.is_true) AS truths
        WHERE NOT true IN truths
        RETURN d.name AS name, reasons
    """):
        results[row["name"]] = "no longer blocked by: " + ", ".join(row["reasons"])
    return results


def report(db):
    for title, results in (("IN DOUBT", in_doubt(db)),
                           ("SECOND CHANCE", second_chances(db))):
        print(title)
        if not results:
            print("  nothing")
        for name, why in sorted(results.items()):
            print(f"  {name}  ({why})")


# This part runs only when you type: python rules.py
if __name__ == "__main__":
    db = relate.connect(DB)

    print("=== Before any change ===")
    report(db)

    print("\n=== The wedding is NOT on Saturday any more ===")
    set_fact(db, "Wedding is on Saturday", False)
    report(db)

    set_fact(db, "Wedding is on Saturday", True)  # put it back
    db.close()