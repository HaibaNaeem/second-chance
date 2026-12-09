"""Second Chance demo. Needs no Claude and never touches second_chance.rl.

Run:  python demo.py
"""
import os
import tempfile

import relate

import rules


def story(db, cards):
    db.execute(cards)


def show(db, title):
    print(f"\n--- {title}")
    rules.report(db)


def run(title, cards, fact, new_value=False):
    print("=" * 60)
    print(title)
    print("=" * 60)

    # A real file on disk, like second_chance.rl
    path = os.path.join(tempfile.mkdtemp(), "demo.rl")
    db = relate.connect(path)
    story(db, cards)
    show(db, "Saved plan, nothing has changed yet")
    db.close()

    # Close and reopen the file: this is what a brand-new chat does
    print("\n(program closed and reopened: the reasons are still there)")
    db = relate.connect(path)

    print(f"\n>>> Preview only: what if '{fact}' became {new_value}?")
    db.autocommit = False
    rules.set_fact(db, fact, new_value)
    show(db, "Preview")
    db.rollback()
    show(db, "After the preview (nothing was saved)")

    print(f"\n>>> For real: '{fact}' is now {new_value}")
    db.autocommit = True
    rules.set_fact(db, fact, new_value)
    show(db, "Saved change")

    print(f"\n>>> Changed back: '{fact}' is {not new_value} again")
    rules.set_fact(db, fact, not new_value)
    show(db, "Everything recovers")
    db.close()


WEDDING = """
CREATE
  (sat:Fact {name: 'Wedding is on Saturday', is_true: true}),
  (near:Fact {name: 'Hall B is near family', is_true: true}),
  (far:Fact {name: 'Hall C is too far', is_true: true}),
  (cat:Decision {name: 'Caterer X', status: 'chosen'}),
  (taste:Decision {name: 'Menu tasting', status: 'chosen'}),
  (hallB:Decision {name: 'Hall B', status: 'chosen'}),
  (hallA:Decision {name: 'Hall A', status: 'rejected'}),
  (hallC:Decision {name: 'Hall C', status: 'rejected'}),
  (cat)-[:SUPPORTED_BY]->(sat),
  (taste)-[:DEPENDS_ON]->(cat),
  (hallB)-[:SUPPORTED_BY]->(sat),
  (hallB)-[:SUPPORTED_BY]->(near),
  (hallA)-[:BLOCKED_BY]->(sat),
  (hallC)-[:BLOCKED_BY]->(sat),
  (hallC)-[:BLOCKED_BY]->(far)
"""

SOFTWARE = """
CREATE
  (off:Fact {name: 'App must work offline', is_true: true}),
  (sql:Fact {name: 'Team knows SQL', is_true: true}),
  (sqlite:Decision {name: 'Local SQLite', status: 'chosen'}),
  (sync:Decision {name: 'Custom sync engine', status: 'chosen'}),
  (tests:Decision {name: 'Sync conflict tests', status: 'chosen'}),
  (pg:Decision {name: 'PostgreSQL only', status: 'rejected'}),
  (sqlite)-[:SUPPORTED_BY]->(off),
  (sync)-[:DEPENDS_ON]->(sqlite),
  (tests)-[:DEPENDS_ON]->(sync),
  (pg)-[:BLOCKED_BY]->(off)
"""

if __name__ == "__main__":
    run("STORY 1: A WEDDING (Hall B keeps one reason, Hall C stays too far)",
        WEDDING, "Wedding is on Saturday")
    run("STORY 2: SOFTWARE (a 3-step chain: tests -> sync -> SQLite -> offline)",
        SOFTWARE, "App must work offline")
