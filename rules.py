from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "second_chance.rl"


_STOPWORDS = {"is", "on", "the", "a", "an", "of", "to", "in", "at", "for", "be", "are", "was"}

# Decision statuses:
#   chosen    - the option we actually picked
#   rejected  - an option we turned down
#   candidate - an option we are keeping on the bench (not chosen, not turned down)
VALID_STATUSES = {"chosen", "rejected", "candidate"}


def normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def find_similar_name(
    candidate: str,
    existing: list[str],
    cutoff: float = 0.72,
) -> str | None:
    """Return a close existing name if `candidate` looks like a reworded duplicate."""
    cand_norm = normalize_text(candidate)
    if not cand_norm:
        return None

    norm_map = {normalize_text(item): item for item in existing}
    if cand_norm in norm_map:
        return None  # Exact match is valid reuse, not a near-duplicate

    cand_tokens = set(cand_norm.split())
    best_match: str | None = None
    best_score = 0.0

    for item in existing:
        item_norm = normalize_text(item)
        item_tokens = set(item_norm.split())
        diff = cand_tokens ^ item_tokens
        # "Hall A" vs "Hall B" / "Option 1" vs "Option 2": distinct labels, not rewordings
        if diff and cand_tokens - item_tokens and item_tokens - cand_tokens and all(
            len(t) == 1 or t.isdigit() for t in diff
        ):
            continue
        seq_ratio = difflib.SequenceMatcher(None, cand_norm, item_norm).ratio()
        union = cand_tokens | item_tokens
        jaccard = (len(cand_tokens & item_tokens) / len(union)) if union else 0.0
        core_c = cand_tokens - _STOPWORDS
        core_i = item_tokens - _STOPWORDS
        same_core = 1.0 if core_c and core_c == core_i else 0.0  # reworded, same content words
        score = max(seq_ratio, jaccard, same_core)
        if score >= cutoff and score > best_score:
            best_score = score
            best_match = item

    return best_match


def evaluate_fact(row: dict[str, Any]) -> bool:
    """Evaluate a Fact node (supports both boolean facts and numeric threshold facts)."""
    val = row.get("value")
    thresh = row.get("threshold")
    op = row.get("op")
    if val is not None and thresh is not None and op:
        v = float(val)
        t = float(thresh)
        if op == "<":
            return v < t
        if op == "<=":
            return v <= t
        if op == ">":
            return v > t
        if op == ">=":
            return v >= t
        if op == "==":
            return v == t
    return bool(row.get("is_true", False))


def format_fact_state(row: dict[str, Any]) -> str:
    val = row.get("value")
    thresh = row.get("threshold")
    op = row.get("op")
    if val is not None and thresh is not None and op:
        return f"{row['name']} ({val:g} {op} {thresh:g} -> {evaluate_fact(row)})"
    return f"{row['name']} ({'true' if evaluate_fact(row) else 'false'})"


def fetch_graph_state(db: Any, scenario: str | None = None) -> dict[str, Any]:
    """Read facts, decisions, support groups, blocks, and dependency paths from Relate."""
    fact_rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH (f:Fact)
            WHERE $s IS NULL OR f.scenario = $s
            RETURN f.name AS name,
                   coalesce(f.scenario, 'default') AS scenario,
                   f.is_true AS is_true,
                   f.value AS value,
                   f.threshold AS threshold,
                   f.op AS op
            ORDER BY scenario, name
            """,
            {"s": scenario},
        )
    ]

    decision_rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH (d:Decision)
            WHERE $s IS NULL OR d.scenario = $s
            RETURN d.name AS name,
                   coalesce(d.scenario, 'default') AS scenario,
                   d.status AS status,
                   d.slot AS slot
            ORDER BY scenario, name
            """,
            {"s": scenario},
        )
    ]

    support_rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH (d:Decision)-[r:SUPPORTED_BY]->(f:Fact)
            WHERE $s IS NULL OR (d.scenario = $s AND f.scenario = $s)
            RETURN d.name AS decision,
                   coalesce(d.scenario, 'default') AS scenario,
                   coalesce(r.grp, 1) AS grp,
                   f.name AS fact
            """,
            {"s": scenario},
        )
    ]

    block_rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH (d:Decision)-[:BLOCKED_BY]->(f:Fact)
            WHERE $s IS NULL OR (d.scenario = $s AND f.scenario = $s)
            RETURN d.name AS decision,
                   coalesce(d.scenario, 'default') AS scenario,
                   f.name AS fact
            """,
            {"s": scenario},
        )
    ]

    dep_rows = [
        dict(r)
        for r in db.execute(
            """
            MATCH p = (d:Decision)-[:DEPENDS_ON*1..]->(root:Decision)
            WHERE $s IS NULL OR (d.scenario = $s AND root.scenario = $s)
            RETURN d.name AS decision,
                   coalesce(d.scenario, 'default') AS scenario,
                   root.name AS root,
                   [n IN nodes(p) | n.name] AS path
            """,
            {"s": scenario},
        )
    ]

    return {
        "facts": fact_rows,
        "decisions": decision_rows,
        "supports": support_rows,
        "blocks": block_rows,
        "dependencies": dep_rows,
    }


