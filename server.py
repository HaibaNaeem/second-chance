from __future__ import annotations

try:  # mcp 2.x
    from mcp.server import MCPServer as FastMCP  # type: ignore[import-not-found]
    from mcp.server.mcpserver.exceptions import ToolError  # type: ignore[import-not-found]
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError

from memory import (
    GraphValidationError,
    format_plan_report,
    list_scenarios,
    open_db,
    remove_node,
    save_decision,
    update_fact_state,
    upsert_fact,
)
from rules import DB_PATH, evaluate_plan

mcp = FastMCP(
    "Second Chance",
    instructions=(
        "Persistent decision-reason memory across chats. Whenever the user states a choice, "
        "rejection, constraint, budget/numeric threshold, or life/project change, proactively "
        "record it in the appropriate `scenario` subgraph without waiting for keywords. "
        "Always call `get_scenarios` or `show_plan` first to reuse exact fact/decision names. "
        "Order of work: (1) `save_fact` every fact BEFORE a decision uses it - numeric facts need "
        "value + threshold + op (e.g. 400, 500, '<'); (2) `record_decision` for each option. "
        "Decision statuses: 'chosen' (picked), 'rejected' (turned down), 'candidate' (kept as a "
        "possible fallback, neither picked nor turned down). An option's REQUIREMENTS go in "
        "`support_groups`; use `blocked_by` only for facts that actively stop an option. "
        "To preview a change without saving it use `what_if`; to commit it use `change_fact`. "
        "For a numeric fact always pass `value`, never `is_true`."
    ),
)


@mcp.tool()
def get_scenarios() -> str:
    """List all active decision scenarios/topics stored in memory and their node counts."""
    db = open_db(DB_PATH, read_only=True)
    try:
        rows = list_scenarios(db)
        if not rows:
            return "No scenarios stored yet."
        return "\n".join(f"- {r['scenario']} ({r['node_count']} nodes)" for r in rows)
    finally:
        db.close()


@mcp.tool()
def show_plan(scenario: str = "default") -> str:
    """
    Show all stored facts, decisions, slots, in-doubt items, and second-chance options
    for a given `scenario` (e.g., 'wedding', 'honeymoon', 'architecture').
    """
    db = open_db(DB_PATH, read_only=True)
    try:
        report = evaluate_plan(db, scenario=scenario.strip() or "default")
        return format_plan_report(report)
    finally:
        db.close()


@mcp.tool()
def save_fact(
    name: str,
    scenario: str = "default",
    is_true: bool = True,
    value: float | None = None,
    threshold: float | None = None,
    op: str | None = None,
    confirm_new: bool = False,
) -> str:
    """
    Save or update a boolean fact or numeric-threshold fact (e.g. name='Budget under 5k',
    value=4200, threshold=5000, op='<') inside a scenario. Near-duplicate names of an
    existing fact are refused so the graph stays clean.
    """
    db = open_db(DB_PATH)
    try:
        res = upsert_fact(
            db,
            name=name,
            scenario=scenario,
            is_true=is_true,
            value=value,
            threshold=threshold,
            op=op,
            confirm_new=confirm_new,
        )
        return f"Saved fact '{res['name']}' in scenario '{res['scenario']}' (is_true={res['is_true']})."
    except GraphValidationError as exc:
        raise ToolError(str(exc)) from exc
    finally:
        db.close()


@mcp.tool()
def record_decision(
    name: str,
    status: str,
    scenario: str = "default",
    slot: str | None = None,
    support_groups: list[list[str]] | None = None,
    blocked_by: list[str] | None = None,
    depends_on: list[str] | None = None,
    confirm_new: bool = False,
) -> str:
    """
    Record a decision. `status` is 'chosen' (picked), 'rejected' (turned down) or
    'candidate' (kept as a possible fallback, neither picked nor turned down).
    `slot` names a mutually exclusive choice (e.g. 'venue'); only one chosen option per slot.
    `support_groups`: the option's requirements. Each inner list is an AND-group; multiple
    inner lists are OR'd. `blocked_by`: facts that actively stop the option. `depends_on`:
    other decisions this one relies on.
    A rejected or candidate option is revived ("second chance") when the chosen option in
    its slot falls into doubt and its own requirements still hold.
    """
    db = open_db(DB_PATH)
    try:
        report = save_decision(
            db,
            name=name,
            status=status,
            scenario=scenario,
            slot=slot,
            support_groups=support_groups,
            blocked_by=blocked_by,
            depends_on=depends_on,
            confirm_new=confirm_new,
        )
        return format_plan_report(report)
    except GraphValidationError as exc:
        raise ToolError(str(exc)) from exc
    finally:
        db.close()


@mcp.tool()
def change_fact(
    name: str,
    scenario: str = "default",
    is_true: bool | None = None,
    value: float | None = None,
) -> str:
    """
    Persist a change to an existing true/false fact (`is_true`) or numeric fact (`value`;
    numeric facts take `value`, never `is_true`) and immediately report newly in-doubt
    decisions and second-chance options.
    """
    db = open_db(DB_PATH)
    try:
        report = update_fact_state(
            db,
            name=name,
            scenario=scenario,
            is_true=is_true,
            value=value,
            dry_run=False,
        )
        return format_plan_report(report)
    except GraphValidationError as exc:
        raise ToolError(str(exc)) from exc
    finally:
        db.close()


@mcp.tool()
def what_if(
    name: str,
    scenario: str = "default",
    is_true: bool | None = None,
    value: float | None = None,
) -> str:
    """
    Simulate changing a true/false fact (`is_true`) or numeric fact (`value`) WITHOUT
    saving it to disk. Simulates one fact change per call.
    """
    db = open_db(DB_PATH)
    try:
        report = update_fact_state(
            db,
            name=name,
            scenario=scenario,
            is_true=is_true,
            value=value,
            dry_run=True,
        )
        return format_plan_report(report)
    except GraphValidationError as exc:
        raise ToolError(str(exc)) from exc
    finally:
        db.close()


@mcp.tool()
def delete_item(name: str, scenario: str = "default") -> str:
    """Delete a Fact or Decision node from a scenario."""
    db = open_db(DB_PATH)
    try:
        ok = remove_node(db, name=name, scenario=scenario)
        if not ok:
            raise ToolError(f"Item '{name}' not found in scenario '{scenario}'.")
        return f"Deleted '{name}' from scenario '{scenario}'."
    finally:
        db.close()


if __name__ == "__main__":
    mcp.run()
