# Reduced MVP evaluation

The v0.0.1 benchmark has five development questions, ten frozen held-out questions,
and twelve safety cases. The runner uses the public demo at
`c5ff1bbe5626989dff1eea0262cb7d329cb5588f`. Run with the Python 3.11 development
dependencies installed from the repository root.

```powershell
python eval/run_p4.py eval/results/my-dev-run --split dev
python eval/run_p4.py eval/results/my-heldout-run --allow-external
```

The held-out command sends selected **public fixture** excerpts to NVIDIA NIM.
For this evaluation, NIM is the selected provider. Set `WHISPERER_PROVIDER=nim`,
`NVIDIA_NIM_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`, and your own
`NVIDIA_NIM_API_KEY` in the ignored `.env`. Without `--allow-external`, generation
remains off and the results represent local retrieval only. Use a new output
directory for every run.

All four modes use the same captured source and five-result cutoff. Recall@5
counts answerable questions with at least one labelled span in the top five.
The results also record MRR, full labelled-evidence coverage, and per-question
misses. Graph mode is used for the separate answer, citation, and abstention
checks so the generation comparison uses one provider and context budget.
Citation validity checks captured spans. Semantic support is reviewed separately.
The Ruff and mypy comparison is limited to three supported change examples.

Do not inspect held-out labels during tuning. The runner records exact source,
settings and versions in `manifest.json` and saves raw retrieval, answer, safety,
and stdio MCP results alongside the metrics. Preserve prior held-out runs when
rerunning after a fix.

See the [recorded v0.0.1 run](results/p4-20261211/limitations.md) for the
measured outcomes, Codebase Whisperer demonstrations, and scope limits.
