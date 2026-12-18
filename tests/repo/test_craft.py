# Copyright (C) 2026 Theo van Oostrum
"""LibRag is a project of the craft plugin."""

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KEYS = (
    "Linear team",
    "GitHub repo",
    "Base branch",
    "Required CI checks",
    "Verify skill",
    "App driver skill",
)


def test_settings_leave_plugins_to_the_account() -> None:
    """The repo settings neither add the craft marketplace nor enable plugins."""
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text("utf-8"))
    assert "extraKnownMarketplaces" not in settings
    assert "enabledPlugins" not in settings


def test_craft_config_has_every_key() -> None:
    """`.claude/craft.md` holds each value that the craft steps read."""
    text = (ROOT / ".claude" / "craft.md").read_text(encoding="utf-8")
    rows = dict(re.findall(r"^\| ([^|]+?) \| ([^|]+?) \|$", text, re.MULTILINE))
    for key in KEYS:
        assert rows.get(key, "").startswith("`"), key


def test_project_skills_resolve_in_project_threads() -> None:
    """`CLAUDE.md` imports the config and loads project skills by path."""
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "\n@.claude/craft.md\n" in text
    assert "If a skill is unknown, read `.claude/skills/<name>/SKILL.md`" in text
    for skill in ("project-verify", "verify"):
        assert (ROOT / ".claude" / "skills" / skill / "SKILL.md").is_file()


def test_craft_config_names_the_python_fastapi_profile() -> None:
    """`Stacks` puts the whole repo on craft's `python-fastapi` profile."""
    text = (ROOT / ".claude" / "craft.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| Stacks |"))
    assert row == "| Stacks | `/` → `python-fastapi` |"


_CRAFT_ONLY_LINE = (
    "Every code change goes through craft. Start with `craft:plan`, "
    "for one ticket or a bigger piece of work. Never edit code outside a craft step."
)
# Folders that hold no file of the repo's own.
_NOT_THE_REPO = {".git", ".venv", "node_modules", ".pytest_cache", ".ruff_cache"}


def test_claude_md_starts_every_change_at_craft_plan() -> None:
    """`CLAUDE.md` holds the craft 3 craft-only line, word for word."""
    lines = (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()
    assert _CRAFT_ONLY_LINE in lines


def test_standing_notes_use_craft_3_terms() -> None:
    """The standing notes sentence keeps "None yet." and names no `note=`."""
    text = (ROOT / ".claude" / "craft.md").read_text(encoding="utf-8")
    notes = text.split("\n## Standing notes\n", 1)[1]
    assert notes.strip() == "None yet. A note here applies to every ticket."
    assert "note=" not in text


def _repo_files() -> list[Path]:
    """Return the repo's own files, without tool and dependency folders."""
    files: list[Path] = []
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in _NOT_THE_REPO]
        files.extend(Path(folder) / name for name in names)
    return files


def test_no_file_starts_work_at_craft_spec() -> None:
    """Craft 3 has no spec step, so no file sends an agent to `craft:spec`."""
    for path in _repo_files():
        if path == Path(__file__):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        assert "craft:spec" not in text, path
