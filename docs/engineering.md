# Engineering rules

LibRag's project rules. The project rules win over the `python-fastapi` profile and the shared rules of craft.

## Architecture

- **Stateful parts behind a boundary.** EPUB originals go through the file store in `file_store_dir`, metadata goes through SQLAlchemy, and ingestion runs in the worker process, which polls the job table. Do not add Redis or a queue library. Source: `docs/adr/0001-vercel-ready-boundaries.md`.
- **Embed through an API.** Embed passages and queries through LiteLLM, with the same model for both. Do not load a local embedding model. Source: `docs/adr/0002-api-embeddings-local-reranker.md`.
- **Retrieval inside Qdrant.** Each passage has a dense vector and a BM25 sparse vector in Qdrant, and one Qdrant query fuses them with Reciprocal Rank Fusion. Do not add a separate keyword index. Source: `docs/adr/0003-hybrid-retrieval-in-qdrant.md`.
- **No orchestration framework.** The pipelines call Qdrant, LiteLLM, and the reranker directly. Do not add LangChain, LlamaIndex, or a similar framework without a measured advantage. Source: `docs/adr/0004-no-orchestration-framework.md`.

## App and routes

- **Shared clients on app.state.** The lifespan of `create_app()` puts the settings and the shared clients on `app.state`, and a route reads them from `request.app.state`. Source: `src/librag/main.py`. Replaces: profiles/python-fastapi.md **Shared clients through Depends.**
- **One error key.** Every error response that LibRag builds is a JSON object with its message under the key `error`. Source: `src/librag/main.py`.
- **Keep the route list.** A new or removed route updates the exact route list in `tests/integration/test_routes.py`. Source: `tests/integration/test_routes.py`, `.claude/skills/project-verify/SKILL.md`.

## Books

- **Book identity from metadata.** A book's ID comes from its `dc:identifier`, or from its title and author, and a passage ID comes from the book ID and the passage's position. An upload of a book that is already in the library is refused. Do not add book versions. Source: `docs/adr/0006-book-identity.md`.
- **Reindex behind its switch.** The reindex routes, and the Reindex action and the out-of-date state of the Library page, exist only when `LIBRAG_REINDEX_ENABLED` is on. When it is off, the reindex routes answer 404. Retry is always on. Source: `docs/adr/0006-book-identity.md`.

## Tests and checks

- **Fakes by configuration.** The embedder, the reranker, and the LLM each have an in-process fake, which `LIBRAG_AI_PROVIDERS=fake` picks. The tests, the e2e job, and the app driver use the fakes. A test against a real AI API is opt-in and never required. Source: `docs/adr/0005-test-strategy.md`.
- **A real Qdrant in tests.** Tests run against a real Qdrant, never a mock of it. When Qdrant is not ready, a test fails with a message that says how to start it, and never skips. Source: `docs/adr/0005-test-strategy.md`, `.claude/skills/project-verify/SKILL.md`.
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
