# Copyright (C) 2026 Theo van Oostrum
"""Print LibRag's metric report, as **Metric report** in `craft:rules` says.

Usage, from the root of a checkout:

- `uv run python .claude/skills/project-verify/scripts/metric_report.py`
  prints the PR form against the merge base of `origin/main` and `HEAD`.
  `--base <ref>` compares the merge base of `<ref>` and `HEAD` instead.
- `... metric_report.py --codebase` prints the codebase form of the whole repo.

It measures the tracked `*.py` files: `complexity` with radon, `crap` with radon
and the line coverage of pytest from coverage.py, `duplication` with jscpd, and
`file length` as the line count. `crap` skips `tests/`, and `duplication` skips
`tests/` and the Alembic migration scripts. The base runs in a temporary git
worktree, with its own `src/` first on `PYTHONPATH`, so its tests import the
base's own package and not the checkout's editable install. Uncommitted changes
to tracked files are measured, and `Head:` then ends with `-dirty`. A tool that
cannot run gives a `Not measured:` line, and the script still exits 0.
"""

import argparse
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from radon.visitors import Class as RadonClass
    from radon.visitors import Function as RadonFunction

# The script sits in `.claude/skills/project-verify/scripts/` of its repo.
JSCPD = Path(__file__).resolve().parents[4] / "node_modules" / ".bin" / "jscpd"
SKIPPED = "tests/"
# The `python-fastapi` profile: `duplication` skips Alembic's migration scripts.
MIGRATIONS = ("/migrations/versions/", "/alembic/versions/")
# Environment variables of an outer coverage or pytest-cov run.
OUTER_COVERAGE = ("COVERAGE_", "COV_CORE_")
MIN_TOKENS = "50"
NEW = "—"
# pytest exit code 5: no tests were collected, which is no failure.
PYTEST_OK = (0, 5)
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

type Key = tuple[str, str]


@dataclass(frozen=True)
class Function:
    """A function or method of one file: its qualified name and its lines."""

    name: str
    start: int
    end: int
    complexity: int


@dataclass(frozen=True)
class Tools:
    """The version of each tool, or None when it is not installed."""

    radon: str | None
    coverage: str | None
    jscpd: str | None

    @property
    def crap(self) -> bool:
        """Return whether `crap` can be measured."""
        return self.radon is not None and self.coverage is not None


@dataclass
class Tree:
    """The metric values of one tree, by metric and `Where`."""

    values: dict[Key, str] = field(default_factory=dict)
    functions: dict[str, list[Function]] = field(default_factory=dict)
    pytest_failed: bool = False
    jscpd_error: str | None = None


@dataclass(frozen=True)
class Change:
    """A Python file that the diff adds or changes, with its changed lines."""

    path: str
    old_path: str | None
    lines: frozenset[int]


