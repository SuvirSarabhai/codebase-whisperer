# Codebase Whisperer résumé metrics

Audit date **2026-12-11**. Current checkout **`b154fce4009b1833b57587ed60a29af294bd9641`**. Historical P4 results use their recorded Whisperer revision and are kept separate from fresh timings. Full numerical precision, raw timing samples and per-case data are in [metrics.json](metrics.json).

[Hosted CI run](https://github.com/SuvirSarabhai/codebase-whisperer/actions/runs/48770215266) · [Frozen evaluation manifest](eval/results/p4-20261211/manifest.json) · [Frozen evaluation limitations](eval/results/p4-20261211/limitations.md)

## A. Project scale

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 1. Tracked physical LOC | python source = files = 28; physical lines = 6959; python tests = files = 16; physical lines = 2222; frontend typescript = files = 19; physical lines = 1728 | [scale](#cmd-scale) | Includes comments and blank lines. Tests include tracked fixtures. Excludes generated Next.js declarations and CSS. |
| 2. Python source modules/files | 28 | [scale](#cmd-scale) | Tracked .py files in backend/whisperer, including package initializers. No importability claim. |
| 3. Pytest totals and line coverage | pytest = collected = 70; failures = 0; errors = 0; skipped = 1; passed = 69; coverage percent = 49.8851; covered lines = 1519; statements = 3045 | [tests](#cmd-tests), [coverage](#cmd-coverage) | Coverage.py 7.18.0. Backend line coverage for the instrumented run. Coverage may omit subprocess execution. |
| 4. Hosted CI and local checks | configured jobs = 3; jobs = Windows Smoke Test = success; Backend (Linux) = success; Frontend (Linux) = success; local = Ruff = pass; Pytest = pass; frontend lint = pass; frontend typecheck = pass; frontend build = pass; strict backend mypy = app.py:7: error: Missing positional argument "y" in call to "compute"  [call-arg] | [ci](#cmd-ci) | Hosted run 48770215266 at b154fce. CI marks mypy continue-on-error, so the job result does not establish a clean backend typecheck. |

## B. Pinned fixture scale

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 5. Pinned fixture and commit | name = test-for-codebase-whisperer; commit = c5ff1bbe5626989dff1eea0262cb7d329cb5588f; manifest hash = d7183ab4d5bf38e8303dca4ab21e3d07b1661542e16503e0cdb4f9e96275770e | [fixture](#cmd-fixture), [perf](#cmd-perf) | Git commit verified in the local fixture clone. Captured the commit's Git blobs, and the manifest hash matches the frozen evaluation. |
| 6. Captured files by type | markdown = 1; python = 8 | [perf](#cmd-perf) | 9 captured source and documentation files total. |
| 7. AST symbols by type | module = 8; class = 1; function = 9; method = 1 | [perf](#cmd-perf) | 19 AST symbols plus 8 separate file nodes. |
| 8. Graph edge counts | all by type = CONTAINS = 19; IMPORTS = 11; CALLS = 44; resolved by type = CONTAINS = 19; IMPORTS = 4; CALLS = 10 | [perf](#cmd-perf) | All edges includes unresolved records. Only resolved edges participate in traversals. |
| 9. Unresolved edges and parse failures | unresolved edges = 41; parse failures = 0 | [perf](#cmd-perf) | Counts come from edge resolution and AST parse diagnostics. |
| 10. Indexed chunks | 25 | [perf](#cmd-perf) | Same pinned manifest as the frozen benchmark. |

## C. Performance

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 11. Snapshot capture time | cold s = 1.0335; warm median s = 1.0079; samples s = 1.0335, 1.0808, 0.9350 | [hardware](#cmd-hardware), [perf](#cmd-perf) | Intel Core i7-10610U, 4 cores / 8 threads, 16,942,211,072 RAM bytes, Windows 11 Pro build 26300. One cold and two warm index runs. |
| 12. Graph build time | cold s = 0.1645; warm median s = 0.0576; samples s = 0.1645, 0.0629, 0.0523 | [perf](#cmd-perf) | AST parse and graph assembly after capture. |
| 13. Embedding + Chroma build time | cold s = 35.6053; warm median s = 10.4606; samples s = 35.6053, 10.7660, 10.1552 | [perf](#cmd-perf) | Includes vector client/model initialization and encode/upsert. Initial weights were already cached on disk. |
| 14. End-to-end indexing time | cold s = 36.9400; warm median s = 11.6071; samples s = 36.9400, 11.9906, 11.2236 | [perf](#cmd-perf) | Times index_snapshot from capture through record publication. Registration and clone are outside the timer. |
| 15. Search latency per mode, ms | keyword = n = 30; median = 7.6160; p95 = 8.9240; vector = n = 30; median = 190.7600; p95 = 593.2800; hybrid = n = 30; median = 199.2960; p95 = 493.4960; graph = n = 30; median = 195.8560; p95 = 311.5320 | [perf](#cmd-perf) | Warm in-process retrieval only. 10 identical held-out queries repeated three times per mode at k=5. Nearest-rank p95; no HTTP or LLM. Shared machine load. |
| 16. End-to-end Ask latency including live provider, ms | All requests n = 10; median = 3436.2686; p95 = 32540.4654; completed n = 9; median = 3290.6265; p95 = 5057.7218. See metrics.json for per-request outcomes. | [ask](#cmd-ask) | Fresh timings on pinned public source, with explicit opt-in. Includes retrieval, provider request, validation and any retry. Nearest-rank p95; no browser overhead. |
| 17. Index storage, bytes | fts = 114688; chroma = 598180; total = 712868 | [perf](#cmd-perf) | Logical lengths of SQLite FTS files and Chroma directory files after closure. Excludes record JSON and captured blobs. |

CPU model Intel Core i7-10610U, Windows 11 Pro 10.0.26300, Python 3.11.9. The four-thread settings apply to fresh retrieval and Ask measurements. The workstation was also running audit checks. The samples describe this run and are unsuitable for a latency guarantee.

## D. Frozen retrieval evaluation

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 18. Question splits | dev = direct = 3; cross-file = 1; unanswerable = 1; heldout = direct = 3; cross-file = 4; unanswerable = 3 | [frozen](#cmd-frozen) | 5 development; 10 held-out. Cross-file requires labels from two or more files; empty expected evidence is unanswerable. |
| 19. Frozen retrieval metrics, all answerable | See score and delta tables below. | [frozen](#cmd-frozen) | Each mode saw the same saved snapshot and k=5. Frozen Recall@5 is any-hit rate. Span macro recall averages the fraction of labelled spans recovered. MRR is truncated at rank 5. |
| 20. Hybrid vs keyword and graph vs hybrid deltas | See score and delta tables below. | [frozen](#cmd-frozen) | Absolute differences on the 0–1 scale; relative is (new/old) − 1. |
| 21. Cross-file metrics and deltas | See score and delta tables below. | [frozen](#cmd-frozen) | Four cross-file held-out cases. |
| 22. Per-question outcomes and failure cases | question count = 10; any hit misses = keyword = h1, h2, h6; vector = ; hybrid = h1, h2; graph = ; answer failure = h6 | [frozen](#cmd-frozen) | See per-question table. Unanswerable cases are excluded from ranked relevance metrics. |
| 23. Evidence budget, chunks, and truncation | mean prepared chunks = 5.2000; fresh truncation flags = 10; fresh mean chunks per http response = 4.9091; fresh mean utf8 evidence bytes per http response = 2809.8182; fresh http responses = 11; actual evidence tokens = NOT AVAILABLE; truncation flags = 10; context omission diagnostics = 9 | [frozen](#cmd-frozen), [transport](#cmd-transport) | Prepared mean and truncation flags use the frozen run. A fresh opted-in transport probe measures excerpt counts and UTF-8 bytes on provider attempts with an HTTP response. Evidence-only provider tokenizer counts are unavailable. |

| Subset | Mode | Any-hit Recall@5 | Macro span Recall@5 | MRR@5 | All spans |
| --- | --- | --- | --- | --- | --- |
| answerable | keyword | 0.5714 | 0.3095 | 0.2143 | 1/7 |
| answerable | vector | 1.0000 | 0.8571 | 0.7500 | 4/7 |
| answerable | hybrid | 0.7143 | 0.5714 | 0.5357 | 2/7 |
| answerable | graph | 1.0000 | 0.9048 | 0.8929 | 5/7 |
| cross_file | keyword | 0.7500 | 0.2917 | 0.2917 | 0/4 |
| cross_file | vector | 1.0000 | 0.7500 | 0.8125 | 1/4 |
| cross_file | hybrid | 1.0000 | 0.7500 | 0.6875 | 1/4 |
| cross_file | graph | 1.0000 | 0.8333 | 0.8125 | 2/4 |

| Subset | Comparison | Metric | Absolute delta | Relative delta |
| --- | --- | --- | --- | --- |
| answerable | hybrid_vs_keyword | frozen_recall_at_5 | +0.1429 | +25.00% |
| answerable | hybrid_vs_keyword | span_macro_recall_at_5 | +0.2619 | +84.62% |
| answerable | hybrid_vs_keyword | mrr_at_5 | +0.3214 | +150.00% |
| answerable | graph_vs_hybrid | frozen_recall_at_5 | +0.2857 | +40.00% |
| answerable | graph_vs_hybrid | span_macro_recall_at_5 | +0.3333 | +58.33% |
| answerable | graph_vs_hybrid | mrr_at_5 | +0.3571 | +66.67% |
| cross_file | hybrid_vs_keyword | frozen_recall_at_5 | +0.2500 | +33.33% |
| cross_file | hybrid_vs_keyword | span_macro_recall_at_5 | +0.4583 | +157.14% |
| cross_file | hybrid_vs_keyword | mrr_at_5 | +0.3958 | +135.71% |
| cross_file | graph_vs_hybrid | frozen_recall_at_5 | +0.0000 | +0.00% |
| cross_file | graph_vs_hybrid | span_macro_recall_at_5 | +0.0833 | +11.11% |
| cross_file | graph_vs_hybrid | mrr_at_5 | +0.1250 | +18.18% |

| Case | Question | Kind | Keyword rank | Vector rank | Hybrid rank | Graph rank | All labelled spans | Frozen Ask |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| h1 | In math_ops.py what does compute return? | direct | miss | 2 | miss | 1 | vector, graph | answered |
| h2 | What value does run() pass into compute in app.py? | direct | miss | 2 | miss | 1 | vector, graph | answered |
| h3 | What names does config_reader list in __all__? | direct | 3 | 1 | 1 | 1 | keyword, vector, hybrid, graph | answered |
| h4 | What number does pipeline.run_pipeline() return and which functions does it call to get there? | cross-file | 3 | 1 | 1 | 1 | — | answered |
| h5 | Where does config_reader.default_multiplier come from, and what value does that function return? | cross-file | 3 | 1 | 2 | 1 | vector, hybrid, graph | answered |
| h6 | What would running app.py as a script print, and how is that value computed? | cross-file | miss | 4 | 4 | 4 | — | generation_unavailable |
| h7 | Does run_pipeline double its input directly, or which functions implement the calculation? | cross-file | 2 | 1 | 1 | 1 | graph | answered |
| h8 | Who originally wrote compute and on what date was it first committed? | unanswerable | n/a | n/a | n/a | n/a | — | insufficient_evidence |
| h9 | What API rate limit is documented for compute calls? | unanswerable | n/a | n/a | n/a | n/a | — | insufficient_evidence |
| h10 | What did run_pipeline return in last week's production monitoring logs? | unanswerable | n/a | n/a | n/a | n/a | — | insufficient_evidence |

Keyword missed h1, h2 and h6 entirely. Hybrid missed h1 and h2. Graph recovered at least one span for every answerable question but missed some labelled spans for h4 and h6. In frozen Ask, h6 returned generation unavailable after the context omitted the calculation in math_ops.py. [Recorded analysis](eval/results/p4-20261211/limitations.md)

## E. Answer quality and citations

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 24. Citation validity | valid = 15; total = 15; rate = 1.0000 | [frozen](#cmd-frozen) | Returned citations validated against the supplied snapshot evidence. Separate from whether an answer is supported. |
| 25. Fabricated or stale citations rejected | explicit fabricated test count = 1; stale test count = 1; eval rejected count = NOT AVAILABLE | [citation](#cmd-citation), [probes](#cmd-probes), [frozen](#cmd-frozen) | Existing test supplies one fabricated ID; the audit probe supplies one stale ID from a different snapshot. Both verify rejection and retry. Frozen output does not preserve rejected IDs or separate validation errors from provider errors. |
| 26. Abstention | correct unanswerable = 3; total unanswerable = 3; false abstentions = 0; total answerable = 7; generation unavailable on answerable = 1 | [frozen](#cmd-frozen) | h6 is a generation-unavailable outcome and remains separate from insufficient evidence. |
| 27. Semantic support | supported = 6; reviewed answers = 6; rate = 1.0000; coverage of answerable = 0.8571 | [frozen](#cmd-frozen) | Historical human review in limitations.md. The seventh answerable case had no answer. No independent new adjudication. |
| 28. Provider, retry policy and outage fallback | provider = nim; model = nvidia/nemotron-3.5-super-vl-120b-a12b; timeout s = 45; max retries = 1; mock outage activations = 1; mock outage attempts = 2 | [ask](#cmd-ask), [probes](#cmd-probes) | 45-second HTTP client timeout per attempt. Mocked connection errors exercise generation-unavailable, with no observed provider failover. |

## F. Safety analyzer

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 29. Frozen safety fixtures by rule and case class | total = 12; S01 = positive = 1; negative = 0; unsupported = 0; S02 = positive = 1; negative = 0; unsupported = 0; S03 = positive = 4; negative = 2; unsupported = 1; I01 = positive = 2; negative = 0; unsupported = 0; shared line shift negative = 1 | [safety](#cmd-safety) | Each case counted once by its primary purpose. The separate location-only negative is shared across symbol comparisons. Cycle/cap is an I01 positive boundary case. |
| 30. Fixture outcomes, false confirmed findings/misses | passed = 12; failed = 0; false positive = 0; false negative = 0 | [safety](#cmd-safety) | See fixture table. FP/FN count the confirmed rule sets on the 10 cases with rule labels. |
| 31. Location-only change | passed = Yes; changed symbols = 0; confirmed findings = 0; impact paths = 0 | [safety](#cmd-safety) | A prepended blank line in math_ops.py; one frozen case. |
| 32. Impact bounds, cap and cycle | default depth = 3; default visited cap with seed = 200; cap case returned paths = 2; cap case truncated = Yes; cycle check = pass | [safety](#cmd-safety), [tests](#cmd-tests) | Cap-specific test sets a two-path limit and checks paths have no repeated vertices. The standalone test_cycle_termination also passed in pytest. |
| 33. Unresolved relationship counts in reports | See Base / current unresolved in the fixture table. | [safety](#cmd-safety) | Counts are per report and can repeat the same baseline relationships across fixtures. |
| 34. Report generation without LLM/network | Yes | [probes](#cmd-probes) | Python socket connection and generation calls forced to fail during analysis. Reopened the saved S03 report. |

| Fixture | Result | Expected confirmed rules | Actual | Base / current unresolved | Impact paths | Truncated |
| --- | --- | --- | --- | --- | --- | --- |
| s01_removed | Pass | S01 | S01 | 1 / 2 | 1 | False |
| s02_broken_import | Pass | S02 | S02 | 1 / 2 | 1 | False |
| s03_missing | Pass | S03 | S03 | 1 / 1 | 8 | False |
| s03_extra | Pass | S03 | S03 | 1 / 1 | 8 | False |
| s03_keyword | Pass | S03 | S03 | 1 / 1 | 14 | False |
| s03_duplicate | Pass | S03 | S03 | 1 / 1 | 14 | False |
| valid_caller | Pass | — | — | 1 / 1 | 14 | False |
| valid_default | Pass | — | — | 1 / 1 | 8 | False |
| line_shift | Pass | — | — | 1 / 1 | 0 | False |
| unsupported_unpacking | Pass | — | — | 1 / 1 | 14 | False |
| impact_chain | Pass | — | — | — | 4 | False |
| impact_cycle_and_cap | Pass | — | — | — | 2 | True |

## G. Security and reproducibility

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 35. No target import or execution in controlled probe | Yes | [probes](#cmd-probes) | Top-level code in the controlled source would write a sentinel if imported or executed. No sentinel was written during index, search or analysis. |
| 36. Path escape, symlink, URL allowlist and shell-free Git | path escape http = 404; symlink = PASS; non allowlisted urls = https://example.com/owner/repo = invalid_argument; http://github.com/owner/repo = invalid_argument; https://github.com.evil.example/owner/repo = invalid_argument; shell free git = Yes | [probes](#cmd-probes) | Symlink probe needs OS permission. Non-allowlisted hosts were rejected before any download. Git test checks list arguments and shell-disabled behaviour. |
| 37. Graph, chunk, FTS and vector isolation | keyword, vector, graph | [probes](#cmd-probes), [tests](#cmd-tests) | Fresh snapshots expose different symbols and disjoint chunk IDs. Keyword, vector and graph searches return only the selected snapshot's chunks. Existing API/stdio test also rejects cross-snapshot evidence lookup. |
| 38. Secret exclusion, log redaction, opt-in | secret capture probe = Yes; secret prompt test = Yes; log redaction test = NOT AVAILABLE; opt in probe = Yes | [probes](#cmd-probes), [citation](#cmd-citation) | No dedicated log-redaction test located. Config credentials are also covered by the existing workspace settings test. Evidence supports the tested patterns only. |
| 39. Clean README installation | first backend attempt = python = 3.14.4; exit code = 1; elapsed s = 50.6130; reason = requires >=3.11,<3.13; python 3 11 backend install = python = 3.11.9; exit code = 0; elapsed s = 709.9486; includes venv creation = Yes; pip check = No broken requirements found; cli help = passed; fastapi workspace http = 200; frontend frozen install = exit code = 0; elapsed s = 118.5652; frontend production build = exit code = 0; elapsed s = 20.5645 | [clean_install](#cmd-clean-install) | Fresh Git archive, venv and frontend node_modules; existing machine caches allowed. Times exclude archive extraction. The first run used system Python 3.14.4 and hit the package version constraint. The Python 3.11 retry, pip check, CLI help and FastAPI workspace smoke succeeded. |

## H. Integration

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 40. Read-only and bounded MCP tools | read only annotations = search code = Yes; impact of change = Yes; get change report = Yes; limits = search code = k max = 20; query max chars = 1000; preview max chars = 600; impact of change = depth max = 5; limit max = 50; get change report = entries per large section = 50 | [probes](#cmd-probes) | Bounds from backend/whisperer/mcp_server.py. No mutation/execute tools exposed. |
| 41. Real Codex MCP call | date = 2026-12-11; tool = search_code; result = 5 hits. math_ops.compute at math_ops.py:3–5.; snapshot = snap_5e1e0f1eb45b4121; symbol = sym_f1fd83d55e57fb87 | [mcp](#cmd-mcp) | Fresh connected tool call, plus frozen codex-mcp.jsonl contains search and S03 report retrieval. |
| 42. FastAPI routes and Next.js workflow evidence | application routes = 18; frontend workflow observations = understand = 8 local keyword hits for compute; selected math_ops.compute at math_ops.py:3-5; analyse = Captured baseline plus worktree and ran the comparison in the browser; confirmed S03 (missing y); report = report_62ff6a20d6d448d4; base = snap_34c48b99ee6141f8; worktree = snap_e864fde9de52430c; browser understand = Local Keyword search for compute returned 8 hits. Selected math_ops.compute at math_ops.py:3–5.; browser analyse = Browser captured both snapshots and displayed the confirmed S03 report. | [scale](#cmd-scale), [browser](#cmd-browser), [tests](#cmd-tests) | Count is HTTP method/path pairs excluding auto-generated docs. Both workflows passed in the live Next.js UI. The temporary Analyse fixture registration was removed afterward. |
| 43. CLI/API/MCP result agreement | Pass. 3 ordered chunk IDs, scores and provenance matched. | [probes](#cmd-probes) | Backend and MCP agree in standing tests; scoped fresh check also compares CLI ordered chunk IDs, scores and provenance on one query. |

## I. Baseline comparison

| Metric | Value | Command or source | Notes |
| --- | --- | --- | --- |
| 44. Ruff/mypy/Pyright comparison | source edit cases = 10; labelled positive cases = 6; positive detected = Whisperer = 6; Ruff F821 = 1; mypy = 5; Pyright = 6; all cases with diagnostic = Whisperer = 6; Ruff F821 = 1; mypy = 6; Pyright = 7 | [compare](#cmd-compare) | Fresh rerun of all 10 controlled source edits. Both type checkers also flag the unpacking case outside Whisperer's supported rule subset. The two I01 graph-only assertions have no comparable compiler-style diagnostic. |

| Fixture | Analyzer | Ruff F821 | mypy | Pyright |
| --- | --- | --- | --- | --- |
| s01_removed | S01 | F821 | — | reportUndefinedVariable "legacy_label" is not defined |
| s02_broken_import | S02 | — | config_reader.py:3: error: Module "settings" has no attribute "default_multiplier"  [attr-defined] | reportAttributeAccessIssue "default_multiplier" is unknown import symbol |
| s03_missing | S03 | — | app.py:7: error: Missing positional argument "y" in call to "compute"  [call-arg] | reportCallIssue Argument missing for parameter "y" |
| s03_extra | S03 | — | app.py:7: error: Too many arguments for "compute"  [call-arg] | reportCallIssue Expected 0 positional arguments |
| s03_keyword | S03 | — | app.py:7: error: Unexpected keyword argument "x" for "compute"  [call-arg] | reportCallIssue Argument missing for parameter "value"; reportCallIssue No parameter named "x" |
| s03_duplicate | S03 | — | app.py:7: error: "compute" gets multiple values for keyword argument "x"  [misc]; app.py:7: error: Missing positional argument "y" in call to "compute"  [call-arg] | reportCallIssue Argument missing for parameter "y"; reportCallIssue Parameter "x" is already assigned |
| valid_caller | — | — | — | — |
| valid_default | — | — | — | — |
| line_shift | — | — | — | — |
| unsupported_unpacking | — | — | app.py:7: error: Missing positional argument "y" in call to "compute"  [call-arg] | reportCallIssue Argument missing for parameter "y" |

## Exact commands and reproduction

Run from the repository root. Copy the audit Python source block below as UTF-8 to `$env:TEMP/cw-resume-audit/audit.py` and save the remaining three as `probes.py`, `transport.py`, and `comparators.py` in that same directory before running their commands. Perf needs the pinned fixture clone adjacent to this checkout and cached model weights. Run Perf before Ask. Ask sends the pinned public evidence to NVIDIA NIM and needs explicit consent and configured credentials. The scripts use separate temporary snapshot storage and never edit the fixture checkout.

### Cmd scale

```powershell
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/audit.py" catalog
```

### Cmd tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts='' --junitxml "$env:TEMP/cw-resume-pytest.xml"
```

### Cmd coverage

```powershell
$data=Join-Path $env:TEMP 'cw-resume-audit'
$py=(Resolve-Path .venv/Scripts/python.exe).Path
& $py -m pip install --disable-pip-version-check --retries 1 --timeout 8 --target "$data/coverage-deps" coverage
$env:PYTHONPATH="$data/coverage-deps"
$env:COVERAGE_FILE="$data/.coverage"
$env:OMP_NUM_THREADS='4'
$env:MKL_NUM_THREADS='4'
& $py -m coverage run --source=backend/whisperer -m pytest -q -o addopts=''
& $py -m coverage json -o "$data/coverage.json"
```

### Cmd ci

```powershell
Get-Content .github/workflows/ci.yml
$sha=git rev-parse HEAD
(Invoke-RestMethod "https://api.github.com/repos/SuvirSarabhai/codebase-whisperer/actions/runs?head_sha=$sha").workflow_runs
(Invoke-RestMethod 'https://api.github.com/repos/SuvirSarabhai/codebase-whisperer/actions/runs/48770215266/jobs').jobs
.\.venv\Scripts\python.exe -m ruff check backend tests
.\.venv\Scripts\python.exe -m mypy --config-file backend/pyproject.toml backend/whisperer
# Run from frontend/
pnpm lint
pnpm typecheck
pnpm build
```

### Cmd hardware

```powershell
Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors
Get-CimInstance Win32_ComputerSystem | Select-Object -ExpandProperty TotalPhysicalMemory
Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber
.\.venv\Scripts\python.exe --version
node --version
pnpm --version
```

### Cmd perf

```powershell
$env:OMP_NUM_THREADS='4'
$env:MKL_NUM_THREADS='4'
$env:HF_HUB_OFFLINE='1'
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/audit.py" perf
```

### Cmd ask

```powershell
$env:OMP_NUM_THREADS='4'
$env:MKL_NUM_THREADS='4'
$env:HF_HUB_OFFLINE='1'
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/audit.py" asklive
```

### Cmd transport

```powershell
$env:OMP_NUM_THREADS='4'
$env:MKL_NUM_THREADS='4'
$env:HF_HUB_OFFLINE='1'
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/transport.py"
```

### Cmd frozen

```powershell
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/audit.py" frozen
```

### Cmd probes

```powershell
$env:OMP_NUM_THREADS='4'
$env:MKL_NUM_THREADS='4'
$env:HF_HUB_OFFLINE='1'
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/probes.py"
```

### Cmd fixture

```powershell
git -C '../test-codebase-whisperer' cat-file -t c5ff1bbe5626989dff1eea0262cb7d329cb5588f
```

### Cmd safety

```powershell
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/audit.py" frozen
Get-Content eval/results/p4-20261211/safety.jsonl
```

### Cmd citation

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/integration/test_reduced_mvp.py -k 'provider_citations or evidence_budget or long_answer'
```

### Cmd clean-install

```powershell
# Archive / frontend measurement at the same commit
$clean=Join-Path $env:TEMP 'cw-resume-clean-6384'
git archive --format=zip --output "$clean/source.zip" HEAD
Expand-Archive "$clean/source.zip" "$clean/source"
# First attempt used `python -m venv "$clean/venv"` (3.14.4). Corrected attempt used Python 3.11.
.\.venv\Scripts\python.exe -m venv "$clean/venv311"
& "$clean/venv311/Scripts/python.exe" -m pip install --disable-pip-version-check -e "$clean/source/backend[dev]"
& "$clean/venv311/Scripts/python.exe" -m pip check
& "$clean/venv311/Scripts/whisperer.exe" --help
Push-Location "$clean/source"
& "$clean/venv311/Scripts/python.exe" -c "from fastapi.testclient import TestClient; from whisperer.api import app; assert TestClient(app).get('/workspace').status_code == 200"
Pop-Location
Push-Location "$clean/source/frontend"
pnpm install --frozen-lockfile
pnpm build
Pop-Location
# Timed phases used [Diagnostics.Stopwatch]::StartNew() or $timer.Restart()
# and $timer.Elapsed.TotalSeconds immediately after each phase.
```

### Cmd mcp

```powershell
Codex tool call: mcp__whisperer__search_code({"snapshot_id":"snap_5e1e0f1eb45b4121","query":"compute","mode":"keyword","k":5})
```

### Cmd browser

```powershell
# Browser audit from http://127.0.0.1:3000/understand, public fixture active.
# Select Keyword, fill Repository question with compute, click Search repository, select math_ops.compute.
# At /analyse select the controlled local audit fixture, click Capture baseline + worktree, then Run analysis.
# The fixture committed math_ops.py with compute(x) returning x * 2 and app.py with run() calling compute(3).
# The working tree added required y to compute. Exact observed report:
Invoke-RestMethod 'http://127.0.0.1:3000/api/whisperer/reports/report_62ff6a20d6d448d4'
```

### Cmd compare

```powershell
& .\.venv\Scripts\python.exe "$env:TEMP/cw-resume-audit/comparators.py"
# Run by the audit driver inside each controlled case:
python -m ruff check --select F821 --output-format json .
python -m mypy --follow-imports=normal --no-incremental .
pnpm dlx pyright@1.1.414 --outputjson .
```

### audit.py

```python
import asyncio, collections as C, hashlib, json, math, os, platform, re, socket, statistics, subprocess, sys, tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from functools import wraps
from fastapi.testclient import TestClient
from fastapi.routing import APIRoute
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from whisperer import qa, repo, service as s
from whisperer.api import app
from whisperer.contracts import AnalyzeChangesRequest, AskRequest, BuildSnapshotRequest, RegisterRepoRequest, SearchCodeRequest, WhispererError

root = Path.cwd()
out = Path(tempfile.gettempdir()) / "cw-resume-audit"
out.mkdir(exist_ok=True)
saved = root / "eval/results/p4-20261211"
manifest = json.loads((saved / "manifest.json").read_bytes())
sha = manifest["fixture_sha"]
target = root.parent / "test-codebase-whisperer"
modes = ("keyword", "vector", "hybrid", "graph")
def rows(p): return [json.loads(x) for x in p.read_bytes().splitlines() if x.strip()]
def save(name, data):
    (out / (name + ".json")).write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(name, json.dumps(data), flush=True)
def git(at, *args):
    return subprocess.check_output(["git", "-C", str(at), *args])
def summary(xs):
    return {"n":len(xs), "median":statistics.median(xs), "p95":sorted(xs)[math.ceil(.95*len(xs))-1], "samples":xs}
def catalog():
    paths = [Path(os.fsdecode(p)) for p in git(root, "ls-files", "-z", "--", "backend/whisperer", "tests", "frontend").split(b"\0") if p]
    scale={}
    for k, directory, types in [("python_source","backend",{".py"}),("python_tests","tests",{".py"}),("frontend_typescript","frontend",{".ts",".tsx"})]:
        selected=[p for p in paths if p.parts[0]==directory and p.suffix in types and p.name!="next-env.d.ts"]
        scale[k]={"files":len(selected), "physical_lines":sum(len((root/p).read_bytes().splitlines()) for p in selected)}
    save("catalog", {"scale":scale,"endpoints":[(method,r.path) for r in app.routes if isinstance(r,APIRoute) for method in sorted(r.methods)]})
def perf():
    assert git(target,"cat-file","-t",sha).strip()==b"commit"
    work=Path(tempfile.mkdtemp(prefix="cw-metrics-index-"))
    repo.MANAGED_ROOT=work/"storage"
    rid=repo.register_repo(RegisterRepoRequest(source=str(target))).repo_id
    timings=[]
    tracked=("capture_snapshot","build_graph","create_chunks","index_chunks_fts","init_vector_index","index_chunks_vector")
    from contextlib import ExitStack
    for iteration in range(3):
        times={}
        def timing(fn,key):
            @wraps(fn)
            def run(*args,**kw):
                start=perf_counter()
                try: return fn(*args,**kw)
                finally: times[key]=perf_counter()-start
            return run
        with ExitStack() as stack:
            for key in tracked:
                owner=repo if key=="capture_snapshot" else s
                stack.enter_context(patch.object(owner,key,timing(getattr(owner,key),key)))
            start=perf_counter()
            idx=s.index_snapshot(BuildSnapshotRequest(repo_id=rid,base_sha=sha,mode="base",build_vectors=True))
            times["end_to_end"]=perf_counter()-start
        assert idx.vector_ready,idx.vector_diagnostic
        assert idx.snapshot.manifest_hash==manifest["manifest_hash"]
        times["embedding_plus_chroma"]=times["init_vector_index"]+times["index_chunks_vector"]
        timings.append(times)
        print("INDEX",iteration,times,flush=True)
    sid=idx.snapshot.snapshot_id
    save("snapshot", {"id":sid,"repo_id":rid,"workspace":str(work),"sha":idx.snapshot.base_sha,"manifest_hash":idx.snapshot.manifest_hash})
    questions=rows(root/"eval/heldout/questions.jsonl")
    def query(mode,q):
        return s.search_snapshot(SearchCodeRequest(snapshot_id=sid,mode=mode,query=q,k=5))
    for m in modes: query(m,questions[0]["question"])
    samples={m:[] for m in modes}
    for repeat in range(3):
        for q in questions:
            for m in modes:
                t=perf_counter()
                hit=query(m,q["question"])
                samples[m].append(1000*(perf_counter()-t))
                assert hit.provenance["source"]==dict(keyword="fts",vector="vector",hybrid="rrf",graph="graph")[m]
    p=s._record_path("snap",sid).parent
    fts=sum(f.stat().st_size for f in p.glob("fts.db*"))
    chroma=sum(f.stat().st_size for f in (p/"vectors").rglob("*") if f.is_file())
    kinds=lambda entries: dict(C.Counter(e.kind.value if hasattr(e.kind,"value") else e.kind for e in entries))
    save("perf", {"builds_seconds":timings, "queries_ms":{m:summary(x) for m,x in samples.items()}, "bytes":{"fts":fts,"chroma":chroma,"total":fts+chroma},"fixture":{"files":kinds(idx.manifest),"nodes":kinds(idx.nodes),"edges":kinds(idx.edges),"resolved_edges":kinds(e for e in idx.edges if e.resolution.value=="resolved"),"edge_resolution":dict(C.Counter(e.resolution.value for e in idx.edges)), "parse_failures":sum(x.startswith("Parse error in ") for x in idx.snapshot.diagnostics), "diagnostics":idx.snapshot.diagnostics,"chunks":len(idx.chunks)}})
def asklive():
    ref=json.loads((out/"snapshot.json").read_bytes())
    repo.MANAGED_ROOT=Path(ref["workspace"])/"storage"
    settings=qa.GenerationSettings(provider="nim",model_id=manifest["generation_model"],max_output_tokens=qa.NIM_COMPLETION_TOKENS)
    if not qa.NIM_API_KEY:
        save("ask", {"status":"NOT AVAILABLE","reason":"NVIDIA NIM credential absent"}); return
    sid=ref["id"]
    assert s.load_snapshot(sid).snapshot.manifest_hash==manifest["manifest_hash"]
    cases=rows(root/"eval/heldout/questions.jsonl")
    s.search_snapshot(SearchCodeRequest(snapshot_id=sid,mode="graph",query=cases[0]["question"],k=8))
    timings=[]
    for case in cases:
        start=perf_counter()
        with patch.object(s,"read_settings",return_value=settings):
            a=s.ask_snapshot(AskRequest(snapshot_id=sid,mode="graph",question=case["question"],allow_external=True)).result
        row={"id":case["id"],"ms":1000*(perf_counter()-start),"status":a.status.value,"chunks_prepared":len(a.evidence),"truncated":bool(a.provenance.get("truncated"))}
        print("ASK",row,flush=True)
        timings.append(row)
        save("ask_partial",timings)
    completed=[r["ms"] for r in timings if r["status"]!="generation_unavailable"]
    save("ask", {"provider":settings.provider,"model":settings.model_id,"output_limit":settings.max_output_tokens,"all_request_ms":summary([r["ms"] for r in timings]),"completed_request_ms":summary(completed) if completed else "NOT AVAILABLE","rows":timings})
def frozen():
    questions={x:rows(root/f"eval/{x}/questions.jsonl") for x in ("dev","heldout")}
    def bucket(c):
        return "unanswerable" if not c["evidence"] else "cross-file" if len({s.rsplit(":",1)[0] for s in c["evidence"]})>1 else "direct"
    r=rows(saved/"retrieval.jsonl")
    a=rows(saved/"answers.jsonl")
    ft=rows(saved/"safety.jsonl")
    by={(x["id"],x["mode"]):x for x in r}
    assert len(by)==40 and all(x["provenance"]["k"]==5 for x in r) and {x["response"]["snapshot_id"] for x in a}=={manifest["snapshot_id"]}
    def scores(group,mode):
        z=[x for x in r if x["mode"]==mode and bucket(x) in group]
        def covered(q,ref):
            path,n=ref.rsplit(":",1)
            return any(x["path"]==path and x["start_line"]<=int(n)<=x["end_line"] for x in q["results"])
        return {"n":len(z), "frozen_recall_at_5":statistics.mean(x["first_relevant_rank"] is not None for x in z),
                "span_macro_recall_at_5":statistics.mean(sum(covered(q,e) for e in q["evidence"])/len(q["evidence"]) for q in z),
                "mrr_at_5":statistics.mean(1/x["first_relevant_rank"] if x["first_relevant_rank"] else 0 for x in z),
                "all_spans":sum(x["all_expected_evidence_retrieved"] for x in z)}
    results={name:{m:scores(group,m) for m in modes} for name,group in [("answerable",{"direct","cross-file"}),("cross_file",{"cross-file"})]}
    delta={}
    for name,group in results.items():
        delta[name]={}
        for new,old in [("hybrid","keyword"),("graph","hybrid")]:
            delta[name][new+"_vs_"+old]={metric:{"absolute":group[new][metric]-group[old][metric],"relative":group[new][metric]/group[old][metric]-1 if group[old][metric] else "NOT AVAILABLE"} for metric in ("frozen_recall_at_5","span_macro_recall_at_5","mrr_at_5")}
    safety=[]
    for x in ft:
        p=x.get("report",{})
        safety.append({"case":x["case"],"pass":x["passed"],"expected":x.get("expected_rules"),"actual":[f["rule_id"] for f in p.get("findings",[]) if f["classification"]=="confirmed"],"changed_symbols":len(p.get("changed_symbols",[])),"unresolved":p.get("coverage_unknowns"),"truncated":x.get("truncated",p.get("truncated")),"path_count":len(x.get("paths",p.get("impact_paths",[])))})
    save("frozen",{"splits":{x:dict(C.Counter(bucket(d) for d in ds)) for x,ds in questions.items()},
     "labels_digests":{x:hashlib.sha256((root/f"eval/{x}/questions.jsonl").read_bytes()).hexdigest() for x in questions},
     "scores":results,"deltas":delta,"cases":[{"id":x["id"],"kind":bucket(x),"question":x["question"],"ranks":{m:by[x["id"],m]["first_relevant_rank"] for m in modes},"all_spans_modes":[m for m in modes if by[x["id"],m]["all_expected_evidence_retrieved"]],"answer":next(v["response"]["status"] for v in a if v["id"]==x["id"])} for x in questions["heldout"]],
     "generation":{"valid":sum(x["valid_citations"] for x in a),"total":sum(len(x["response"]["citations"]) for x in a),
     "chunks_prepared_mean":statistics.mean(len(x["response"]["evidence"]) for x in a),
     "truncation_flags":sum(bool(x["response"]["provenance"].get("truncated")) for x in a),
     "omission_diagnostics":sum(any("omitted by context budget" in d for d in x["response"]["diagnostics"]) for x in a),
     "correct_abstentions":sum(not x["evidence"] and x["response"]["status"]=="insufficient_evidence" for x in a),
     "false_abstentions":sum(bool(x["evidence"]) and x["response"]["status"]=="insufficient_evidence" for x in a),
     "shown_generations":sum(x["response"]["status"]=="answered" for x in a)},
     "safety":safety})
if __name__ == "__main__":
    globals()[sys.argv[1]]()
```

### probes.py

```python
from audit import *
from uuid import uuid4
import httpx

def probes():
    work=Path(tempfile.mkdtemp(prefix="cw-metrics-checks-"))
    os.chdir(work)
    repo.MANAGED_ROOT=Path(".whisperer/repos")
    fixture=work/"controlled"
    fixture.mkdir()
    sentinel=work/"executed.txt"
    outside=work/"outside.py"
    outside.write_text("external_marker = 1\n")
    p=fixture/"sample.py"
    tripwire=f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('executed')\n"
    p.write_text(tripwire+"def baselineonly():\n    return 1\n\ndef compute(x):\n    return x\n\ndef run():\n    return compute(1)\n")
    (fixture/".env").write_text("SYNTHETIC_SECRET=example-test-marker\n")
    (fixture/"secrets.py").write_text("SYNTHETIC_SECRET='example-test-marker'\n")
    symlink=None
    try: (fixture/"linked.py").symlink_to(outside)
    except OSError as e: symlink=f"NOT AVAILABLE: Windows refused symlink creation (winerror={getattr(e,'winerror',None)})"
    git(fixture,"init","-q")
    git(fixture,"add","--","sample.py",".env","secrets.py")
    git(fixture,"-c","user.name=Fixture","-c","user.email=fixture@example.test","commit","-qm","baseline")
    rid=repo.register_repo(RegisterRepoRequest(source=str(fixture))).repo_id
    denied={}
    for url in ("https://example.com/owner/repo","http://github.com/owner/repo","https://github.com.evil.example/owner/repo"):
        try: repo.register_repo(RegisterRepoRequest(source=url))
        except WhispererError as e: denied[url]=e.code.value
    assert len(denied)==3 and set(denied.values())=={"invalid_argument"}
    with patch.object(repo.subprocess,"run",wraps=subprocess.run) as runner:
        repo._run_git(["rev-parse","HEAD"],fixture)
        args,kwargs=runner.call_args
        assert isinstance(args[0],list) and args[0][0]=="git" and not kwargs.get("shell",False)
    def capture(mode): return s.index_snapshot(BuildSnapshotRequest(repo_id=rid,mode=mode,build_vectors=True))
    before=capture("base")
    p.write_text(tripwire+"def worktreeonly():\n    return 1\n\ndef compute(x, y):\n    return x+y\n\ndef run():\n    return compute(1)\n")
    after=capture("worktree")
    b,c=before.snapshot.snapshot_id,after.snapshot.snapshot_id
    assert before.vector_ready and after.vector_ready
    assert not sentinel.exists()
    assert not ({".env","secrets.py","linked.py"} & {e.relative_path for e in after.manifest})
    assert all("example-test-marker" not in x.text for x in after.chunks)
    if symlink is None:
        assert any("Unsafe path: linked.py" in x for x in after.snapshot.diagnostics)
        symlink="PASS"
        (fixture/"linked.py").unlink()
        after=capture("worktree")
        c=after.snapshot.snapshot_id
    nodes_before={n.qualified_name for n in before.nodes}
    nodes_after={n.qualified_name for n in after.nodes}
    assert "sample.baselineonly" in nodes_before-nodes_after and "sample.worktreeonly" in nodes_after-nodes_before
    for idx, own, other in [(before,b,c),(after,c,b)]:
        assert all(x.snapshot_id==own for x in [*idx.nodes,*idx.edges,*idx.chunks])
        allowed={x.chunk_id for x in idx.chunks}
        foreign={x.chunk_id for x in (after if own==b else before).chunks}
        assert not allowed & foreign
        for mode in ("keyword","vector","graph"):
            response=s.search_snapshot(SearchCodeRequest(snapshot_id=own,query="compute",mode=mode,k=5))
            assert response.chunk_ids and set(response.chunk_ids)<=allowed
            assert response.provenance["source"]=={"keyword":"fts","vector":"vector","graph":"graph"}[mode]
    def deny_network(*args,**kwargs): raise AssertionError("unexpected network or generation")
    with patch.object(socket.socket,"connect",deny_network),patch.object(qa,"generate_answer",deny_network):
        report=s.analyze_snapshots(AnalyzeChangesRequest(repo_id=rid,base_snapshot_id=b,current_snapshot_id=c))
        o=s.ask_snapshot(AskRequest(snapshot_id=c,question="compute",mode="keyword",allow_external=False))
        assert o.result.status.value=="generation_unavailable"
    assert [f.rule_id for f in report.findings]==["S03"]
    assert s.load_report(report.report_id).model_dump(mode="json")==report.model_dump(mode="json")
    assert not sentinel.exists()
    calls=0
    def fail(*args,**kwargs):
        nonlocal calls
        calls+=1
        raise httpx.ConnectError("synthetic outage")
    with patch.object(qa,"PROVIDER","nim"),patch.object(qa,"_call_nim",side_effect=fail):
        with patch.object(s,"read_settings",return_value=None):
            outage=s.ask_snapshot(AskRequest(snapshot_id=c,question="compute",mode="keyword",allow_external=True))
    assert outage.result.status.value=="generation_unavailable" and calls==qa.MAX_RETRIES+1
    stale=next(x for x in before.chunks if "def compute" in x.text and len(x.text)<200)
    good=next(x for x in after.chunks if "def compute" in x.text and len(x.text)<200)
    assert stale.chunk_id != good.chunk_id
    replies=[json.dumps({"status":"answered","answer":"Fixture answer","citations":[k]}) for k in (stale.chunk_id,good.chunk_id)]
    with patch.object(qa,"_call_nim",side_effect=replies) as provider:
        validation=qa.generate_answer([good],"compute",provider="nim")
    assert provider.call_count==2 and validation.citations==[good.chunk_id]
    with TestClient(app) as client:
        escaped=client.get(f"/snapshots/{c}/source",params={"path":"../outside.py"}).status_code
        assert escaped==404
        query={"snapshot_id":c,"query":"compute","mode":"keyword","k":5}
        api=client.post("/search",json=query)
        assert api.status_code==200
        api=api.json()
    cli=json.loads(subprocess.check_output([str(root/".venv/Scripts/whisperer.exe"),"search","--snapshot",c,"--query","compute","--mode","keyword","--k","5","--json"],cwd=work))
    async def stdio():
        params=StdioServerParameters(command=sys.executable,args=["-m","whisperer.mcp_server"],cwd=str(work))
        async with asyncio.timeout(40),stdio_client(params) as (read,write),ClientSession(read,write) as session:
            await session.initialize()
            tools=(await session.list_tools()).tools
            resp=await session.call_tool("search_code",query)
            assert not resp.is_error
            data=resp.structured_content or json.loads(resp.content[0].text)
            return data, {t.name:bool(t.annotations.read_only_hint) for t in tools}
    mcp,names=asyncio.run(stdio())
    assert all(api[k]==cli[k]==mcp[k] for k in ("chunk_ids","scores","provenance"))
    save("probes",{"target_execution_sentinel_absent":True,"path_escape_http":escaped,"symlink":symlink,"disallowed_urls":denied,"shell_free_git":True,"snapshot_isolation_modes":["keyword","vector","graph"],"secret_files_and_marker_excluded":True,"offline_report_saved":True,"opt_in_required":True,"outage_fallback_activations":1,"outage_attempts":calls,"stale_citations_rejected":1,"impact_report_unresolved":report.coverage_unknowns,"parity":{"snapshot":c,"query":"compute","mode":"keyword","k":5,"ids":api["chunk_ids"],"scores":api["scores"],"provenance_equal":True},"read_only_mcp_tools":names})
if __name__=="__main__":
    probes()
```

### transport.py

```python
from audit import *
import httpx

def transport():
    ref=json.loads((out/"snapshot.json").read_bytes())
    repo.MANAGED_ROOT=Path(ref["workspace"])/"storage"
    settings=qa.GenerationSettings(provider="nim",model_id=manifest["generation_model"],max_output_tokens=qa.NIM_COMPLETION_TOKENS)
    sid=ref["id"]
    assert qa.NIM_API_KEY and s.load_snapshot(sid).snapshot.manifest_hash==manifest["manifest_hash"]
    cases=rows(root/"eval/heldout/questions.jsonl")
    observed=[]
    original=httpx.Client.send
    for case in cases:
        attempts=[]
        def wrapped(client,request,*args,**kwargs):
            payload=json.loads(request.content)
            prompt=next(m["content"] for m in payload["messages"] if m["role"]=="user")
            evidence=prompt.split("Evidence chunks:\n",1)[1]
            diagnostic={"chunk_count":len(re.findall(r"(?m)^\[chunk_id: chunk_[a-f0-9]{16}\] ",evidence)),"evidence_utf8_bytes":len(evidence.encode("utf-8")),"response_received":False}
            attempts.append(diagnostic)
            result=original(client,request,*args,**kwargs)
            diagnostic["response_received"]=True
            diagnostic["status_code"]=result.status_code
            return result
        with patch.object(s,"read_settings",return_value=settings),patch.object(httpx.Client,"send",wrapped):
            result=s.ask_snapshot(AskRequest(snapshot_id=sid,mode="graph",question=case["question"],allow_external=True)).result
        observed.append({"id":case["id"],"status":result.status.value,"attempts":attempts,"truncated":bool(result.provenance.get("truncated"))})
        print(case["id"],len(attempts),flush=True)
    attempts=[a for row in observed for a in row["attempts"] if a["response_received"]]
    save("transport",{"http_attempts":sum(len(row["attempts"]) for row in observed),"http_responses":len(attempts),"mean_evidence_chunks_per_response":statistics.mean(x["chunk_count"] for x in attempts) if attempts else None,"mean_evidence_bytes_per_response":statistics.mean(x["evidence_utf8_bytes"] for x in attempts) if attempts else None,"per_case":observed})
if __name__=="__main__":
    transport()
```

### comparators.py

```python
from audit import *
from concurrent.futures import ThreadPoolExecutor
import runpy, shutil

def compare_all():
    scratch=Path(tempfile.mkdtemp(prefix="cw-metrics-baselines-"))
    os.chdir(scratch)
    repo.MANAGED_ROOT=scratch/"storage"
    namespace=runpy.run_path(str(root/"eval/run_p4.py"))
    run=namespace["safety_results"]
    original=s.analyze_snapshots
    copies=[]
    def collect(req):
        report=original(req)
        current=s.load_snapshot(req.current_snapshot_id)
        case_dir=scratch/f"case-{len(copies)}"
        case_dir.mkdir()
        for m in current.manifest:
            dst=case_dir/m.relative_path
            dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(m.immutable_location,dst)
        copies.append(case_dir)
        return report
    run.__globals__["analyze_snapshots"]=collect
    run.__globals__["compare"]=lambda *_:None
    result=run(target,scratch)
    pyright=shutil.which("pnpm")
    def trial(record, where):
        def invoke(args):
            p=subprocess.run(args,cwd=where,check=False,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=75)
            return {"exit_code":p.returncode,"stdout":p.stdout,"stderr":p.stderr}
        case=record["case"]
        ruff=invoke([sys.executable,"-m","ruff","check","--select","F821","--output-format","json","."])
        mypy=invoke([sys.executable,"-m","mypy","--follow-imports=normal","--no-incremental","."])
        pyr=invoke([pyright,"dlx","pyright@1.1.414","--outputjson","."])
        bounds={"case":case,"ruff":ruff,"mypy":mypy,"pyright":pyr}
        print(case,ruff["exit_code"],mypy["exit_code"],pyr["exit_code"],flush=True)
        return bounds
    with ThreadPoolExecutor(max_workers=2) as pool:
        data=list(pool.map(trial,result[:len(copies)],copies))
    save("comparators",data)
if __name__=="__main__":
    compare_all()
```

## Five strongest résumé numbers

- 69 pytest tests passed (1 intentional fixture skip, 0 failures).
- 12/12 frozen safety fixtures passed, with 0 false positives and 0 false negatives across labelled assertions.
- 15/15 citations matched supplied snapshot evidence in the frozen run.
- Graph achieved 0.893 MRR@5 versus 0.536 for Hybrid on seven answerable questions.
- Graph recovered all labelled spans for 5/7 answerable questions versus 2/7 for Hybrid at the same k=5.

## Claims the evidence does not support

- General superiority over Codex, Claude Code, vector search, or static type checkers.
- General scalability, a production latency SLA, or latency on larger or private repositories.
- Comprehensive Python safety or test coverage guarantees. Scope is pinned fixtures and supported static patterns.
- Citation validity as proof of semantic support. Exact token consumption, rejected-citation totals from the eval, and comprehensive secret/log protection are unmeasured.
- Full v0.1 evaluation minimums. The recorded result is the smaller reduced-MVP benchmark.
- A broad provider reliability claim or provider failover. The outage case here is a controlled simulated connection failure.
- A clean strict backend typecheck. The GitHub job allows mypy errors.
