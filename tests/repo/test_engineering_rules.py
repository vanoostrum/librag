# Copyright (C) 2026 Theo van Oostrum
"""LibRag has its own project rules in `docs/engineering.md`, in craft's format."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROJECT_RULES = ROOT / "docs" / "engineering.md"
CLAUDE_MD = ROOT / "CLAUDE.md"
RULE_SECTIONS = {
    "Architecture": [
        "Stateful parts behind a boundary.",
        "Embed through an API.",
        "Retrieval inside Qdrant.",
        "No orchestration framework.",
    ],
    "App and routes": [
        "Shared clients on app.state.",
        "One error key.",
        "Keep the route list.",
    ],
    "Books": [
        "Book identity from metadata.",
        "Reindex behind its switch.",
    ],
    "Tests and checks": [
        "Fakes by configuration.",
        "A real Qdrant in tests.",
        "No binary fixtures.",
        "Fix the lint, do not ignore it.",
    ],
}
REPLACES = "Replaces: profiles/python-fastapi.md **Shared clients through Depends.**"
# A rule from an approved lesson, as `craft:merge` writes it.
LESSON_SOURCE = re.compile(
    r"Source: lesson, https://github\.com/[\w.-]+/[\w.-]+/pull/\d+$"
)
LESSON_RULE = (
    "- **Name the owner of each check.** Each check says which step runs it. "
    "Source: lesson, https://github.com/vanoostrum/librag/pull/70"
)
METRICS = "## Metrics\n\n| Metric | Threshold |\n|---|---|\n| `file length` | 900 |\n"
# Each `## In CLAUDE.md` bullet, with a phrase that its `CLAUDE.md` line holds.
CLAUDE_RULES = {
    "Use uv.": "managed with **uv**",
    "All checks pass.": "All must pass.",
    "Tests first.": "Write tests first.",
    "Test seams.": "**Test seams.**",
    "Coverage on every run.": "line and branch coverage on every run",
    "Run the checks with the skill.": "How to run and verify: the `project-verify`",
    "Unknown skills.": "**Unknown skills.**",
    "Every change through craft.": "Every code change goes through craft.",
}
BULLET = re.compile(r"^- \*\*(?P<name>.+?)\*\* ", re.MULTILINE)
LINK = re.compile(r"\(\.\./CLAUDE\.md\?plain=1#L(?P<line>\d+)\)")
BOLD = re.compile(r"\*\*.+?\*\*")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# A sentence this short, such as "All must pass.", is a phrase, not a copy.
MIN_COPY_WORDS = 4


def project_rules() -> str:
    """Return the text of LibRag's `docs/engineering.md`."""
    return PROJECT_RULES.read_text(encoding="utf-8")


def with_lessons() -> str:
    """Return the rules after `craft:merge` wrote two approved lessons.

    One lesson goes into a topic section, and one into a new `## Lessons`
    section before `## In CLAUDE.md`, as the format in `craft:rules` says.
    """
    text = project_rules().replace(
        "\n\n## Books\n", f"\n{LESSON_RULE}\n\n## Books\n", 1
    )
    lessons = LESSON_RULE.replace("Name the owner", "Name the reader")
    return text.replace(
        "\n## In CLAUDE.md\n", f"\n## Lessons\n\n{lessons}\n\n## In CLAUDE.md\n", 1
    )


def with_metrics() -> str:
    """Return the rules with lessons and a `## Metrics` table, in their place."""
    return with_lessons().replace(
        "\n## In CLAUDE.md\n", f"\n{METRICS}\n## In CLAUDE.md\n", 1
    )


# Each check below runs on the rules as they are, and with later additions.
TEXTS = pytest.mark.parametrize(
    "rules",
    [project_rules, with_lessons, with_metrics],
    ids=["as-is", "with-lessons", "with-metrics"],
)


def section(text: str, heading: str) -> str:
    """Return the body of the `## <heading>` section of `text`."""
    return text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def headings(text: str) -> list[str]:
    """Return the `##` headings of `text`, in order."""
    return [m.group(1) for m in re.finditer(r"^## (.+)$", text, re.MULTILINE)]


def rule_bullets(text: str, heading: str) -> list[str]:
    """Return the rule bullets of the `## <heading>` section, one string each."""
    body = section(text, heading)
    return [f"- {chunk.strip()}" for chunk in body.split("\n- ")[1:]]


def all_rule_bullets(text: str) -> list[str]:
    """Return the rule bullets of each section but `## Metrics` and CLAUDE.md."""
    return [
        bullet
        for heading in headings(text)
        if heading not in {"Metrics", "In CLAUDE.md"}
        for bullet in rule_bullets(text, heading)
    ]


def claude_lines() -> list[str]:
    """Return the lines of `CLAUDE.md`, so that line n is at index n - 1."""
    return CLAUDE_MD.read_text(encoding="utf-8").splitlines()


# Criterion 2: the format of `docs/engineering.md`.


