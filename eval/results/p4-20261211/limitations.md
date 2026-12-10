# Reduced MVP held-out results

The frozen benchmark ran on Whisperer commit `c6c96b3` and the public demo
fixture at `c5ff1bb`. The five-question development set was exercised before
this ten-question held-out run. The configuration and snapshot manifest are
recorded in [manifest.json](manifest.json).

| Retrieval mode | Recall@5 | MRR@5 | All labelled spans in top five |
| --- | ---: | ---: | ---: |
| Keyword | 0.57 | 0.21 | 1/7 |
| Vector | 1.00 | 0.75 | 4/7 |
| Hybrid | 0.71 | 0.54 | 2/7 |
| Graph | 1.00 | 0.89 | 5/7 |

Recall@5 and MRR use seven answerable questions. Keyword missed `h1`, `h2`,
and `h6`. Hybrid missed `h1` and `h2`. The small fixture and the labelled
spans define the scope of these results.

Graph Q&A produced six answers, three correct abstentions, and one generation
failure on an answerable question (`h6`). All 15 returned citations matched
supplied captured spans. Manual review checked each of the six answers against
its frozen key and the cited source, including the three successful cross-file
answers. In `h6`, the generation context included the main guard and caller
in `app.py` but did not include the implementation in `math_ops.py`. The provider
or citation validation reported generation unavailable. See
[answers.jsonl](answers.jsonl) for the exact evidence and diagnostics.

All 12 safety cases passed. On the three comparison cases, Ruff flagged the
undefined name in S01, and mypy flagged the broken import in S02 and missing
argument in S03. [Pyright 1.1.414](pyright.jsonl) flagged all three. These
command runs checked a limited set of examples.

Three simultaneous calls to a fresh stdio process succeeded in vector, hybrid,
and graph modes in roughly 29 seconds on this machine. The separate
[Codex MCP demonstrations](codex-mcp.jsonl) used already registered demo
snapshots. The local full test run passed 57 tests, with one intentionally
skipped fixture test.

The [GitHub Actions run](https://github.com/SuvirSarabhai/codebase-whisperer/actions/runs/48642679857)
passed the Linux backend and frontend jobs and the Windows CLI/stdio smoke job.
The first local Python clean-install attempt could not resolve PyPI's file host.
GitHub Actions completed fresh dependency installation on both platforms, and
a separate local Windows frontend checkout built from the frozen lockfile.
The project-wide mypy step is advisory because the backend has existing
typing errors. Product lint, tests, builds, and smoke checks gate CI.