def git(cwd: Path, *args: str) -> str:
    """Run git in `cwd` and return its output."""
    return subprocess.run(  # noqa: S603 - fixed git commands on the checkout.
        ["git", *args],  # noqa: S607
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def version(package: str) -> str | None:
    """Return the installed version of `package`, or None."""
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def jscpd_version() -> str | None:
    """Return the version of the repo's locked jscpd, or None when it is missing."""
    if not JSCPD.is_file():
        return None
    out = subprocess.run(  # noqa: S603 - the repo's own jscpd.
        [str(JSCPD), "--version"], capture_output=True, text=True, check=True
    ).stdout
    return out.split()[-1]


def tools() -> Tools:
    """Return the versions of the tools."""
    return Tools(version("radon"), version("coverage"), jscpd_version())


def python_files(root: Path) -> list[str]:
    """Return the tracked `*.py` files of `root` that exist in the working tree."""
    names = git(root, "ls-files", "-z", "--", "*.py").split("\0")
    return sorted(name for name in names if name and (root / name).is_file())


def functions_of(source: str) -> list[Function]:
    """Return each function, method, and closure of `source`, with radon."""
    # radon may be missing: then the report says so, and does not call this.
    from radon import visitors  # noqa: PLC0415
    from radon.complexity import cc_visit  # noqa: PLC0415

    found: list[Function] = []
    for block in cc_visit(source):
        if isinstance(block, visitors.Function):
            add_function(block, block.fullname, found)
        else:
            add_inner_classes(block, f"{block.name}.", found)
    return found


def add_function(block: "RadonFunction", name: str, found: list[Function]) -> None:
    """Add the radon function `block` as `name`, and each closure in it."""
    found.append(Function(name, block.lineno, block.endline, block.complexity))
    for closure in block.closures:
        add_function(closure, f"{name}.{closure.name}", found)


def add_inner_classes(block: "RadonClass", prefix: str, found: list[Function]) -> None:
    """Add the methods of each class inside the radon class `block`.

    radon lists the methods of a top-level class as functions of their own,
    but not the methods of a class inside a class.
    """
    for inner in block.inner_classes:
        for method in inner.methods:
            add_function(method, f"{prefix}{inner.name}.{method.name}", found)
        add_inner_classes(inner, f"{prefix}{inner.name}.", found)


def crap(function: Function, executed: set[int], missing: set[int]) -> float:
    """Return the CRAP score of `function` from the coverage of its body lines."""
    body = range(function.start + 1, function.end + 1)
    statements = [line for line in body if line in executed or line in missing]
    run = [line for line in statements if line in executed]
    coverage = len(run) / len(statements) if statements else 1.0
    return function.complexity**2 * (1 - coverage) ** 3 + function.complexity


def child_env(root: Path, data_file: Path) -> dict[str, str]:
    """Return the environment of a coverage run, free of an outer coverage run.

    The tree's own `src/` goes first on `PYTHONPATH`, before the editable
    install of the checkout, so the tests import the tree's own package.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith(OUTER_COVERAGE)}
    env["COVERAGE_FILE"] = str(data_file)
    paths = [str(root / "src"), env.get("PYTHONPATH", "")]
    env["PYTHONPATH"] = os.pathsep.join(path for path in paths if path)
    return env


def sources(files: list[str]) -> str:
    """Return the coverage source: each folder that holds a non-test file.

    A folder inside another source folder is left out, as the outer one holds it.
    """
    folders = sorted(
        {Path(name).parent.as_posix() for name in files if not is_test(name)}
    )
    kept: list[str] = []
    for folder in folders:
        if not any(folder == k or folder.startswith(f"{k}/") for k in kept):
            kept.append(folder)
    return ",".join(kept)


def is_test(path: str) -> bool:
    """Return whether `path` is in `tests/`, which `crap` skips."""
    return path.startswith(SKIPPED)


def coverage(cmd: list[str], root: Path, rcfile: list[str], env: dict[str, str]) -> int:
    """Run coverage's command `cmd` in `root`, and return its exit code."""
    command, *rest = cmd
    args = [sys.executable, "-m", "coverage", command, *rcfile, *rest]
    result = subprocess.run(  # noqa: S603 - coverage of the current environment.
        args, cwd=root, env=env, capture_output=True, text=True, check=False
    )
    return result.returncode


def coverage_lines(
    root: Path, rcfile: Path, files: list[str]
) -> dict[str, tuple[set[int], set[int]]] | None:
    """Return the executed and missing lines of each file, or None when pytest fails.

    Both runs use the coverage settings of the checkout, `rcfile`, so the base
    and the head count the lines of subprocesses the same way. The run sets its
    own source, so a script that a test runs as a subprocess counts too. pytest
    gets `--no-cov`: the pytest-cov of LibRag's `addopts` would otherwise take
    the data from this run.
    """
    rc = [f"--rcfile={rcfile}"] if rcfile.is_file() else []
    with tempfile.TemporaryDirectory() as tmp:
        env = child_env(root, Path(tmp) / ".coverage")
        pytest = ["-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-cov"]
        run = ["run", "--parallel-mode", f"--source={sources(files)}", *pytest]
        tests = coverage(run, root, rc, env)
        if tests not in PYTEST_OK:
            return None
        coverage(["combine"], root, rc, env)
        report = Path(tmp) / "coverage.json"
        coverage(["json", "-o", str(report)], root, rc, env)
        seen = (
            json.loads(report.read_text("utf-8"))["files"] if report.is_file() else {}
        )
    return {
        relative(root, name): (set(data["executed_lines"]), set(data["missing_lines"]))
        for name, data in seen.items()
    }


def relative(root: Path, name: str) -> str:
    """Return the path of `name` relative to `root`, as git names it."""
    path = Path(name) if Path(name).is_absolute() else root / name
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return name


def duplicated_lines(root: Path, files: list[str]) -> dict[str, int]:
    """Return the number of lines of each file that are in a clone, with jscpd."""
    clone_lines: dict[str, set[int]] = {name: set() for name in files}
    if not files:
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(  # noqa: S603 - the repo's own jscpd on tracked files.
            [
                str(JSCPD),
                "--min-tokens",
                MIN_TOKENS,
                "--format",
                "python",
                "--reporters",
                "json",
                "--absolute",
                "--output",
                tmp,
                *files,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
        clones = json.loads((Path(tmp) / "jscpd-report.json").read_text("utf-8"))
    for clone in clones["duplicates"]:
        for side in (clone["firstFile"], clone["secondFile"]):
            lines = range(side["start"], side["end"] + 1)
            clone_lines.setdefault(relative(root, side["name"]), set()).update(lines)
    return {name: len(clone_lines[name]) for name in files}


def measure(root: Path, rcfile: Path, found: Tools) -> Tree:
    """Measure every tracked `*.py` file of the tree at `root`."""
    tree = Tree()
    files = python_files(root)
    for name in files:
        text = (root / name).read_text("utf-8")
        tree.values["file length", name] = str(len(text.splitlines()))
        if found.radon is not None:
            tree.functions[name] = functions_of(text)
    for name, functions in tree.functions.items():
        for function in functions:
            tree.values["complexity", f"{name}:{function.name}"] = str(
                function.complexity
            )
    if found.crap:
        measure_crap(root, rcfile, files, tree)
    if found.jscpd is not None:
        measure_duplication(root, [n for n in files if has_duplication(n)], tree)
    return tree


def measure_crap(root: Path, rcfile: Path, files: list[str], tree: Tree) -> None:
    """Add the `crap` value of each function outside `tests/` to `tree`."""
    lines = coverage_lines(root, rcfile, files)
    if lines is None:
        tree.pytest_failed = True
        return
    for name, functions in tree.functions.items():
        if is_test(name):
            continue
        if name in lines:
            executed, missing = lines[name]
        else:
            # Coverage never saw a file that no test runs: none of its lines ran.
            last = max((function.end for function in functions), default=0)
            executed, missing = set(), set(range(1, last + 1))
        for function in functions:
            score = crap(function, executed, missing)
            tree.values["crap", f"{name}:{function.name}"] = f"{score:.1f}"


def measure_duplication(root: Path, files: list[str], tree: Tree) -> None:
    """Add the `duplication` value of each file to `tree`."""
    try:
        counts = duplicated_lines(root, files)
    except subprocess.CalledProcessError as error:
        tree.jscpd_error = (error.stderr or "no output").strip().splitlines()[0]
        return
    for name, count in counts.items():
        tree.values["duplication", name] = str(count)


def changes(root: Path, base: str) -> list[Change]:
    """Return the Python files that the working tree adds or changes since `base`."""
    status = git(root, "diff", "--find-renames", "--name-status", "-z", base).split(
        "\0"
    )
    paths: dict[str, str | None] = {}
    fields = iter(status)
    for code in fields:
        if not code:
            continue
        kind, old = code[0], next(fields)
        new = next(fields) if kind in "RC" else old
        if kind != "D" and new.endswith(".py"):
            paths[new] = None if kind == "A" else old
    changed = changed_lines(
        git(root, "diff", "--find-renames", "-U0", "--no-color", base)
    )
    return [
        Change(path, old, frozenset(changed.get(path, ())))
        for path, old in sorted(paths.items())
    ]


def changed_lines(diff: str) -> dict[str, set[int]]:
    """Return the head lines that each file of a `-U0` diff adds or changes.

    A hunk that only deletes lines marks the lines on both sides of the cut.
    """
    found: dict[str, set[int]] = {}
    current: set[int] = set()
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = (
                found.setdefault(line[6:], set()) if line != "+++ /dev/null" else set()
            )
        elif match := HUNK.match(line):
            start, count = int(match[1]), int(match[2] or "1")
            current.update(range(start, start + count) if count else (start, start + 1))
    return found


def is_dirty(root: Path) -> bool:
    """Return whether tracked files have uncommitted changes."""
    return bool(git(root, "status", "--porcelain", "--untracked-files=no").strip())


def head_line(root: Path) -> str:
    """Return the `Head:` line."""
    head = git(root, "rev-parse", "HEAD").strip()
    return f"Head: {head}-dirty" if is_dirty(root) else f"Head: {head}"


def tools_line(found: Tools) -> str:
    """Return the `Tools:` line, with each tool that can run."""
    parts = []
    if found.radon is not None:
        parts.append(f"complexity: radon {found.radon}")
    if found.crap:
        parts.append(f"crap: radon {found.radon} and coverage {found.coverage}")
    if found.jscpd is not None:
        parts.append(f"duplication: jscpd {found.jscpd}")
    parts.append("file length: line count")
    return "Tools: " + ", ".join(parts)


def tool_gaps(found: Tools) -> list[str]:
    """Return the metrics that a missing tool leaves unmeasured, with the reason."""
    gaps = []
    if found.radon is None:
        gaps += ["complexity — radon not installed", "crap — radon not installed"]
    elif found.coverage is None:
        gaps.append("crap — coverage not installed")
    if found.jscpd is None:
        gaps.append("duplication — jscpd not installed")
    return gaps


def run_gaps(trees: dict[str, Tree]) -> list[str]:
    """Return the metrics that a failed run leaves unmeasured, with the reason."""
    gaps = []
    failed = [where for where, tree in trees.items() if tree.pytest_failed]
    if failed:
        gaps.append(f"crap — pytest failed at {' and '.join(failed)}")
    errors = [
        tree.jscpd_error for tree in trees.values() if tree.jscpd_error is not None
    ]
    if errors:
        gaps.append(f"duplication — jscpd failed: {errors[0]}")
    return gaps


def not_measured(found: Tools, trees: dict[str, Tree]) -> list[str]:
    """Return a `Not measured:` line for each metric that could not be measured."""
    return [f"Not measured: {gap}" for gap in tool_gaps(found) + run_gaps(trees)]


def drop_unmeasured(trees: dict[str, Tree]) -> None:
    """Drop a metric from every tree when one tree could not measure it."""
    gone = set()
    for tree in trees.values():
        gone |= {"crap"} if tree.pytest_failed else set()
        gone |= {"duplication"} if tree.jscpd_error is not None else set()
    for tree in trees.values():
        tree.values = {key: v for key, v in tree.values.items() if key[0] not in gone}


def has_duplication(path: str) -> bool:
    """Return whether `duplication` measures `path`: not tests, not migrations."""
    return not is_test(path) and not any(part in f"/{path}" for part in MIGRATIONS)


def file_metrics(path: str) -> tuple[str, ...]:
    """Return the file metrics of `path`: `duplication` skips some files."""
    if not has_duplication(path):
        return ("file length",)
    return ("file length", "duplication")


def function_metrics(path: str) -> tuple[str, ...]:
    """Return the function metrics of `path`: `crap` skips `tests/`."""
    if is_test(path):
        return ("complexity",)
    return ("complexity", "crap")


def touched_functions(change: Change, head: Tree) -> list[Function]:
    """Return the functions of the changed file that hold a changed line."""
    return [
        function
        for function in head.functions.get(change.path, [])
        if change.lines & set(range(function.start, function.end + 1))
    ]


def pr_keys(change: Change, head: Tree) -> list[tuple[str, str, str | None]]:
    """Return the metric, `Where`, and base `Where` of each row of a changed file."""
    keys = [(m, change.path, change.old_path) for m in file_metrics(change.path)]
    for function in touched_functions(change, head):
        where = f"{change.path}:{function.name}"
        old = None if change.old_path is None else f"{change.old_path}:{function.name}"
        keys += [(m, where, old) for m in function_metrics(change.path)]
    return keys


def pr_rows(changed: list[Change], head: Tree, base: Tree) -> Iterator[str]:
    """Yield the PR form rows: each touched file and function, and each metric."""
    for change in changed:
        for metric, where, old in pr_keys(change, head):
            value = head.values.get((metric, where))
            if value is not None:
                before = NEW if old is None else base.values.get((metric, old), NEW)
                yield f"| {metric} | {where} | {before} | {value} |"


def codebase_keys(path: str, head: Tree) -> list[tuple[str, str]]:
    """Return the metric and `Where` of each row of one file."""
    keys = [(m, path) for m in file_metrics(path)]
    for function in head.functions.get(path, []):
        keys += [(m, f"{path}:{function.name}") for m in function_metrics(path)]
    return keys


def codebase_rows(head: Tree) -> Iterator[str]:
    """Yield the codebase form rows: each file and function, and each metric."""
    for path in sorted({where for _, where in head.values if ":" not in where}):
        for metric, where in codebase_keys(path, head):
            value = head.values.get((metric, where))
            if value is not None:
                yield f"| {metric} | {where} | {value} |"


@contextmanager
def worktree(root: Path, commit: str) -> Generator[Path]:
    """Check out `commit` in a temporary git worktree, and remove it after.

    The worktree links the checkout's `node_modules`, so the base's own tests
    find jscpd, as they do in the checkout.
    """
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "base"
        git(root, "worktree", "add", "--detach", "--quiet", str(path), commit)
        try:
            if (root / "node_modules").is_dir():
                (path / "node_modules").symlink_to(root / "node_modules")
            yield path
        finally:
            git(root, "worktree", "remove", "--force", str(path))


def pr_report(root: Path, base_ref: str, found: Tools) -> list[str]:
    """Return the table and `Not measured:` lines of the PR form."""
    merge_base = git(root, "merge-base", base_ref, "HEAD").strip()
    changed = changes(root, merge_base)
    header = ["| Metric | Where | Base | Head |", "|---|---|---|---|"]
    if not changed:
        return header + not_measured(found, {})
    rcfile = root / "pyproject.toml"
    head = measure(root, rcfile, found)
    with worktree(root, merge_base) as path:
        base = measure(path, rcfile, found)
    trees = {"base": base, "head": head}
    drop_unmeasured(trees)
    return header + list(pr_rows(changed, head, base)) + not_measured(found, trees)


def codebase_report(root: Path, found: Tools) -> list[str]:
    """Return the table and `Not measured:` lines of the codebase form."""
    head = measure(root, root / "pyproject.toml", found)
    trees = {"head": head}
    drop_unmeasured(trees)
    header = ["| Metric | Where | Value |", "|---|---|---|"]
    return header + list(codebase_rows(head)) + not_measured(found, trees)


def main() -> int:
    """Print the report of the checkout in the current folder."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    forms = parser.add_mutually_exclusive_group()
    forms.add_argument(
        "--base", default="origin/main", help="the PR base (origin/main)"
    )
    forms.add_argument("--codebase", action="store_true", help="the codebase form")
    args = parser.parse_args()
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    head, found = head_line(root), tools()
    if args.codebase:
        body = codebase_report(root, found)
    else:
        body = pr_report(root, args.base, found)
    print("\n".join([head, tools_line(found), "", *body]))  # noqa: T201
    return 0


if __name__ == "__main__":
    sys.exit(main())
