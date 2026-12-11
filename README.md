# Second Chance

**An AI assistant that remembers *why* you decided things, so when facts change it can tell you what to rethink—and which rejected options deserve a second chance.**

Built for the **Relate by Neo4j Hackathon 2026** (*"Context, Connected"*).

---

## The Problem

AI assistants remember *what* you decided, but rarely *why*. Suppose you reject **Hall A** because the wedding is on Saturday, and later move the wedding to Sunday. A plain chat history still treats Hall A as dead—and keeps trusting **Caterer X**, who was only available on Saturday, along with downstream tasks like the menu tasting.

## What Second Chance Does

Second Chance is a **Truth Maintenance System (TMS)** exposed as an **MCP (Model Context Protocol) server** (`server.py`) backed by an embedded **[Relate](https://relatedb.ai/docs/get-started/python/) graph database** (`second_chance.rl`).

Instead of relying on an LLM to guess which prior choices broke when constraints shift, Second Chance stores facts, decisions, slots, and AND/OR reasons as a live dependency graph and deterministically traverses the graph whenever a fact changes:

1. **In Doubt (`IN DOUBT`):** Which `chosen` decisions lost their supporting conditions—including multi-hop downstream decisions (`Caterer X -> Menu tasting`), no matter how many steps away?
2. **Second Chance (`SECOND CHANCE`):** Which `rejected` (or `candidate`) options now have all of their required conditions satisfied—and which exclusive role (`slot`) they compete for?

### Example Cascade

When `Wedding is on Saturday` flips to `False`:

```text
IN DOUBT
  Caterer X     (broken support: Wedding is on Saturday)
  Menu tasting  (depends on Caterer X)
SECOND CHANCE
  Hall A        (slot: venue | all support groups satisfied — currently filled by Hall B)
```

---

## Key Capabilities (v2)

| Feature | How It Works |
| :--- | :--- |
| **Isolated Scenarios** | Every `Fact` and `Decision` belongs to a `scenario` (e.g., `wedding`, `honeymoon`, `launch`), keeping separate projects isolated inside one `second_chance.rl` file. |
| **AND/OR Support Groups** | `support_groups=[["Saturday", "Budget < 5k"], ["Near family"]]` — all facts inside a group must hold (**AND**), while any single group holding is enough (**OR**). |
| **Numeric Threshold Facts** | Facts support `value`, `threshold`, and `op` (`<`, `<=`, `>`, `>=`, `==`, `!=`). Updating `value` (e.g., `4500 -> 5800` against `< 5000`) automatically flips truth evaluation and triggers cascades. |
| **Exclusive Slots** | Mutually exclusive roles (`venue`, `caterer`, `hosting`). Second-chance options indicate whether their slot is currently occupied by an active decision. |
| **Multi-Hop Dependency Chains** | Decisions can depend on upstream decisions (`depends_on`), propagating `IN DOUBT` across arbitrary chain depths (`A -> B -> C`). |
| **Non-Destructive `what_if`** | Previews full cascade impacts inside a Relate transaction (`autocommit=False`) and calls `rollback()`, leaving `second_chance.rl` completely untouched. |
| **Validation & Duplicate Guards** | Blocks circular dependencies, unknown references, and fuzzy/stopword-normalized duplicate names (`"Saturday wedding"` vs. `"Wedding is on Saturday"`) while preserving distinct labeled options (`"Hall A"` vs. `"Hall B"`). |

---

## Graph Architecture & Why Relate

Tracing cascading consequences across arbitrary dependency depths (`(d)-[:DEPENDS_ON*1..]->(x)`) is a native graph problem. Second Chance models decisions in Relate's single-file embedded store (`second_chance.rl`) with zero external database server or cloud setup:

* **Nodes:** `Fact` (`name`, `scenario`, `is_true`, `value`, `threshold`, `op`) and `Decision` (`name`, `scenario`, `status` [`chosen` | `rejected` | `candidate`], `slot`)
* **Relationships:**
  * `SUPPORTED_BY` (with `group_id` encoding AND/OR support groups)
  * `BLOCKED_BY` (explicit blocker facts)
  * `DEPENDS_ON` (decision-to-decision chains)
* **Reversible & Stateless Flags:** Nothing is permanently marked "in doubt" on disk; doubt and second-chance states are recomputed deterministically from current fact truth values on every query, making every change cleanly reversible.

---

### Why a Graph Database Beats Claude’s Built-In Memory & Flat Databases

Claude’s native memory (and standard key-value or SQLite-style stores) saves **flat facts**—like *"User rejected Hall A"* or *"Budget is $4,500."* It works well for recalling isolated preferences, but it breaks down when decisions depend on shifting constraints:

| Capability | Claude’s Native Memory / Flat DB | Second Chance + Relate Graph |
| :--- | :--- | :--- |
| **What it stores** | Isolated summaries and past outcomes (*"Hall A was rejected"*). | Typed `Fact` and `Decision` nodes connected by causal edges (`SUPPORTED_BY`, `BLOCKED_BY`, `DEPENDS_ON`). |
| **When a constraint changes** | Relies on LLM guesswork over long chat histories, often missing downstream side effects. | Runs deterministic Cypher traversals across multi-hop `DEPENDS_ON` chains to flag every affected choice `IN DOUBT`. |
| **Reviving rejected ideas** | Rejected options stay buried twenty messages up in the transcript unless the user manually reminds Claude. | Automatically surfaces `SECOND CHANCE` candidates the instant their blockers flip `false` or their `AND`/`OR` support groups become satisfied. |
| **Hypothetical `"What if?"` checks** | Testing a change risks polluting conversation context or mutating saved state. | Uses Relate’s Python transaction lifecycle (`autocommit=False` + `rollback()`) to simulate full plan cascades without touching disk. |
| **Setup & Latency** | External graph servers require Docker/cloud setup and network round-trips on every tool call. | Runs in-process inside the MCP server via `relate-db`—zero external servers, sub-millisecond local Cypher queries, and minimal token overhead. |

In short: **reasoning about why a choice is valid is a graph traversal problem, not a text-search problem.** Relate brings Neo4j’s Cypher pattern matching directly inside our Python MCP server with zero infrastructure overhead.

---

### Storage Mode: Why Single-File (`second_chance.rl`)?

Relate supports three storage modes: **in-memory (`:memory:`)**, **directory store**, and **single-file store (`second_chance.rl`)**. Second Chance deliberately uses **single-file mode** (`second_chance.rl`):

* **Why not In-Memory (`:memory:`)?**
  Claude Desktop restarts MCP server subprocesses between sessions and crashes. An in-memory graph vanishes the moment the process exits, defeating Second Chance’s core purpose of reconstructing plan context and dependency chains across separate conversations.
* **Why not Directory Mode?**
  Directory mode spreads snapshots and write-ahead logs (WAL) across multiple Parquet/JSON files inside a folder. That adds multi-file clutter to a lightweight local MCP setup and makes sharing, backing up, or inspecting a user’s decision graph error-prone if a file is separated from its folder.
* **Why Single-File Mode (`second_chance.rl`)?**
  * **True cross-session persistence in one artifact:** The snapshot, catalog, and write-ahead log live inside a single portable `.rl` file on disk—giving us SQLite-like simplicity for connected graph data.
  * **Atomic `what_if` rollbacks:** Combined with `relate-db`’s transaction controls (`autocommit=False` and `rollback()`), `second_chance.rl` stays strictly protected during hypothetical simulations while committing real updates durably.
  * **Zero-friction portability & inspection:** Users (and hackathon judges) can inspect, copy, version, or reset the entire persistent decision graph by pointing to a single file (`./second_chance.rl`) with no external daemon or folder management.

## MCP Tools Exposed to Claude (`server.py`)

Second Chance works with both `mcp` 1.x (`FastMCP`) and `mcp` 2.x (`MCPServer`) and includes proactive server instructions so Claude records constraints, choices, rejections, and changes naturally without special trigger keywords.

| Tool | Purpose |
| :--- | :--- |
| `get_scenarios()` | List all scenarios and node counts in `second_chance.rl` |
| `show_plan(scenario)` | Display all facts, decisions, `IN DOUBT` items, and `SECOND CHANCE` options |
| `save_fact(name, scenario, is_true, value, threshold, op, confirm_new)` | Save a boolean or numeric threshold fact with duplicate detection |
| `record_decision(name, status, scenario, slot, support_groups, blocked_by, depends_on, confirm_new)` | Record a `chosen`, `rejected`, or `candidate` decision with AND/OR reasons and dependencies |
| `change_fact(name, scenario, is_true, value)` | Persist a fact change in a transaction and return the full impact cascade |
| `what_if(name, scenario, is_true, value)` | Simulate a fact change via rolled-back transaction without saving |
| `delete_item(name, scenario)` | Delete a fact or decision node from a scenario |

---

## Quickstart & Verification (No Claude Required — 1 Minute)

Requires **Python 3.10+**.

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# 2. Install dependencies (relate-db, mcp, pytest)
pip install -r requirements.txt

# 3. Seed the sample scenarios ('wedding' and 'honeymoon') into second_chance.rl
python seed.py --reset

# 4. Run all 21 unit & MCP server tests
python -m pytest -q

# 5. Run the 3-scenario evaluation harness
python eval_harness.py

# 6. Run the end-to-end walkthrough and inspect the saved database
python demo.py
python show.py wedding
```

---

## Connecting to Claude Desktop

1. Install [Claude Desktop](https://claude.com/download) and open it once so its configuration directory exists.
2. In your activated `.venv`, run:
   ```bash
   python connect.py
   ```
   Copy the generated JSON configuration (with your absolute Python and `server.py` paths) into `claude_desktop_config.json` (*Settings → Developer → Edit Config*).
3. Fully restart Claude Desktop (quit from Task Manager / system tray and reopen).
4. Start a chat and try:
   * *"Show me my wedding plan."*
   * *"What if the wedding moves off Saturday? Don't save anything yet."*
   * *"Okay, move the wedding to Sunday for real. What falls in doubt and what gets a second chance?"*
   * *"Our catering budget just jumped to $5,800—update the plan and show what survives."*

---

## Repository Structure

| File | Purpose |
| :--- | :--- |
| `rules.py` | Pure deterministic rule engine (AND/OR evaluation, numeric ops, transitive cascades, fuzzy duplicate detection) |
| `memory.py` | Validated transactional Relate storage (`autocommit`, `commit()`, `rollback()` for `what_if`) |
| `server.py` | MCP server exposing the 7 tools and proactive agent instructions (`mcp` 1.x & 2.x compatible) |
| `seed.py` | Populates `second_chance.rl` with the `wedding` and `honeymoon` demo scenarios |
| `second_chance.rl` | Pre-seeded persistent Relate graph database ready for inspection |
| `demo.py` | End-to-end walkthrough demonstrating cascades, persistence, and reversibility |
| `eval_harness.py` | Automated evaluation harness verifying partial failure, slot competition, and duplicate refusal |
| `show.py` | CLI viewer to inspect any or all scenarios in `second_chance.rl` |
| `connect.py` | Outputs the `claude_desktop_config.json` snippet with local absolute paths |
| `test_rules.py` | Unit tests for rule evaluation, cascades, and guards |
| `test_server.py` | Integration tests for MCP tool functions, rollbacks, and error handling |

---

## Known Limitations & Honest Scope

* **Positive support evaluation:** Support groups evaluate whether linked facts hold (`is_true == True`); inverse conditions are modeled via complementary facts or numeric operators (`<` vs. `>=`) rather than unary `NOT` edges.
* **Advisory second chances:** When a chosen option falls `IN DOUBT`, competing options in the same `slot` are surfaced as `SECOND CHANCE` recommendations for the user/agent to approve rather than auto-promoting silently.
* **Heuristic duplicate matching:** Fuzzy + stopword token matching catches rewordings like `"Saturday wedding"` vs. `"Wedding is on Saturday"`, though semantically equivalent phrases with completely different vocabulary rely on the LLM checking `show_plan` first.
* **Local single-user store:** Uses an embedded local `.rl` file with no multi-user auth, cloud sync, or point-in-time version history.

---

## AI Assistance Disclosure

Built for the Relate by Neo4j Hackathon 2026. The project architecture, problem framing, test scenarios, Windows setup, and Claude Desktop integration were designed and verified by the author, with Claude used as a coding assistant for implementation, refactoring, and test generation.

## License

MIT