def test_project_rules_start_with_the_title_and_the_layer_order() -> None:
    """The title comes first, then the line that puts the project rules first."""
    lines = [line for line in project_rules().splitlines() if line]
    assert lines[0] == "# Engineering rules"
    assert (
        "project rules win over the `python-fastapi` profile and the shared"
        in (lines[1])
    )


@TEXTS
def test_project_rules_have_the_sections_in_order(rules: Callable[[], str]) -> None:
    """The topic sections, then `## Lessons` and `## Metrics` if any, then CLAUDE.md."""
    found = headings(rules())
    assert found in (
        [*RULE_SECTIONS, "In CLAUDE.md"],
        [*RULE_SECTIONS, "Lessons", "In CLAUDE.md"],
        [*RULE_SECTIONS, "Lessons", "Metrics", "In CLAUDE.md"],
    )


def test_metrics_must_come_just_before_in_claude_md() -> None:
    """A `## Metrics` table before `## Lessons` breaks the order."""
    text = with_lessons().replace("\n## Lessons\n", f"\n{METRICS}\n## Lessons\n", 1)
    assert headings(text)[-3:] == ["Metrics", "Lessons", "In CLAUDE.md"]
    with pytest.raises(AssertionError):
        test_project_rules_have_the_sections_in_order(lambda: text)


@TEXTS
def test_each_rule_starts_with_a_bold_name(rules: Callable[[], str]) -> None:
    """Each rule bullet of a topic section starts with its bold name."""
    for bullet in all_rule_bullets(rules()):
        assert BULLET.match(bullet), bullet


@TEXTS
def test_each_rule_has_its_source(rules: Callable[[], str]) -> None:
    """Each rule bullet has a `Source:` part: a sentence, or a lesson's PR."""
    for bullet in all_rule_bullets(rules()):
        assert "Source: " in bullet, bullet
        assert bullet.endswith((".", ".**")) or LESSON_SOURCE.search(bullet), bullet


def test_with_lessons_adds_a_rule_and_a_lessons_section() -> None:
    """The second text really holds a lesson rule in a topic and in `## Lessons`."""
    text = with_lessons()
    assert LESSON_RULE in section(text, "App and routes")
    assert "Name the reader" in section(text, "Lessons")


# Criterion 3: each rule, and each source path.


@TEXTS
def test_project_rules_hold_their_rules(rules: Callable[[], str]) -> None:
    """Each section holds its rules in order; an approved lesson may join them."""
    text = rules()
    for heading, names in RULE_SECTIONS.items():
        found = [
            m.group("name")
            for b in rule_bullets(text, heading)
            if (m := BULLET.match(b))
        ]
        assert [name for name in found if name in names] == names, heading


@TEXTS
def test_each_source_path_exists(rules: Callable[[], str]) -> None:
    """Each path in a `Source:` part is a file of the repo; a lesson cites its PR."""
    for bullet in all_rule_bullets(rules()):
        if LESSON_SOURCE.search(bullet):
            continue
        sources = bullet.split("Source: ", 1)[1].split(" Replaces: ", 1)[0]
        paths = re.findall(r"`([^`]+)`", sources)
        assert paths, bullet
        for path in paths:
            assert (ROOT / path).is_file(), path


# Criterion 4: one rule replaces a profile rule.


def test_only_shared_clients_on_app_state_replaces_a_rule() -> None:
    """The one `Replaces:` line ends the rule on `app.state`."""
    text = project_rules()
    assert text.count("Replaces:") == 1
    bullet = next(
        b
        for b in rule_bullets(text, "App and routes")
        if b.startswith("- **Shared clients on app.state.**")
    )
    assert bullet.endswith(REPLACES)


def test_project_rules_set_no_threshold() -> None:
    """LibRag keeps the shared thresholds, so it has no `## Metrics` table."""
    assert "## Metrics" not in project_rules()


# Criterion 5: `## In CLAUDE.md` links the lines and copies none of them.


def test_in_claude_md_links_each_rule_line() -> None:
    """Each bullet links its line of `CLAUDE.md`, and that line holds the rule."""
    bullets = rule_bullets(project_rules(), "In CLAUDE.md")
    names = [m.group("name") for b in bullets if (m := BULLET.match(b))]
    assert names == list(CLAUDE_RULES)
    lines = claude_lines()
    for bullet, phrase in zip(bullets, CLAUDE_RULES.values(), strict=True):
        link = LINK.search(bullet)
        assert link, bullet
        assert phrase in lines[int(link.group("line")) - 1], bullet


def test_project_rules_copy_no_sentence_of_claude_md() -> None:
    """Outside the bold names, no sentence of `CLAUDE.md` is in the rules."""
    rules = BOLD.sub("", project_rules())
    for line in claude_lines():
        for sentence in SENTENCE_END.split(BOLD.sub("", line).strip(" -")):
            if len(sentence.split()) >= MIN_COPY_WORDS:
                assert sentence not in rules, sentence