def evaluate_plan(db: Any, scenario: str | None = None) -> dict[str, Any]:
    """
    Compute In Doubt and Second Chance items deterministically.

    Chosen decision -> IN DOUBT when:
      - it has support groups and NONE of its AND-groups is fully true, OR
      - one of its blocking facts is true, OR
      - it depends (multi-hop) on a rejected / candidate / in-doubt decision.

    Rejected or candidate decision -> SECOND CHANCE when it is still viable
    (its own support groups hold and none of its blockers is true) AND either:
      - (rejected only) it has blockers and ALL of them are now false, OR
      - it shares a `slot` with chosen decision(s) and ALL of those are in doubt.
    """
    state = fetch_graph_state(db, scenario=scenario)

    fact_truth: dict[tuple[str, str], bool] = {}
    for f in state["facts"]:
        fact_truth[(f["scenario"], f["name"])] = evaluate_fact(f)

    # (scenario, decision) -> {grp_id: [fact_names]}
    support_groups: dict[tuple[str, str], dict[int, list[str]]] = {}
    for row in state["supports"]:
        key = (row["scenario"], row["decision"])
        support_groups.setdefault(key, {}).setdefault(int(row["grp"]), []).append(row["fact"])

    # (scenario, decision) -> [blocking fact names]
    block_map: dict[tuple[str, str], list[str]] = {}
    for row in state["blocks"]:
        block_map.setdefault((row["scenario"], row["decision"]), []).append(row["fact"])

    chosen_slots: dict[tuple[str, str], list[str]] = {}
    dec_status: dict[tuple[str, str], str] = {}
    for d in state["decisions"]:
        key = (d["scenario"], d["name"])
        dec_status[key] = d["status"]
        if d["status"] == "chosen" and d.get("slot"):
            chosen_slots.setdefault((d["scenario"], d["slot"]), []).append(d["name"])

    def true_blockers(key: tuple[str, str]) -> list[str]:
        return [fn for fn in block_map.get(key, []) if fact_truth.get((key[0], fn), False)]

    def failed_groups(key: tuple[str, str]) -> list[str]:
        """[] when the decision has no groups or at least one group is fully true."""
        groups = support_groups.get(key, {})
        if not groups:
            return []
        details: list[str] = []
        for grp_id in sorted(groups):
            missing = [fn for fn in groups[grp_id] if not fact_truth.get((key[0], fn), False)]
            if not missing:
                return []
            details.append(f"group {grp_id} missing: {', '.join(missing)}")
        return details

    # --- Chosen decisions that are directly in doubt ---
    direct_in_doubt: dict[tuple[str, str], str] = {}
    for d in state["decisions"]:
        if d["status"] != "chosen":
            continue
        key = (d["scenario"], d["name"])
        parts = failed_groups(key)
        blocked = true_blockers(key)
        if blocked:
            parts.append(f"blocked by: {', '.join(blocked)}")
        if parts:
            direct_in_doubt[key] = "; ".join(parts)

    in_doubt_results: list[dict[str, Any]] = []
    seen_in_doubt: set[tuple[str, str]] = set()

    for key, reason in direct_in_doubt.items():
        seen_in_doubt.add(key)
        in_doubt_results.append(
            {"scenario": key[0], "decision": key[1], "reason": reason, "path": [key[1]]}
        )

    # --- Chain reaction across multi-hop DEPENDS_ON paths (shortest path first) ---
    for dep in sorted(state["dependencies"], key=lambda r: len(r["path"])):
        sc = dep["scenario"]
        dec_key = (sc, dep["decision"])
        root_key = (sc, dep["root"])
        if dec_status.get(dec_key) != "chosen" or dec_key in seen_in_doubt:
            continue

        root_status = dec_status.get(root_key)
        if root_status in ("rejected", "candidate"):
            seen_in_doubt.add(dec_key)
            label = "rejected decision" if root_status == "rejected" else "candidate (not chosen) decision"
            in_doubt_results.append(
                {
                    "scenario": sc,
                    "decision": dep["decision"],
                    "reason": f"depends on {label} '{dep['root']}'",
                    "path": dep["path"],
                }
            )
        elif root_key in direct_in_doubt:
            seen_in_doubt.add(dec_key)
            in_doubt_results.append(
                {
                    "scenario": sc,
                    "decision": dep["decision"],
                    "reason": f"depends on '{dep['root']}' ({direct_in_doubt[root_key]})",
                    "path": dep["path"],
                }
            )

    # --- Second chances: rejected + candidate options ---
    second_chance_results: list[dict[str, Any]] = []
    for d in state["decisions"]:
        if d["status"] not in ("rejected", "candidate"):
            continue
        sc = d["scenario"]
        key = (sc, d["name"])

        # Still viable? Its own reasons must hold and nothing may block it.
        if true_blockers(key) or failed_groups(key):
            continue

        slot = d.get("slot")
        competing = chosen_slots.get((sc, slot), []) if slot else []
        blockers = block_map.get(key, [])

        reason: str | None = None
        cleared: list[str] = []
        slot_note: str | None = None

        if d["status"] == "rejected" and blockers:
            # Rule A: every blocker that stopped it is now false.
            cleared = blockers
            reason = f"no longer blocked by [{', '.join(blockers)}]"
            if competing:
                slot_note = f"slot '{slot}' currently held by: {', '.join(competing)}"
        elif slot and competing and all((sc, c) in seen_in_doubt for c in competing):
            # Rule B: whoever holds the slot is now in doubt, and this option still works.
            reason = (
                f"slot '{slot}' holder(s) now in doubt: {', '.join(competing)}; "
                f"this option's own reasons still hold"
            )

        if reason:
            second_chance_results.append(
                {
                    "scenario": sc,
                    "decision": d["name"],
                    "status": d["status"],
                    "reason": reason,
                    "cleared_blockers": cleared,
                    "slot": slot,
                    "competing_chosen": competing,
                    "slot_note": slot_note,
                }
            )

    return {
        "scenario": scenario or "all",
        "facts": state["facts"],
        "decisions": state["decisions"],
        "in_doubt": in_doubt_results,
        "second_chance": second_chance_results,
    }
