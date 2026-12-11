from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import relate

from rules import DB_PATH, evaluate_fact, evaluate_plan, find_similar_name, format_fact_state


class GraphValidationError(ValueError):
    """Raised when a proposed graph update violates consistency or naming rules."""


def open_db(db_path: Path | str = DB_PATH, read_only: bool = False, retries: int = 8) -> Any:
    target = ":memory:" if str(db_path) == ":memory:" else str(db_path)
    delay = 0.05
    for attempt in range(retries):
        try:
            if target == ":memory:":
                return relate.connect(target)
            return relate.connect(target, read_only=read_only)
        except Exception as exc:
            if attempt == retries - 1:
                raise RuntimeError(
                    f"Could not open Relate database at {target}: {exc}"
                ) from exc
            time.sleep(delay)
            delay = min(delay * 1.5, 0.5)


def _begin(db: Any) -> None:
    db.autocommit = False


def _commit(db: Any) -> None:
    try:
        db.commit()
    finally:
        db.autocommit = True


def _rollback(db: Any) -> None:
    try:
        db.rollback()
    finally:
        db.autocommit = True


def list_scenarios(db: Any) -> list[dict[str, Any]]:
    rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH (n)
            WHERE (n:Fact OR n:Decision)
            RETURN coalesce(n.scenario, 'default') AS scenario, count(n) AS node_count
            ORDER BY scenario
            """
        )
    ]
    return rows


def _existing_fact_names(db: Any, scenario: str) -> list[str]:
    return [
        r["name"]
        for r in db.execute(
            "MATCH (f:Fact {scenario: $s}) RETURN f.name AS name",
            {"s": scenario},
        )
    ]


def _existing_decision_names(db: Any, scenario: str) -> list[str]:
    return [
        r["name"]
        for r in db.execute(
            "MATCH (d:Decision {scenario: $s}) RETURN d.name AS name",
            {"s": scenario},
        )
    ]


def upsert_fact(
    db: Any,
    name: str,
    scenario: str = "default",
    is_true: bool = True,
    value: float | None = None,
    threshold: float | None = None,
    op: str | None = None,
    confirm_new: bool = False,
) -> dict[str, Any]:
    """Create or update a boolean or numeric-threshold Fact inside a scenario."""
    clean_name = name.strip()
    clean_scenario = scenario.strip() or "default"
    if not clean_name:
        raise GraphValidationError("Fact name cannot be empty.")

    if not confirm_new:
        similar = find_similar_name(clean_name, _existing_fact_names(db, clean_scenario))
        if similar:
            raise GraphValidationError(
                f"Fact '{clean_name}' looks like existing fact '{similar}' in scenario "
                f"'{clean_scenario}'. Reuse '{similar}' or pass confirm_new=True."
            )

    if op is not None and op not in {"<", "<=", ">", ">=", "=="}:
        raise GraphValidationError(f"Unsupported comparison operator '{op}'.")

    computed_true = bool(is_true)
    if value is not None and threshold is not None and op is not None:
        computed_true = evaluate_fact({"value": value, "threshold": threshold, "op": op})

    db.execute(
        """
        MERGE (f:Fact {name: $name, scenario: $scenario})
        SET f.is_true = $is_true,
            f.value = $value,
            f.threshold = $threshold,
            f.op = $op
        """,
        {
            "name": clean_name,
            "scenario": clean_scenario,
            "is_true": computed_true,
            "value": float(value) if value is not None else None,
            "threshold": float(threshold) if threshold is not None else None,
            "op": op,
        },
    )
    return {
        "scenario": clean_scenario,
        "name": clean_name,
        "is_true": computed_true,
        "value": value,
        "threshold": threshold,
        "op": op,
    }


def save_decision(
    db: Any,
    name: str,
    status: str,
    scenario: str = "default",
    slot: str | None = None,
    support_groups: list[list[str]] | None = None,
    blocked_by: list[str] | None = None,
    depends_on: list[str] | None = None,
    confirm_new: bool = False,
) -> dict[str, Any]:
    """
    Save or update a Decision atomically inside `scenario`:
    - Validates status, circular dependencies, unknown dependencies, and near-duplicate names
      BEFORE writing anything to the graph.
    - `support_groups`: list of AND-groups, e.g. [["Saturday", "Budget < 5k"], ["Near family"]].
    """
    clean_name = name.strip()
    clean_scenario = scenario.strip() or "default"
    clean_status = status.strip().lower()
    clean_slot = slot.strip() if slot and slot.strip() else None

    if not clean_name:
        raise GraphValidationError("Decision name cannot be empty.")
    if clean_status not in {"chosen", "rejected"}:
        raise GraphValidationError("Status must be 'chosen' or 'rejected'.")

    groups = support_groups or []
    blockers = blocked_by or []
    deps = depends_on or []

    # 1. Validate decision near-duplicates
    existing_decisions = _existing_decision_names(db, clean_scenario)
    if not confirm_new:
        sim_dec = find_similar_name(clean_name, existing_decisions)
        if sim_dec:
            raise GraphValidationError(
                f"Decision '{clean_name}' looks like existing decision '{sim_dec}' in scenario "
                f"'{clean_scenario}'. Reuse '{sim_dec}' or pass confirm_new=True."
            )

    # 2. Validate dependencies exist and do not create a cycle
    existing_dec_set = set(existing_decisions)
    for dep in deps:
        dep_clean = dep.strip()
        if dep_clean == clean_name:
            raise GraphValidationError(f"Decision '{clean_name}' cannot depend on itself.")
        if dep_clean not in existing_dec_set:
            raise GraphValidationError(
                f"Unknown dependency '{dep_clean}' in scenario '{clean_scenario}'. "
                "Save that decision first."
            )
        # Check if `dep_clean` already reaches `clean_name`
        cycle_rows = list(
            db.execute(
                """
                MATCH p = (target:Decision {name: $dep, scenario: $s})-[:DEPENDS_ON*1..]->(self:Decision {name: $self, scenario: $s})
                RETURN length(p) AS hops
                """,
                {"dep": dep_clean, "self": clean_name, "s": clean_scenario},
            )
        )
        if cycle_rows:
            raise GraphValidationError(
                f"Circular dependency refused: '{dep_clean}' already depends on '{clean_name}'."
            )

    # 3. Validate all referenced fact names for near-duplicates before writing
    existing_facts = _existing_fact_names(db, clean_scenario)
    all_referenced_facts = [fn.strip() for grp in groups for fn in grp if fn.strip()] + [
        fn.strip() for fn in blockers if fn.strip()
    ]
    if not confirm_new:
        for fn in all_referenced_facts:
            sim_fact = find_similar_name(fn, existing_facts)
            if sim_fact:
                raise GraphValidationError(
                    f"Reason '{fn}' looks like existing fact '{sim_fact}' in scenario "
                    f"'{clean_scenario}'. Reuse '{sim_fact}' or pass confirm_new=True."
                )

    # 4. Perform transactional write (replaces old outgoing edges cleanly)
    _begin(db)
    try:
        db.execute(
            """
            MERGE (d:Decision {name: $name, scenario: $scenario})
            SET d.status = $status,
                d.slot = $slot
            """,
            {
                "name": clean_name,
                "scenario": clean_scenario,
                "status": clean_status,
                "slot": clean_slot,
            },
        )
        db.execute(
            """
            MATCH (d:Decision {name: $name, scenario: $scenario})-[r:SUPPORTED_BY|BLOCKED_BY|DEPENDS_ON]->()
            DELETE r
            """,
            {"name": clean_name, "scenario": clean_scenario},
        )

        # Ensure referenced facts exist (defaulting new facts to is_true=True)
        for fn in set(all_referenced_facts):
            db.execute(
                """
                MERGE (f:Fact {name: $fn, scenario: $scenario})
                ON CREATE SET f.is_true = true
                """,
                {"fn": fn, "scenario": clean_scenario},
            )

        for grp_idx, grp_facts in enumerate(groups, start=1):
            for fn in grp_facts:
                fn_clean = fn.strip()
                if not fn_clean:
                    continue
                db.execute(
                    """
                    MATCH (d:Decision {name: $dname, scenario: $s}),
                          (f:Fact {name: $fname, scenario: $s})
                    CREATE (d)-[:SUPPORTED_BY {grp: $grp}]->(f)
                    """,
                    {"dname": clean_name, "fname": fn_clean, "s": clean_scenario, "grp": grp_idx},
                )

        for fn in blockers:
            fn_clean = fn.strip()
            if not fn_clean:
                continue
            db.execute(
                """
                MATCH (d:Decision {name: $dname, scenario: $s}),
                      (f:Fact {name: $fname, scenario: $s})
                CREATE (d)-[:BLOCKED_BY]->(f)
                """,
                {"dname": clean_name, "fname": fn_clean, "s": clean_scenario},
            )

        for dep in deps:
            dep_clean = dep.strip()
            db.execute(
                """
                MATCH (d:Decision {name: $dname, scenario: $s}),
                      (target:Decision {name: $target, scenario: $s})
                CREATE (d)-[:DEPENDS_ON]->(target)
                """,
                {"dname": clean_name, "target": dep_clean, "s": clean_scenario},
            )

        _commit(db)
    except Exception:
        _rollback(db)
        raise

    return evaluate_plan(db, scenario=clean_scenario)


def update_fact_state(
    db: Any,
    name: str,
    scenario: str = "default",
    is_true: bool | None = None,
    value: float | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """
    Update a boolean fact (`is_true`) or numeric fact (`value`) and evaluate impact.
    If `dry_run=True`, rolls back the transaction so nothing is saved (`what_if`).
    """
    clean_name = name.strip()
    clean_scenario = scenario.strip() or "default"

    rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH (f:Fact {name: $name, scenario: $s})
            RETURN f.name AS name,
                   f.is_true AS is_true,
                   f.value AS value,
                   f.threshold AS threshold,
                   f.op AS op
            """,
            {"name": clean_name, "s": clean_scenario},
        )
    ]
    if not rows:
        similar = find_similar_name(clean_name, _existing_fact_names(db, clean_scenario))
        hint = f" Did you mean '{similar}'?" if similar else ""
        raise GraphValidationError(
            f"Fact '{clean_name}' not found in scenario '{clean_scenario}'.{hint}"
        )

    current = rows[0]
    _begin(db)
    try:
        if value is not None:
            if current.get("threshold") is None or not current.get("op"):
                raise GraphValidationError(
                    f"Fact '{clean_name}' is boolean-only; pass is_true=True/False instead of value."
                )
            new_true = evaluate_fact(
                {"value": value, "threshold": current["threshold"], "op": current["op"]}
            )
            db.execute(
                """
                MATCH (f:Fact {name: $name, scenario: $s})
                SET f.value = $val, f.is_true = $is_true
                """,
                {"name": clean_name, "s": clean_scenario, "val": float(value), "is_true": new_true},
            )
        elif is_true is not None:
            db.execute(
                """
                MATCH (f:Fact {name: $name, scenario: $s})
                SET f.is_true = $is_true
                """,
                {"name": clean_name, "s": clean_scenario, "is_true": bool(is_true)},
            )
        else:
            raise GraphValidationError("Provide either `is_true` or `value` to update a fact.")

        report = evaluate_plan(db, scenario=clean_scenario)
        if dry_run:
            _rollback(db)
        else:
            _commit(db)
        report["dry_run"] = dry_run
        return report
    except Exception:
        _rollback(db)
        raise


