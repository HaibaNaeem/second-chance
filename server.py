"""Second Chance: the small helper (MCP server) that Claude Desktop talks to."""
import time
from contextlib import contextmanager
from pathlib import Path

import relate
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import rules

# Full path, because Claude Desktop starts this file from a different folder
DB = str(Path(__file__).with_name("second_chance.rl"))

app = MCPServer(
    "second-chance",
    instructions=(
        "Second Chance remembers why the user chose or rejected things. "
        "Call show_plan first and reuse the exact names it returns. "
        "Save a decision only with reasons the user actually gave."
    ),
)


def connect_with_retry(tries=8, wait=0.5):
    """If another program has the file open for a moment, wait and try again."""
    for attempt in range(tries):
        try:
            return relate.connect(DB)
        except relate.exceptions.OperationalError:
            if attempt == tries - 1:
                raise ToolError("The plan file is busy. Close other programs using it and try again.")
            time.sleep(wait)


@contextmanager
def graph(write=False):
    """Open the database for one request. A write saves completely or not at all."""
    db = connect_with_retry()
    try:
        if write:
            db.autocommit = False
        yield db
        if write:
            db.commit()
    except Exception:
        if write:
            db.rollback()
        raise
    finally:
        db.close()


def set_fact(db, fact, is_true):
    """Like rules.set_fact, but lets Claude see why it failed."""
    try:
        rules.set_fact(db, fact, is_true)
    except ValueError as error:
        raise ToolError(str(error))


def check(db):
    return {"in_doubt": rules.in_doubt(db), "second_chance": rules.second_chances(db)}


@app.tool()
def show_plan() -> dict:
    """List all saved facts, decisions and the links between them."""
    with graph() as db:
        return {
            "facts": [dict(r) for r in db.execute(
                "MATCH (f:Fact) RETURN f.name AS name, f.is_true AS is_true")],
            "decisions": [dict(r) for r in db.execute(
                "MATCH (d:Decision) RETURN d.name AS name, d.status AS status")],
            "links": [dict(r) for r in db.execute(
                "MATCH (a)-[r]->(b) RETURN a.name AS start, type(r) AS link, b.name AS finish")],
        }


@app.tool()
def save_decision(
    name: str,
    status: str,
    supported_by: list[str] | None = None,
    blocked_by: list[str] | None = None,
    depends_on: list[str] | None = None,
) -> str:
    """Save or replace a decision and its reasons.

    status is 'chosen' or 'rejected'. For chosen: supported_by lists facts in its
    favour, depends_on lists other decisions it relies on. For rejected:
    blocked_by lists facts against it. A new fact is saved as true.
    Replacing a decision replaces all of its old reasons.
    """
    supported_by, blocked_by, depends_on = supported_by or [], blocked_by or [], depends_on or []
    if status not in ("chosen", "rejected"):
        raise ToolError("status must be 'chosen' or 'rejected'")
    if status == "chosen" and blocked_by:
        raise ToolError("A chosen decision cannot have blocked_by")
    if status == "rejected" and (supported_by or depends_on):
        raise ToolError("A rejected decision only takes blocked_by")

    with graph(write=True) as db:
        known = {r["name"] for r in db.execute("MATCH (d:Decision) RETURN d.name AS name")}
        for other in depends_on:
            if other == name or other not in known:
                raise ToolError(f"depends_on must name another saved decision, not '{other}'")

        for other in depends_on:
            circle = list(db.execute(
                "MATCH (:Decision {name: $other})-[:DEPENDS_ON*1..]->(:Decision {name: $name}) RETURN 1 AS x LIMIT 1",
                {"other": other, "name": name}))
            if circle:
                raise ToolError(f"'{other}' already depends on '{name}', so this would make a circle.")

        db.execute("MERGE (d:Decision {name: $name}) SET d.status = $status",
                   {"name": name, "status": status})
        db.execute("MATCH (:Decision {name: $name})-[r]->() DELETE r", {"name": name})

        for link, facts in (("SUPPORTED_BY", supported_by), ("BLOCKED_BY", blocked_by)):
            for fact in facts:
                db.execute(
                    "MATCH (d:Decision {name: $name}) "
                    "MERGE (f:Fact {name: $fact}) ON CREATE SET f.is_true = true "
                    f"MERGE (d)-[:{link}]->(f)",
                    {"name": name, "fact": fact})
        for other in depends_on:
            db.execute(
                "MATCH (d:Decision {name: $name}), (o:Decision {name: $other}) "
                "MERGE (d)-[:DEPENDS_ON]->(o)",
                {"name": name, "other": other})
    return f"Saved: {name} ({status})"


@app.tool()
def change_fact(fact: str, is_true: bool) -> dict:
    """The user says a fact really changed. Save it and report what is affected."""
    with graph(write=True) as db:
        set_fact(db, fact, is_true)
        return check(db)


@app.tool()
def what_if(fact: str, is_true: bool) -> dict:
    """Preview what a change would affect, WITHOUT saving it."""
    with graph() as db:
        db.autocommit = False  # start a draft
        try:
            set_fact(db, fact, is_true)
            return check(db)
        finally:
            db.rollback()  # throw the draft away


@app.tool()
def check_plan() -> dict:
    """What is in doubt right now, and which rejected options deserve another look?"""
    with graph() as db:
        return check(db)


if __name__ == "__main__":
    app.run()
