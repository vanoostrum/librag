# Copyright (C) 2026 Theo van Oostrum
"""`metric_report.py` prints the metric report, as the verify skill runs it.

Each test runs the script as a subprocess in a small git repo in `tmp_path`,
with the real radon, coverage, and jscpd. The repo has a `main` branch and a
`feature` branch, as a LibRag PR has. It is laid out as LibRag is: a package in
`src/`, a script that a test runs as a subprocess, and LibRag's pytest and
coverage settings, with pytest-cov in `addopts`.
"""

import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / ".claude" / "skills" / "project-verify" / "scripts" / "metric_report.py"
# LibRag's own settings, with the package name of the small repo.
SETTINGS = """\
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "--cov --cov-report=term-missing"

[tool.coverage.run]
source = ["pkg"]
branch = true
patch = ["subprocess"]
"""
APP = '''\
"""A small app."""


def grow(n: int) -> int:
    """Grow."""
    return n + 1


def keep(n: int) -> int:
    """Keep."""
    return n


def drop(n: int) -> int:
    """Drop."""
    return n
'''
APP_CHANGED = '''\
"""A small app."""


def grow(n: int) -> int:
    """Grow, but never below zero."""
    if n < 0:
        return 0
    return n + 1


def keep(n: int) -> int:
    """Keep."""
    return n


def shrink(n: int) -> int:
    """Shrink."""
    return n - 1
'''
# Only a subprocess runs `main`, as the tests run the skill scripts.
TOOL = '''\
"""A script that a test runs as a subprocess."""

import sys


def main(args: list[str]) -> None:
    """Print the arguments."""
    print(" ".join(args))


main(sys.argv[1:])
'''
TOOL_CHANGED = TOOL.replace('" ".join(args)', '"+".join(args)')
TOOL_PATH = ".claude/skills/tool/scripts/tool.py"
TESTS = '''\
"""Tests of the small app."""

import subprocess
import sys
from pathlib import Path

from pkg import app


def test_grow() -> None:
    assert app.grow(1) == 2


def test_keep() -> None:
    assert app.keep(1) == 1


def test_tool() -> None:
    tool = Path(__file__).parents[1] / ".claude/skills/tool/scripts/tool.py"
    out = subprocess.run(
        [sys.executable, str(tool), "a", "b"], capture_output=True, text=True
    )
    assert out.stdout.strip() in ("a b", "a+b")
'''
TESTS_CHANGED = TESTS.replace(
    "def test_keep() -> None:", "def test_keep_keeps() -> None:"
)
# Two copies of one block of more than 50 tokens.
BLOCK = """\
    total = 0
    for item in items:
        if item.get("kind") == "a":
            total += item.get("size", 0) * 2
        elif item.get("kind") == "b":
            total += item.get("size", 0) * 3
        else:
            total += item.get("size", 0)
    return total
"""
DUPLICATE = (
    f'"""Copies."""\n\n\ndef first(items: list) -> int:\n    """One."""\n{BLOCK}'
    f'\n\ndef second(items: list) -> int:\n    """Two."""\n{BLOCK}'
)
MIGRATION = "src/pkg/migrations/versions/0001_first.py"
NESTED = '''\
"""A class in a class, and a function in a function."""


class Outer:
    """The outer class."""

    class Inner:
        """The inner class."""

        def method(self) -> int:
            """Return one."""
            return 1


def outer() -> int:
    """Return one, from a closure."""

    def inner() -> int:
        return 1

    return inner()
'''
UNTESTED = '''\
"""No test imports this file."""


def pick(n: int) -> int:
    """Return the sign of `n`."""
    if n > 0:
        return 1
    return 0
'''
# A test that needs the checkout's `node_modules`, as the script's own tests do.
NODE_TEST = '''\
"""A test that needs `node_modules` next to the repo root."""

from pathlib import Path


def test_node_modules() -> None:
    assert (Path(__file__).parents[1] / "node_modules").is_dir()
'''
MOVED = "\n".join(f"VALUE_{n} = {n}" for n in range(7)) + "\n"
OTHER = '"""Another file."""\n\nNAME = "other"\n'
NO_ROWS = "| Metric | Where | Base | Head |\n|---|---|---|---|\n"


def git(repo: Path, *args: str) -> str:
    """Run git in `repo` and return its output."""
    return subprocess.run(  # noqa: S603 - runs git on a test repo.
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],  # noqa: S607
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def write_files(repo: Path, files: dict[str, str]) -> None:
    """Write each file of `files` under `repo`."""
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def commit_files(repo: Path, files: dict[str, str], message: str) -> None:
    """Write `files` into `repo`, and commit every change."""
    write_files(repo, files)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def lines(text: str) -> int:
    """Return the line count of `text`, as `file length` counts it."""
    return len(text.splitlines())


