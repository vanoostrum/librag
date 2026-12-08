# Engineering rules

LibRag's project rules. A decision that an ADR in `docs/adr/` records is not repeated here. The project rules win over the `python-fastapi` profile and the shared rules of craft.

## App and routes

- **Shared clients on app.state.** The lifespan of `create_app()` puts the settings and the shared clients on `app.state`, and a route reads them from `request.app.state`. Source: `src/librag/main.py`. Replaces: profiles/python-fastapi.md **Shared clients through Depends.**
- **One error key.** Every error response that LibRag builds is a JSON object with its message under the key `error`. Source: `src/librag/main.py`.
- **Keep the route list.** A new or removed route updates the exact route list in `tests/integration/test_routes.py`. Source: `tests/integration/test_routes.py`, `.claude/skills/project-verify/SKILL.md`.

## Tests and checks

- **Fail when Qdrant is down.** When Qdrant is not ready, a test fails with a message that says how to start it, and never skips. Source: `.claude/skills/project-verify/SKILL.md`.
- **No binary fixtures.** Tests write their EPUBs with `tests/epubs.py`. The repo holds no binary EPUB. Source: `tests/epubs.py`.
- **Fix the lint, do not ignore it.** Ruff runs with all rules. Fix the code that Ruff flags. A needed ignore covers one line and gives its reason. Source: `pyproject.toml`, `.claude/skills/project-verify/SKILL.md`.

## In CLAUDE.md

These rules are in `CLAUDE.md`. Each bullet links its line.

- **Use uv.** [CLAUDE.md line 16](../CLAUDE.md?plain=1#L16)
- **All checks pass.** [CLAUDE.md line 17](../CLAUDE.md?plain=1#L17)
- **Tests first.** [CLAUDE.md line 18](../CLAUDE.md?plain=1#L18)
- **Test seams.** [CLAUDE.md line 19](../CLAUDE.md?plain=1#L19)
- **Coverage on every run.** [CLAUDE.md line 20](../CLAUDE.md?plain=1#L20)
- **Run the checks with the skill.** [CLAUDE.md line 21](../CLAUDE.md?plain=1#L21)
- **Unknown skills.** [CLAUDE.md line 23](../CLAUDE.md?plain=1#L23)
- **Every change through craft.** [CLAUDE.md line 31](../CLAUDE.md?plain=1#L31)
