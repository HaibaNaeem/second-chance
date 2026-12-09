import os
import shutil
import sys
import relate

DB = "second_chance.rl"

# Never wipe a saved plan by accident
if os.path.exists(DB) and "--reset" not in sys.argv:
    sys.exit("second_chance.rl already exists. To wipe it and reload the demo, run: python seed.py --reset")

# Start fresh, so running this twice does not make duplicates
for path in (DB, DB + ".lock"):
    if os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)

db = relate.connect(DB)

# One statement that makes all the cards, then all the arrows
db.execute("""
CREATE
  (sat:Fact    {name: 'Wedding is on Saturday', is_true: true}),
  (near:Fact   {name: 'Hall B is near family', is_true: true}),
  (cousin:Fact {name: 'Photographer is family', is_true: true}),
  (far:Fact    {name: 'Hall C is too far', is_true: true}),

  (cat:Decision   {name: 'Caterer X', status: 'chosen'}),
  (taste:Decision {name: 'Menu tasting', status: 'chosen'}),
  (hallB:Decision {name: 'Hall B', status: 'chosen'}),
  (photo:Decision {name: 'Cousin as photographer', status: 'chosen'}),
  (hallA:Decision {name: 'Hall A', status: 'rejected'}),
  (hallC:Decision {name: 'Hall C', status: 'rejected'}),

  (cat)-[:SUPPORTED_BY]->(sat),
  (taste)-[:DEPENDS_ON]->(cat),
  (hallB)-[:SUPPORTED_BY]->(sat),
  (hallB)-[:SUPPORTED_BY]->(near),
  (photo)-[:SUPPORTED_BY]->(cousin),
  (hallA)-[:BLOCKED_BY]->(sat),
  (hallC)-[:BLOCKED_BY]->(sat),
  (hallC)-[:BLOCKED_BY]->(far)
""")

# Read the arrows back to check them
for row in db.execute("""
    MATCH (a)-[r]->(b)
    RETURN a.name AS start, type(r) AS arrow, b.name AS finish
    ORDER BY start, finish
"""):
    print(f"{row['start']}  --{row['arrow']}-->  {row['finish']}")

db.close()
