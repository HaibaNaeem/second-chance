# Second Chance

**An AI assistant that remembers *why* you decided things, so when life changes it can tell you what to rethink, and which rejected options are possible again.**

Built for the Relate by Neo4j Hackathon 2026 ("Context, Connected").

## The problem

AI assistants remember *what* you decided, but usually not *why*. Say you rejected Hall A because Saturday was booked, then you move the wedding to Sunday. A plain chat memory still treats Hall A as dead, and keeps trusting the caterer who was only free on Saturday.

## What Second Chance does

It saves each decision together with its reasons as a graph in [Relate](https://github.com/relatedb/relate). When one fact changes, it follows the links and answers two questions:

1. **In doubt:** which choices have lost their reasons? (including choices that depend on those choices, however many steps away)
2. **Second chance:** which rejected options are no longer blocked?

Example: the wedding moves off Saturday.

```
IN DOUBT
  Caterer X     (no longer true: Wedding is on Saturday)
  Menu tasting  (depends on Caterer X)
SECOND CHANCE
  Hall A        (no longer blocked by: Wedding is on Saturday)
```

Hall B stays fine, because it has a second reason (it is near family). Hall C stays rejected, because it is also too far.

## The two rules

- A **chosen** decision is in doubt when **all** of its supporting facts are false, or it depends on a decision that is in doubt or rejected.
- A **rejected** decision gets a second chance when **all** of its blocking facts are false. It means "worth checking again", not "approved".

Decisions with no recorded reasons are never flagged. Nothing is stored as "in doubt": it is recomputed from the current facts each time, so every change is reversible.

## Why a graph?

Following "what depends on what" through chains of unknown length is the natural job of a graph. In Cypher the whole chain is one pattern: `(d)-[:DEPENDS_ON*1..]->(x)`. Each flagged choice names the fact or decision at the root of the problem, read straight from the links. A table database can do this too, but needs repeated joins or recursive queries and gets harder to extend.

The graph has two kinds of cards, **Fact** (`is_true`) and **Decision** (`chosen` or `rejected`), and three kinds of arrows: `SUPPORTED_BY`, `BLOCKED_BY` and `DEPENDS_ON`.

## How it connects to an agent

Second Chance is an **MCP server** (`server.py`). MCP is a standard way to give an AI app tools. Claude Desktop reads your normal chat, then calls these tools:

| Tool | What it does |
|---|---|
| `show_plan` | List saved facts, decisions and links |
| `save_decision` | Save a decision with its reasons (replaces its old reasons). Refuses a reason that looks like an existing fact with a different name, and suggests the existing one |
| `change_fact` | Record that a fact really changed, and report what is affected |
| `what_if` | Preview a change **without saving it** |
| `check_plan` | Show what is in doubt now |

The rules are plain Python and Cypher (`rules.py`), so the answers are the same every time. Claude handles the conversation; it does not write database queries.

**Storage mode:** Relate's single-file mode, `second_chance.rl`, so the memory survives closing the app or starting a new chat, and the whole graph is one file you can inspect.

## Try it without Claude (1 minute)

```
pip install -r requirements.txt
python demo.py
```

Needs Python 3.10 or newer (the `mcp` package requires it). A fresh install and all checks were also run on Linux with Python 3.12.

`demo.py` runs two stories (a wedding and a software architecture choice), previews a change, saves it, reopens the file as a new chat would, and changes it back. It never touches `second_chance.rl`.

Other commands:

```
python test_rules.py       # 9 checks of the rules
python test_server.py      # 10 checks of the server: refusals, previews, saves
python show.py             # print everything stored in second_chance.rl
python seed.py --reset     # reload the demo wedding into second_chance.rl
```

## Connect it to Claude Desktop (Windows)

1. Install Python and [Claude Desktop](https://claude.com/download); open Claude Desktop once.
2. In a terminal in this folder:
   ```
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python seed.py --reset
   python connect.py
   ```
   `connect.py` adds the helper to Claude Desktop's settings file (and keeps a backup copy).
3. Fully quit Claude Desktop (end it in Task Manager), then reopen it. The server should appear under Settings, Desktop app, Extensions.
4. In a new chat, try:
   - `Using Second Chance, show me my wedding plan.`
   - `What if the wedding was not on Saturday? Don't save anything.`
   - `The wedding is no longer on Saturday. Save that. What should I rethink?`
   - `I rejected a DJ because he is too expensive. Remember that.`

## Reliability

- Saves are all-or-nothing, and refused saves (circles, bad status, unknown dependency, look-alike fact names) are tested to leave the plan unchanged.
- Circular dependencies (A needs B, B needs A) are refused when saving.
- `what_if` is tested to leave the saved plan untouched, and a saved change is tested to survive closing and reopening the file.
- Look-alike fact names ("Saturday wedding" vs "Wedding is on Saturday") are caught before they become two disconnected facts.
- Every script uses the same plan file (next to `rules.py`), whatever folder it is started from.
- If another program has the file open, the helper waits and retries before giving up with a readable message.
- Values are passed to the database as parameters, never pasted into query text.
- `seed.py` refuses to overwrite a saved plan unless you pass `--reset`.
- Automated checks: `test_rules.py` (the rules) and `test_server.py` (the tool functions, called directly). Not automated: the lock-and-retry behaviour, a failure in the middle of a write, and the Claude Desktop connection itself. Those were checked by hand.

## Known limits (honest list)

- One plan per file. Different topics share one graph unless you use separate files.
- Names must match exactly. The look-alike check is a simple word and spelling heuristic: it catches "Saturday wedding" but not every rewording (for example, "Saturday" alone against "Wedding is on Saturday" is not flagged).
- "Supported by" means any one true reason is enough. There is no way to say "needs both A and B" yet (AND groups are the next step).
- Rejected options are not grouped by what they compete for. Hall A can get a second chance while Hall B is already chosen; it means "worth rechecking", and the user decides.
- Facts are true or false only. "Budget is now $3k" cannot be represented as a number.
- Reactive: you have to say a fact changed. Nothing is detected automatically.
- Only tested at demo size (about 15 nodes). The rules are graph traversals, not full scans, but larger plans were not measured.
- How accurately Claude extracts reasons from messy chats was not measured.
- No rename, delete or undo tools yet. Reset by re-seeding or editing the file through Relate.
- The graph is only as good as what gets recorded: Claude can mis-extract reasons from a messy chat. Claude is told to save only reasons you actually gave, and `what_if` previews changes before saving.
- Local and single-user. No accounts or sync.

## Files

| File | Purpose |
|---|---|
| `rules.py` | The two rules |
| `server.py` | MCP server: the tools Claude calls |
| `connect.py` | Adds the server to Claude Desktop |
| `seed.py` | Loads the demo wedding into `second_chance.rl` |
| `second_chance.rl` | The saved Relate graph (demo wedding) |
| `demo.py` | Two-story walkthrough, no Claude needed |
| `show.py` | Prints what is stored |
| `test_rules.py` | Automated checks of the rules |
| `test_server.py` | Automated checks of the server tools |
| `LICENSE` | MIT license |
| `.gitignore` | Keeps `.venv` and `__pycache__` out of the repo |

## AI assistance

The code was written with help from Claude (an AI assistant by Anthropic). The author chose the idea, set up the environment, ran and tested it on Windows, and connected it to Claude Desktop.

## License

MIT