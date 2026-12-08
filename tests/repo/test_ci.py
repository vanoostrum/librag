# Copyright (C) 2026 Theo van Oostrum
"""CI and the verify skill print the metric report, and add no required check."""

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ".claude/skills/project-verify/scripts/metric_report.py"
REPORT = (
    f"uv run python {SCRIPT}"
    ' --base "${{ github.event.pull_request.base.sha }}"'
    ' | tee -a "$GITHUB_STEP_SUMMARY"'
)
# The tests run twice in `metrics`, at the merge base and at the head.
METRICS_TIMEOUT_MINUTES = 25


def jobs() -> dict[str, Any]:
    """Return the jobs of `.github/workflows/ci.yml`."""
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]


def runs(job: dict[str, Any]) -> list[str]:
    """Return the `run` command of each step of `job`, on one line each."""
    return [" ".join(step["run"].split()) for step in job["steps"] if "run" in step]


def uses(job: dict[str, Any]) -> list[str]:
    """Return the action of each step of `job` that uses one."""
    return [step["uses"] for step in job["steps"] if "uses" in step]


def skill() -> str:
    """Return the text of the `project-verify` skill."""
    path = ROOT / ".claude" / "skills" / "project-verify" / "SKILL.md"
    return path.read_text(encoding="utf-8")


# Criterion 10: the `metrics` job.


def test_metrics_runs_on_pull_requests_only() -> None:
    """The job runs on a PR, where it has a base to compare with."""
    assert jobs()["metrics"]["if"] == "github.event_name == 'pull_request'"


def test_metrics_checks_out_the_pr_head_with_its_history() -> None:
    """The job measures the PR head, and needs the history for the merge base."""
    checkout = jobs()["metrics"]["steps"][0]
    assert checkout["uses"] == "actions/checkout@v5"
    assert checkout["with"] == {
        "ref": "${{ github.event.pull_request.head.sha }}",
        "fetch-depth": 0,
    }


def test_metrics_prepares_the_tests_as_checks_does() -> None:
    """The tests run twice in `metrics`, so it has what `checks` has for them."""
    checks, metrics = jobs()["checks"], jobs()["metrics"]
    assert metrics["services"] == checks["services"]
    assert metrics["env"] == checks["env"]
    assert "uv sync --frozen --group eval" in runs(metrics)
    wait = next(s for s in checks["steps"] if s.get("name") == "Wait for Qdrant")
    assert wait in metrics["steps"]


def test_metrics_writes_the_report_to_the_job_summary() -> None:
    """The last step runs the script against the PR's base commit."""
    metrics = jobs()["metrics"]
    assert "actions/setup-node@v5" in uses(metrics)
    assert "npm ci" in runs(metrics)
    assert runs(metrics)[-1] == REPORT
    assert metrics["timeout-minutes"] == METRICS_TIMEOUT_MINUTES


def test_required_checks_stay_checks_and_e2e() -> None:
    """The `metrics` job is no required check."""
    config = (ROOT / ".claude" / "craft.md").read_text(encoding="utf-8")
    assert "| Required CI checks | `checks`, `e2e` |" in config


def test_claude_md_names_the_metrics_job() -> None:
    """The `CLAUDE.md` row of `ci.yml` names the `metrics` job."""
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    row = next(
        line for line in text.splitlines() if "`.github/workflows/ci.yml`" in line
    )
    assert "the `metrics` job, which prints the metric report" in row


# The `checks` job runs the script's tests, which need jscpd.


def test_checks_installs_jscpd() -> None:
    """`checks` sets up Node and runs `npm ci` before pytest."""
    checks = jobs()["checks"]
    assert "actions/setup-node@v5" in uses(checks)
    commands = runs(checks)
    assert commands.index("npm ci") < commands.index("uv run pytest")


# Criterion 9: the verify skill.


def test_verify_skill_installs_jscpd() -> None:
    """The install step runs `npm ci` for jscpd."""
    install = skill().split("## Install\n", 1)[1].split("\n## ", 1)[0]
    assert "npm ci" in install


def test_verify_skill_runs_the_report_last() -> None:
    """The verify block ends with the script, and the skill explains its forms."""
    text = skill()
    verify = text.split("## Verify", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
    assert verify.strip().splitlines()[-1] == f"uv run python {SCRIPT}"
    report = text.split("## Metric report\n", 1)[1].split("\n## ", 1)[0]
    assert "`--codebase`" in report
    assert "`--base <ref>`" in report
    assert "never fails the verify" in report
    assert "Return the text of the metric report in full" in text
