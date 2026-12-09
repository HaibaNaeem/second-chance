import relate

db = relate.connect("second_chance.rl")

print("CARDS (nodes)")
for row in db.execute("MATCH (n) RETURN labels(n)[0] AS type, properties(n) AS details ORDER BY type DESC"):
    print(" ", row["type"], row["details"])

print("\nARROWS (relationships)")
for row in db.execute("MATCH (a)-[r]->(b) RETURN a.name AS a, type(r) AS r, b.name AS b ORDER BY a"):
    print(f"  {row['a']}  --{row['r']}-->  {row['b']}")

db.close()