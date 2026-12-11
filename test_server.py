"""MCP tool tests: call the tool functions against a temp Relate file."""
import pytest
try:  # mcp 2.x
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp.exceptions import ToolError

import server
from seed import seed_wedding, seed_honeymoon
from memory import open_db


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    path = tmp_path / "t.rl"
    monkeypatch.setattr(server, "DB_PATH", path)
    db = open_db(path)
    seed_wedding(db)
    seed_honeymoon(db)
    db.close()
    return path


def test_instructions_are_proactive():
    text = server.mcp.instructions.lower()
    assert "proactively" in text and "scenario" in text


def test_get_scenarios():
    out = server.get_scenarios()
    assert "wedding" in out and "honeymoon" in out


def test_show_plan_scoped():
    out = server.show_plan("honeymoon")
    assert "Bali Resort" in out and "Caterer X" not in out


def test_what_if_does_not_save():
    out = server.what_if("Catering budget under 5k", "wedding", value=5800)
    assert "NOT SAVED" in out and "Caterer X" in out.split("IN DOUBT:")[1]
    assert "(none)" in server.show_plan("wedding").split("IN DOUBT:")[1].split("SECOND CHANCE:")[0]


def test_change_fact_persists_in_doubt_and_second_chance():
    out = server.change_fact("Wedding is on Saturday", "wedding", is_true=False)
    in_doubt, second = out.split("IN DOUBT:")[1].split("SECOND CHANCE:")
    assert "Menu tasting" in in_doubt and "Menu tasting -> Caterer X" in in_doubt
    assert "Hall A" in second and "Hall B" in second       # slot competition noted
    assert "Hall A" in server.show_plan("wedding")


def test_save_fact_numeric():
    out = server.save_fact("Guest count under 150", "wedding", value=120, threshold=150, op="<")
    assert "is_true=True" in out


def test_save_fact_duplicate_refused_then_confirmed():
    with pytest.raises(ToolError):
        server.save_fact("Saturday wedding", "wedding")
    assert "Saved" in server.save_fact("Saturday wedding", "wedding", confirm_new=True)


def test_record_decision_and_errors():
    out = server.record_decision("DJ", "chosen", "wedding", slot="music", support_groups=[["Near family"]])
    assert "DJ" in out
    with pytest.raises(ToolError):
        server.record_decision("Florist", "chosen", "wedding", depends_on=["Nope"])
    with pytest.raises(ToolError):
        server.record_decision("Florist", "maybe", "wedding")


def test_change_unknown_fact_errors():
    with pytest.raises(ToolError):
        server.change_fact("Nonexistent fact", "wedding", is_true=False)


def test_delete_item():
    assert "Deleted" in server.delete_item("Hall C", "wedding")
    with pytest.raises(ToolError):
        server.delete_item("Hall C", "wedding")
