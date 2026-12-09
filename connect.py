"""Add Second Chance to Claude Desktop's settings. Run: python connect.py"""
import json
import os
import shutil
import sys
from pathlib import Path

import mcp  # noqa: F401  (fails here if the toolbox (.venv) is not open)


def config_files():
    """Every place Claude Desktop on this computer may read its settings from."""
    folders = []
    if sys.platform == "win32":
        folders.append(Path(os.environ["APPDATA"]) / "Claude")
        packages = Path(os.environ["LOCALAPPDATA"]) / "Packages"
        folders += packages.glob("Claude_*/LocalCache/Roaming/Claude")
        # Some installs keep the settings under Claude-Data instead
        data = Path(os.environ["LOCALAPPDATA"]) / "Claude-Data"
        folders += [f.parent for f in data.rglob("claude_desktop_config.json")]
    elif sys.platform == "darwin":
        folders.append(Path.home() / "Library/Application Support/Claude")
    else:
        folders.append(Path.home() / ".config/Claude")
    return [f / "claude_desktop_config.json" for f in folders if f.is_dir()]


files = config_files()
if not files:
    sys.exit("Claude Desktop folder not found. Install it, open it once, then run this again.")

entry = {"command": sys.executable,
         "args": [str(Path(__file__).resolve().with_name("server.py"))]}

for file in files:
    settings = {}
    if file.exists() and file.read_text(encoding="utf-8-sig").strip():
        settings = json.loads(file.read_text(encoding="utf-8-sig"))
        shutil.copy(file, file.with_name(file.name + ".backup"))  # safety copy
    settings.setdefault("mcpServers", {})["second-chance"] = entry
    file.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    print("Connected:", file)

print("Now quit Claude Desktop completely and open it again.")