def remove_node(db: Any, name: str, scenario: str = "default") -> bool:
    """Delete a Fact or Decision node and its attached edges in `scenario`."""
    rows = list(
        db.execute(
            """
            MATCH (n {name: $name, scenario: $s})
            WHERE n:Fact OR n:Decision
            DETACH DELETE n
            RETURN 1 AS deleted
            """,
            {"name": name.strip(), "s": scenario.strip() or "default"},
        )
    )
    return len(rows) > 0


def format_plan_report(report: dict[str, Any]) -> str:
    """Render a clean, human- and LLM-readable summary of a scenario's state."""
    lines = [f"SCENARIO: {report['scenario']}"]
    if report.get("dry_run"):
        lines[0] += " [WHAT-IF PREVIEW - NOT SAVED]"

    lines.append("FACTS:")
    if not report["facts"]:
        lines.append("  (none)")
    for f in report["facts"]:
        lines.append(f"  - {format_fact_state(f)}")

    lines.append("DECISIONS:")
    if not report["decisions"]:
        lines.append("  (none)")
    for d in report["decisions"]:
        slot_tag = f" [slot: {d['slot']}]" if d.get("slot") else ""
        lines.append(f"  - {d['name']} ({d['status']}{slot_tag})")

    lines.append("IN DOUBT:")
    if not report["in_doubt"]:
        lines.append("  (none)")
    for item in report["in_doubt"]:
        chain = " -> ".join(item["path"])
        lines.append(f"  - {item['decision']}: {item['reason']} [path: {chain}]")

    lines.append("SECOND CHANCE:")
    if not report["second_chance"]:
        lines.append("  (none)")
    for item in report["second_chance"]:
        cleared = ", ".join(item["cleared_blockers"])
        extra = f" ({item['slot_note']})" if item.get("slot_note") else ""
        lines.append(f"  - {item['decision']}: no longer blocked by [{cleared}]{extra}")

    return "\n".join(lines)
