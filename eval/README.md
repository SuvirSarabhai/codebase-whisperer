# Evaluation

`dev/` is for tuning; `heldout/` is for frozen evaluation only. Both are empty placeholders. Plan 10 development and 20 held-out Q&A cases (8 direct, 8 cross-file, 4 unanswerable), plus at least 20 safety cases across positive, negative, unsupported and impact/test scenarios.

Do not inspect held-out labels during development or tuning. Freeze settings before evaluation. Use identical snapshots and evidence budgets across keyword/vector/hybrid/graph comparisons; distinguish citation validity from semantic support and safety findings from potential impact.

Store actual runs in `results/<run_id>/`: `manifest.json`, `retrieval.jsonl`, `safety.jsonl`, `agent.jsonl`, `metrics.json` and `limitations.md`. Record commit/snapshot IDs, hardware, versions, provider/model, settings, failures and unavailable metrics. No fabricated sample results; preserve original frozen evaluation after fixes.