def base_repo(repo: Path, files: dict[str, str]) -> Path:
    """Return a repo with `files` committed on `main`, checked out on `feature`."""
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    commit_files(repo, files, "Base")
    git(repo, "checkout", "-q", "-b", "feature")
    return repo


def small_files(tests: str = TESTS) -> dict[str, str]:
    """Return the files of a small LibRag-like repo."""
    return {
        "pyproject.toml": SETTINGS,
        "src/pkg/__init__.py": "",
        "src/pkg/app.py": APP,
        TOOL_PATH: TOOL,
        "tests/test_app.py": tests,
    }


def run(repo: Path, *args: str, script: Path = SCRIPT) -> str:
    """Run the script in `repo`, check that it exits 0, and return its output.

    `PYTHONPATH` points at the checkout's `src/`, as LibRag's editable install
    of its package does.
    """
    env = {**os.environ, "PYTHONPATH": str(repo / "src")}
    result = subprocess.run(  # noqa: S603 - runs the script under test.
        [sys.executable, str(script), *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def row(*cells: object) -> str:
    """Return a report table row of `cells`."""
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def jscpd_version() -> str:
    """Return the jscpd version that `package.json` locks."""
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    return str(package["devDependencies"]["jscpd"])


@pytest.fixture(scope="module")
def pr_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return a repo whose `feature` branch changes, adds, moves, and deletes code."""
    repo = base_repo(
        tmp_path_factory.mktemp("pr") / "repo",
        {
            **small_files(),
            "src/pkg/big.py": MOVED,
            "src/pkg/other.py": OTHER,
            "src/pkg/nested.py": NESTED,
            "README.md": "A repo.\n",
        },
    )
    git(repo, "mv", "src/pkg/big.py", "src/pkg/moved.py")
    git(repo, "rm", "-q", "src/pkg/other.py")
    commit_files(
        repo,
        {
            "src/pkg/app.py": APP_CHANGED,
            TOOL_PATH: TOOL_CHANGED,
            "src/pkg/dup.py": DUPLICATE,
            MIGRATION: DUPLICATE,
            "src/pkg/untested.py": UNTESTED,
            "tests/test_app.py": TESTS_CHANGED,
        },
        "Feature",
    )
    return repo


@pytest.fixture(scope="module")
def pr_report(pr_repo: Path) -> str:
    """Return the PR form of the report for the `feature` branch."""
    return run(pr_repo, "--base", "main")


@pytest.fixture(scope="module")
def codebase_report(pr_repo: Path) -> str:
    """Return the codebase form of the report for the `feature` branch."""
    return run(pr_repo, "--codebase")


# Criterion 6: the PR form.


def test_pr_form_names_the_head_commit(pr_repo: Path, pr_report: str) -> None:
    """The first line names the commit that the report measured."""
    head = git(pr_repo, "rev-parse", "HEAD")
    assert pr_report.splitlines()[0] == f"Head: {head}"


def test_pr_form_names_each_tool_with_its_version(pr_report: str) -> None:
    """The `Tools:` line names radon, coverage, jscpd, and the line count."""
    radon = importlib.metadata.version("radon")
    coverage = importlib.metadata.version("coverage")
    assert pr_report.splitlines()[1] == (
        f"Tools: complexity: radon {radon}, "
        f"crap: radon {radon} and coverage {coverage}, "
        f"duplication: jscpd {jscpd_version()}, file length: line count"
    )


def test_pr_form_has_the_table_without_thresholds(pr_report: str) -> None:
    """The table has the four columns, and no threshold column."""
    assert "\n| Metric | Where | Base | Head |\n|---|---|---|---|\n" in pr_report
    assert "Threshold" not in pr_report


def test_pr_form_measures_a_changed_function(pr_report: str) -> None:
    """A changed function has rows with its base and head values.

    The base value comes from the base's own package, although `PYTHONPATH`
    points at the checkout's `src/`: else the base file looks unrun, and its
    `crap` is 1^2 * 1^3 + 1 = 2.0.
    """
    assert row("complexity", "src/pkg/app.py:grow", 1, 2) in pr_report
    # Head: 2 of the 3 body lines run, so 2^2 * (1 - 2/3)^3 + 2 = 2.15.
    assert row("crap", "src/pkg/app.py:grow", "1.0", "2.1") in pr_report


def test_pr_form_measures_a_touched_file(pr_report: str) -> None:
    """A changed file has its `file length` and `duplication` rows."""
    assert (
        row("file length", "src/pkg/app.py", lines(APP), lines(APP_CHANGED))
        in pr_report
    )
    assert row("duplication", "src/pkg/app.py", 0, 0) in pr_report


def test_pr_form_counts_the_lines_in_a_clone(pr_report: str) -> None:
    """A new file with two copies of a block has duplicated lines."""
    assert re.search(
        r"^\| duplication \| src/pkg/dup\.py \| — \| [1-9]\d* \|$",
        pr_report,
        re.MULTILINE,
    )


def test_pr_form_measures_only_python_files(pr_report: str) -> None:
    """A changed file that is not Python has no row."""
    assert "pyproject.toml" not in pr_report


def test_pr_form_marks_a_new_function(pr_report: str) -> None:
    """A new function has `—` as its base."""
    assert row("complexity", "src/pkg/app.py:shrink", "—", 1) in pr_report
    assert row("crap", "src/pkg/app.py:shrink", "—", "2.0") in pr_report


def test_pr_form_marks_a_new_file(pr_report: str) -> None:
    """A new file has `—` as its base."""
    assert row("file length", "src/pkg/dup.py", "—", lines(DUPLICATE)) in pr_report


def test_pr_form_keeps_the_base_of_a_renamed_file(pr_report: str) -> None:
    """A renamed file takes its base from its old path."""
    assert (
        row("file length", "src/pkg/moved.py", lines(MOVED), lines(MOVED)) in pr_report
    )
    assert "big.py" not in pr_report


def test_pr_form_has_no_row_for_deleted_code(pr_report: str) -> None:
    """A deleted function and a deleted file have no rows."""
    assert "app.py:drop" not in pr_report
    assert "other.py" not in pr_report


def test_pr_form_has_no_row_for_untouched_code(pr_report: str) -> None:
    """A function that the diff does not change has no row."""
    assert "app.py:keep" not in pr_report


# Criterion 8: what each metric measures.


def test_pr_form_skips_crap_and_duplication_of_tests(pr_report: str) -> None:
    """A test file has `file length` and `complexity` rows only."""
    assert row("complexity", "tests/test_app.py:test_keep_keeps", "—", 2) in pr_report
    assert "| file length | tests/test_app.py |" in pr_report
    assert "| crap | tests/" not in pr_report
    assert "| duplication | tests/" not in pr_report


def test_duplication_skips_migration_scripts(pr_report: str) -> None:
    """A migration script has no `duplication` row, though it holds a clone."""
    assert f"| file length | {MIGRATION} |" in pr_report
    assert f"| duplication | {MIGRATION} |" not in pr_report
    assert f"| crap | {MIGRATION}:first |" in pr_report


def test_crap_counts_the_lines_that_a_subprocess_runs(pr_report: str) -> None:
    """Only a subprocess runs `main`, and both base and head count its lines.

    The script sits outside the package that `source` names in the settings.
    Without its subprocess lines, `crap` would be 1^2 * 1^3 + 1 = 2.0.
    """
    assert row("crap", f"{TOOL_PATH}:main", "1.0", "1.0") in pr_report


def test_crap_counts_an_unimported_file_as_uncovered(pr_report: str) -> None:
    """Coverage never sees a file that no test runs: none of its lines ran.

    `pick` has complexity 2, so its `crap` is 2^2 * 1^3 + 2 = 6.0.
    """
    assert row("crap", "src/pkg/untested.py:pick", "—", "6.0") in pr_report


def test_the_base_run_has_the_checkouts_node_modules(tmp_path: Path) -> None:
    """The base worktree links the checkout's `node_modules`, so its tests pass."""
    repo = base_repo(
        tmp_path / "repo",
        {
            **small_files(),
            ".gitignore": "node_modules/\n",
            "tests/test_node.py": NODE_TEST,
        },
    )
    (repo / "node_modules").mkdir()
    commit_files(repo, {"src/pkg/app.py": APP_CHANGED}, "Change")
    report = run(repo, "--base", "main")
    assert "Not measured: crap" not in report
    assert row("crap", "src/pkg/app.py:grow", "1.0", "2.1") in report


# Review focus 3: failing tests.


def test_a_failing_base_test_leaves_crap_unmeasured(tmp_path: Path) -> None:
    """A base whose tests fail gives no `crap` rows, and keeps the other metrics."""
    failing = TESTS.replace("app.grow(1) == 2", "app.grow(1) == 3")
    repo = base_repo(tmp_path / "repo", small_files(failing))
    commit_files(
        repo, {"src/pkg/app.py": APP_CHANGED, "tests/test_app.py": TESTS}, "Fix"
    )
    report = run(repo, "--base", "main")
    assert "Not measured: crap — pytest failed at base" in report
    assert "| crap |" not in report
    assert row("complexity", "src/pkg/app.py:grow", 1, 2) in report


def test_a_failing_head_test_leaves_crap_unmeasured(tmp_path: Path) -> None:
    """A head whose tests fail, as without Qdrant, still prints the report."""
    repo = base_repo(tmp_path / "repo", small_files())
    failing = TESTS.replace("app.grow(1) == 2", "app.grow(1) == 3")
    commit_files(
        repo, {"src/pkg/app.py": APP_CHANGED, "tests/test_app.py": failing}, "Break"
    )
    report = run(repo, "--base", "main")
    assert "Not measured: crap — pytest failed at head" in report
    assert "| crap |" not in report
    assert row("file length", "src/pkg/app.py", lines(APP), lines(APP_CHANGED)) in (
        report
    )


# Criterion 7: the codebase form.


def test_codebase_form_has_its_table(pr_repo: Path, codebase_report: str) -> None:
    """The codebase form has `Head:`, `Tools:`, and the three-column table."""
    report = codebase_report.splitlines()
    assert report[0] == f"Head: {git(pr_repo, 'rev-parse', 'HEAD')}"
    assert report[1].startswith("Tools: complexity: radon ")
    assert "\n| Metric | Where | Value |\n|---|---|---|\n" in codebase_report


def test_codebase_form_measures_the_whole_repo(codebase_report: str) -> None:
    """Untouched code has rows too, each with its head value."""
    assert row("complexity", "src/pkg/app.py:keep", 1) in codebase_report
    assert row("crap", "src/pkg/app.py:keep", "1.0") in codebase_report
    assert row("file length", "src/pkg/moved.py", lines(MOVED)) in codebase_report
    assert row("duplication", "src/pkg/app.py", 0) in codebase_report


def test_codebase_form_names_nested_functions(codebase_report: str) -> None:
    """A method of a class in a class, and a closure, have qualified names."""
    assert row("complexity", "src/pkg/nested.py:Outer.Inner.method", 1) in (
        codebase_report
    )
    assert row("complexity", "src/pkg/nested.py:outer.inner", 1) in codebase_report


def test_codebase_form_skips_crap_and_duplication_of_tests(
    codebase_report: str,
) -> None:
    """A test file has `file length` and `complexity` rows only."""
    assert row("complexity", "tests/test_app.py:test_grow", 2) in codebase_report
    assert "| crap | tests/" not in codebase_report
    assert "| duplication | tests/" not in codebase_report


# Criterion 6: a tool that cannot run.


def test_missing_jscpd_leaves_duplication_unmeasured(tmp_path: Path) -> None:
    """A copy of the script with no `node_modules` next to it still prints."""
    copy = tmp_path / "copy" / ".claude" / "skills" / "project-verify" / "scripts"
    copy.mkdir(parents=True)
    shutil.copy(SCRIPT, copy)
    repo = base_repo(tmp_path / "repo", small_files())
    commit_files(repo, {"src/pkg/app.py": APP_CHANGED}, "Change")
    report = run(repo, "--base", "main", script=copy / SCRIPT.name)
    assert "Not measured: duplication — jscpd not installed" in report
    assert "| duplication |" not in report
    assert "duplication: jscpd" not in report
    assert row("complexity", "src/pkg/app.py:grow", 1, 2) in report


# Review focus 4: uncommitted changes.


def test_uncommitted_changes_mark_the_head_dirty(tmp_path: Path) -> None:
    """The report measures uncommitted changes, and says so in `Head:`."""
    repo = base_repo(tmp_path / "repo", small_files())
    write_files(repo, {"src/pkg/app.py": APP_CHANGED})
    report = run(repo, "--base", "main")
    assert report.splitlines()[0] == f"Head: {git(repo, 'rev-parse', 'HEAD')}-dirty"
    assert row("complexity", "src/pkg/app.py:grow", 1, 2) in report


def test_a_pr_without_python_changes_has_no_rows(tmp_path: Path) -> None:
    """A PR that changes only docs has the table with no rows."""
    repo = base_repo(tmp_path / "repo", small_files())
    commit_files(repo, {"README.md": "Docs.\n"}, "Docs")
    report = run(repo, "--base", "main")
    assert report.splitlines()[0].startswith("Head: ")
    assert report.splitlines()[1].startswith("Tools: ")
    assert report.endswith(NO_ROWS)
