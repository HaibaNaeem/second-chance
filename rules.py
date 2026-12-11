from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "second_chance.rl"


_STOPWORDS = {"is", "on", "the", "a", "an", "of", "to", "in", "at", "for", "be", "are", "was"}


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
    Compute In Doubt and Second Chance items deterministically:
    - AND-groups (`grp`): A group is satisfied iff ALL facts in that `grp` are true.
    - Chosen decision: In Doubt if it has support groups and NONE of its AND-groups are
      satisfied, OR if it depends (via multi-hop path) on a rejected/in-doubt decision.
    - Rejected decision: Gets a Second Chance if it has blocking facts and ALL of them
      are now false. Notes if another chosen decision already holds the same `slot`.
    """
    state = fetch_graph_state(db, scenario=scenario)

    fact_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    fact_truth: dict[tuple[str, str], bool] = {}
    for f in state["facts"]:
        key = (f["scenario"], f["name"])
        fact_lookup[key] = f
        fact_truth[key] = evaluate_fact(f)

    # Group supporting facts by (scenario, decision) -> {grp_id: [fact_names]}
    support_groups: dict[tuple[str, str], dict[int, list[str]]] = {}
    for row in state["supports"]:
        key = (row["scenario"], row["decision"])
        grp = int(row["grp"])
        support_groups.setdefault(key, {}).setdefault(grp, []).append(row["fact"])

    # Group blocking facts by (scenario, decision) -> [fact_names]
    block_map: dict[tuple[str, str], list[str]] = {}
    for row in state["blocks"]:
        key = (row["scenario"], row["decision"])
        block_map.setdefault(key, []).append(row["fact"])

    # Track active chosen options per (scenario, slot)
    chosen_slots: dict[tuple[str, str], list[str]] = {}
    dec_status: dict[tuple[str, str], str] = {}
    for d in state["decisions"]:
        key = (d["scenario"], d["name"])
        dec_status[key] = d["status"]
        if d["status"] == "chosen" and d.get("slot"):
            chosen_slots.setdefault((d["scenario"], d["slot"]), []).append(d["name"])

    direct_in_doubt: dict[tuple[str, str], str] = {}

    for d in state["decisions"]:
        if d["status"] != "chosen":
            continue
        key = (d["scenario"], d["name"])
        groups = support_groups.get(key, {})
        if not groups:
            continue  # Decisions with no recorded reasons are never flagged

        any_group_satisfied = False
        failed_details: list[str] = []
        for grp_id in sorted(groups):
            facts_in_grp = groups[grp_id]
            false_facts = [fn for fn in facts_in_grp if not fact_truth.get((d["scenario"], fn), False)]
            if not false_facts:
                any_group_satisfied = True
                break
            failed_details.append(f"group {grp_id} missing: {', '.join(false_facts)}")

        if not any_group_satisfied:
            direct_in_doubt[key] = "; ".join(failed_details)

    in_doubt_results: list[dict[str, Any]] = []
    seen_in_doubt: set[tuple[str, str]] = set()

    for key, reason in direct_in_doubt.items():
        seen_in_doubt.add(key)
        in_doubt_results.append(
            {
                "scenario": key[0],
                "decision": key[1],
                "reason": reason,
                "path": [key[1]],
            }
        )

    # Propagate across multi-hop DEPENDS_ON paths
    # Sort shortest path first so the nearest root cause is reported cleanly
    sorted_deps = sorted(state["dependencies"], key=lambda r: len(r["path"]))
    for dep in sorted_deps:
        sc = dep["scenario"]
        dec_key = (sc, dep["decision"])
        root_key = (sc, dep["root"])
        if dec_status.get(dec_key) != "chosen" or dec_key in seen_in_doubt:
            continue

        if dec_status.get(root_key) == "rejected":
            seen_in_doubt.add(dec_key)
            in_doubt_results.append(
                {
                    "scenario": sc,
                    "decision": dep["decision"],
                    "reason": f"depends on rejected decision '{dep['root']}'",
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

    second_chance_results: list[dict[str, Any]] = []
    for d in state["decisions"]:
        if d["status"] != "rejected":
            continue
        sc = d["scenario"]
        key = (sc, d["name"])
        blockers = block_map.get(key, [])
        if not blockers:
            continue

        if all(not fact_truth.get((sc, fn), False) for fn in blockers):
            slot = d.get("slot")
            competing = chosen_slots.get((sc, slot), []) if slot else []
            note = (
                f"slot '{slot}' currently held by: {', '.join(competing)}"
                if competing
                else None
            )
            second_chance_results.append(
                {
                    "scenario": sc,
                    "decision": d["name"],
                    "cleared_blockers": blockers,
                    "slot": slot,
                    "competing_chosen": competing,
                    "slot_note": note,
                }
            )

    return {
        "scenario": scenario or "all",
        "facts": state["facts"],
        "decisions": state["decisions"],
        "in_doubt": in_doubt_results,
        "second_chance": second_chance_results,
    }
