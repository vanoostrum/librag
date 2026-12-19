# Copyright (C) 2026 Theo van Oostrum
"""LibRag is a project of the craft plugin."""

import json
import re
from pathlib import Path

import pytest

from tests.repo.test_metric_report import git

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


def _files_naming_craft_spec(repo: Path) -> list[Path]:
    """Return the files that git tracks in `repo` and that name `craft:spec`.

    A tracked file that is deleted in the working tree has nothing to read.
    """
    paths = (repo / name for name in git(repo, "ls-files", "-z").split("\0") if name)
    found: list[Path] = []
    for path in paths:
        if path == Path(__file__) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if "craft:spec" in text:
            found.append(path)
    return found


def test_no_file_starts_work_at_craft_spec() -> None:
    """Craft 3 has no spec step, so no file sends an agent to `craft:spec`."""
    assert _files_naming_craft_spec(ROOT) == []


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Return a git repo with one committed file that names the old step."""
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text(".verify/\n", encoding="utf-8")
    (tmp_path / "old.md").write_text("Run craft:spec.\n", encoding="utf-8")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "start")
    return tmp_path


def test_a_tracked_file_that_names_craft_spec_is_found(repo: Path) -> None:
    """A committed file that names `craft:spec` is in the failure, by its path."""
    assert _files_naming_craft_spec(repo) == [repo / "old.md"]


def test_an_ignored_file_that_names_craft_spec_is_left_out(repo: Path) -> None:
    """A git-ignored local note, such as one in `.verify/`, is not read."""
    (repo / "old.md").unlink()
    git(repo, "commit", "-q", "-am", "drop the old note")
    (repo / ".verify").mkdir()
    (repo / ".verify" / "note.md").write_text("craft:spec\n", encoding="utf-8")
    assert _files_naming_craft_spec(repo) == []


def test_a_tracked_file_deleted_in_the_working_tree_is_skipped(repo: Path) -> None:
    """A tracked file that is deleted but not committed does not crash the scan."""
    (repo / "old.md").unlink()
    assert _files_naming_craft_spec(repo) == []
