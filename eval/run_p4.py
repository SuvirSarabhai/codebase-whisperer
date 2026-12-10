"""Reproduce the reduced MVP benchmark against the pinned public demo fixture."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from whisperer import qa, retrieval
from whisperer.contracts import (
    AnalyzeChangesRequest,
    AskRequest,
    BuildSnapshotRequest,
    RegisterRepoRequest,
    RetrievalMode,
    SearchCodeRequest,
)
from whisperer.repo import get_registered_repo, register_repo
from whisperer.safety import impact_paths_from
from whisperer.service import (
    analyze_snapshots,
    ask_snapshot,
    index_snapshot,
    search_snapshot,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = "https://github.com/SuvirSarabhai/test-for-codebase-whisperer.git"
FIXTURE_SHA = "c5ff1bbe5626989dff1eea0262cb7d329cb5588f"
SOURCE_FILES = (
    "app.py",
    "math_ops.py",
    "pipeline.py",
    "legacy.py",
    "settings.py",
    "config_reader.py",
)
MODES = tuple(RetrievalMode)
GENERATION_MODE = RetrievalMode.GRAPH
GENERATION_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"


def git(directory, *args):
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=Whisperer QA",
            "-c",
            "user.email=qa@example.test",
            *args,
        ],
        cwd=directory,
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout


def save(path, value):
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def lines(path, records):
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in records),
        encoding="utf-8",
    )


def labels(split):
    return [
        json.loads(line)
        for line in (ROOT / "eval" / split / "questions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]


def overlaps(source, expected):
    path, number = expected.rsplit(":", 1)
    return (
        source["path"] == path
        and source["start_line"] <= int(number) <= source["end_line"]
    )


def retrieval_results(snapshot, cases):
    by_id = {entry.chunk_id: entry for entry in snapshot.chunks}
    for mode in MODES:
        for case in cases:
            response = search_snapshot(
                SearchCodeRequest(
                    snapshot_id=snapshot.snapshot.snapshot_id,
                    mode=mode,
                    query=case["question"],
                    k=5,
                )
            )
            entries = [
                by_id[key].model_dump(
                    mode="json",
                    include={"chunk_id", "path", "start_line", "end_line"},
                )
                for key in response.chunk_ids
            ]
            ranks = [
                i
                for i, item in enumerate(entries, 1)
                if any(overlaps(item, ref) for ref in case["evidence"])
            ]
            yield {
                **case,
                "mode": mode,
                "results": entries,
                "scores": response.scores,
                "first_relevant_rank": min(ranks, default=None),
                "all_expected_evidence_retrieved": bool(case["evidence"])
                and all(
                    any(overlaps(item, ref) for item in entries)
                    for ref in case["evidence"]
                ),
                "provenance": response.provenance,
            }


def generation_results(snapshot, cases, opt_in):
    def answer(case):
        response = ask_snapshot(
            AskRequest(
                snapshot_id=snapshot.snapshot.snapshot_id,
                question=case["question"],
                mode=GENERATION_MODE,
                allow_external=opt_in,
            )
        ).result.model_dump(mode="json")
        supplied = {row["chunk_id"]: row for row in response["evidence"]}
        return {
            **case,
            "response": response,
            "valid_citations": sum(
                supplied.get(row["chunk_id"]) == row for row in response["citations"]
            ),
        }

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(answer, cases))


def safety_results(public_path, scratch):
    target = scratch / "safety-fixture"
    target.mkdir()
    original = {
        name: git(public_path, "show", f"{FIXTURE_SHA}:{name}").decode("utf-8")
        for name in SOURCE_FILES
    }
    original["cycle.py"] = (
        "def first():\n    second()\n\ndef second():\n    first()\n"
        + "".join(f"\ndef caller{i}():\n    first()\n" for i in range(5))
    )
    for path, source in original.items():
        (target / path).write_bytes(source.encode())
    git(target, "init", "-q")
    git(target, "add", "--", *original)
    identity = {
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
    }
    previous = {key: os.environ.get(key) for key in identity}
    try:
        os.environ.update(identity)
        git(target, "commit", "-qm", "Frozen P4 safety baseline")
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    registered = register_repo(RegisterRepoRequest(source=str(target)))

    def capture(mode):
        return index_snapshot(
            BuildSnapshotRequest(
                repo_id=registered.repo_id, mode=mode, build_vectors=False
            )
        )

    baseline = capture("base")
    app = original["app.py"]
    two = "def compute(x: int, y: int) -> int:\n    return x * y\n"
    cases = (
        (
            "s01_removed",
            {"legacy.py": "def render_label():\n    return legacy_label()\n"},
            "S01",
        ),
        ("s02_broken_import", {"settings.py": '"""Export removed."""\n'}, "S02"),
        ("s03_missing", {"math_ops.py": two}, "S03"),
        ("s03_extra", {"math_ops.py": "def compute():\n    return 6\n"}, "S03"),
        (
            "s03_keyword",
            {
                "math_ops.py": "def compute(value):\n    return value * 2\n",
                "app.py": app.replace("compute(3)", "compute(x=3)"),
            },
            "S03",
        ),
        (
            "s03_duplicate",
            {
                "math_ops.py": two,
                "app.py": app.replace("compute(3)", "compute(3, x=2)"),
            },
            "S03",
        ),
        (
            "valid_caller",
            {"math_ops.py": two, "app.py": app.replace("compute(3)", "compute(3, 2)")},
            None,
        ),
        ("valid_default", {"math_ops.py": two.replace("y: int)", "y: int = 2)")}, None),
        ("line_shift", {"math_ops.py": "\n" + original["math_ops.py"]}, None),
        (
            "unsupported_unpacking",
            {"math_ops.py": two, "app.py": app.replace("compute(3)", "compute(*(3,))")},
            None,
        ),
    )
    results = []
    for name, edits, rule in cases:
        for path, source in original.items():
            (target / path).write_bytes(edits.get(path, source).encode())
        current = capture("worktree")
        report = analyze_snapshots(
            AnalyzeChangesRequest(
                repo_id=registered.repo_id,
                base_snapshot_id=baseline.snapshot.snapshot_id,
                current_snapshot_id=current.snapshot.snapshot_id,
            )
        ).model_dump(mode="json")
        findings = [
            item for item in report["findings"] if item["classification"] == "confirmed"
        ]
        expected = [rule] if rule else []
        result = {
            "case": name,
            "expected_rules": expected,
            "report": report,
            "passed": [item["rule_id"] for item in findings] == expected
            and all(
                item["base_evidence"] and item["current_evidence"] for item in findings
            ),
        }
        if name in {"s01_removed", "s02_broken_import", "s03_missing"}:
            result["comparators"] = {
                "ruff": compare(
                    [sys.executable, "-m", "ruff", "check", "--select", "F821", "."],
                    target,
                ),
                "mypy": compare(
                    [sys.executable, "-m", "mypy", "--follow-imports=normal", "."],
                    target,
                ),
            }
        results.append(result)

    graph = baseline.graph()
    compute = next(
        node for node in baseline.nodes if node.qualified_name == "math_ops.compute"
    )
    paths, truncated = impact_paths_from(graph, compute, 3, 200)
    results.append(
        {
            "case": "impact_chain",
            "paths": paths,
            "truncated": truncated,
            "passed": any(
                item["path"] == ["math_ops.compute", "app.run", "pipeline.run_pipeline"]
                and all(edge["span"] for edge in item["evidence"])
                for item in paths
            ),
        }
    )
    first = next(
        node for node in baseline.nodes if node.qualified_name == "cycle.first"
    )
    paths, truncated = impact_paths_from(graph, first, 3, 2)
    results.append(
        {
            "case": "impact_cycle_and_cap",
            "paths": paths,
            "truncated": truncated,
            "passed": truncated
            and len(paths) == 2
            and all(len(set(item["path"])) == len(item["path"]) for item in paths),
        }
    )
    return results


def compare(command, directory):
    run = subprocess.run(
        command, cwd=directory, capture_output=True, text=True, timeout=45, check=False
    )
    return {"exit_code": run.returncode, "stdout": run.stdout, "stderr": run.stderr}


async def stdio_search(snapshot, out):
    with (out / "mcp-server.log").open("w", encoding="utf-8") as log:
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "whisperer.mcp_server"],
            cwd=str(Path.cwd()),
            env={"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1"},
        )
        async with (
            asyncio.timeout(150),
            stdio_client(params, errlog=log) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()

            async def search(mode):
                start = time.monotonic()
                result = await session.call_tool(
                    "search_code",
                    {
                        "snapshot_id": snapshot.snapshot.snapshot_id,
                        "query": "compute",
                        "mode": mode,
                        "k": 5,
                    },
                )
                data = result.structured_content or json.loads(result.content[0].text)
                return {
                    "mode": mode,
                    "elapsed_seconds": round(time.monotonic() - start, 2),
                    "passed": not result.is_error
                    and data["provenance"]["source"] != "fts"
                    and any(
                        item["qualified_name"] == "math_ops.compute"
                        for item in data["evidence"]
                    ),
                    "result": data,
                }

            return await asyncio.gather(
                *(search(mode) for mode in ("vector", "hybrid", "graph"))
            )


def summarize(retrieval_rows, qa_rows, safety_rows, mcp_rows):
    metrics = {"retrieval": {}, "generation": {}, "safety": {}, "mcp": {}}
    for mode in MODES:
        cases = [
            row for row in retrieval_rows if row["mode"] == mode and row["evidence"]
        ]
        count = len(cases)
        metrics["retrieval"][mode] = {
            "answerable_cases": count,
            "recall_at_5": sum(bool(row["first_relevant_rank"]) for row in cases)
            / count,
            "mrr_at_5": sum(
                1 / row["first_relevant_rank"]
                for row in cases
                if row["first_relevant_rank"]
            )
            / count,
            "all_labels_at_5": sum(
                row["all_expected_evidence_retrieved"] for row in cases
            )
            / count,
            "misses": [row["id"] for row in cases if not row["first_relevant_rank"]],
        }
    statuses = [row["response"]["status"] for row in qa_rows]
    metrics["generation"] = {
        "mode": GENERATION_MODE,
        "statuses": {
            status: statuses.count(status) for status in sorted(set(statuses))
        },
        "valid_citations": sum(row["valid_citations"] for row in qa_rows),
        "total_citations": sum(len(row["response"]["citations"]) for row in qa_rows),
        "correct_abstentions": sum(
            not row["evidence"] and row["response"]["status"] == "insufficient_evidence"
            for row in qa_rows
        ),
        "expected_abstentions": sum(not row["evidence"] for row in qa_rows),
    }
    metrics["safety"] = {
        "passed": sum(row["passed"] for row in safety_rows),
        "cases": len(safety_rows),
    }
    metrics["mcp"] = {
        "passed": sum(row["passed"] for row in mcp_rows),
        "cases": len(mcp_rows),
    }
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output", type=Path, help="New directory for benchmark artifacts"
    )
    parser.add_argument("--split", choices=("dev", "heldout"), default="heldout")
    parser.add_argument(
        "--allow-external",
        action="store_true",
        help="Share only the public fixture with NIM",
    )
    args = parser.parse_args()
    if args.allow_external and (qa.PROVIDER, qa.NIM_MODEL) != ("nim", GENERATION_MODEL):
        parser.error(
            "Set WHISPERER_PROVIDER=nim and NVIDIA_NIM_MODEL=" + GENERATION_MODEL
        )
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    cases = labels(args.split)
    start_dir = Path.cwd()
    try:
        with TemporaryDirectory(
            prefix="whisperer-p4-", ignore_cleanup_errors=True
        ) as workspace:
            scratch = Path(workspace)
            os.chdir(scratch)
            public = register_repo(RegisterRepoRequest(source=FIXTURE))
            _, public_path = get_registered_repo(public.repo_id)
            snapshot = index_snapshot(
                BuildSnapshotRequest(
                    repo_id=public.repo_id,
                    mode="base",
                    base_sha=FIXTURE_SHA,
                    build_vectors=True,
                )
            )
            if not snapshot.vector_ready:
                raise RuntimeError(snapshot.vector_diagnostic or "Vector index failed")
            save(
                out / "manifest.json",
                {
                    "whisperer_commit": git(ROOT, "rev-parse", "HEAD").decode().strip(),
                    "fixture": FIXTURE,
                    "fixture_sha": FIXTURE_SHA,
                    "snapshot_id": snapshot.snapshot.snapshot_id,
                    "manifest_hash": snapshot.snapshot.manifest_hash,
                    "split": args.split,
                    "question_labels_sha256": hashlib.sha256(
                        (ROOT / "eval" / args.split / "questions.jsonl").read_bytes()
                    ).hexdigest(),
                    "python": platform.python_version(),
                    "platform": platform.platform(),
                    "processor": platform.processor(),
                    "logical_cpus": os.cpu_count(),
                    "versions": {
                        item: version(item)
                        for item in (
                            "chromadb",
                            "sentence-transformers",
                            "torch",
                            "mcp",
                            "ruff",
                            "mypy",
                        )
                    },
                    "retrieval_modes": MODES,
                    "k": 5,
                    "embedding_model": retrieval.EMBEDDING_MODEL,
                    "provider": qa.PROVIDER if args.allow_external else None,
                    "generation_model": qa.NIM_MODEL if args.allow_external else None,
                    "generation_mode": GENERATION_MODE,
                    "generation_k": 8,
                    "context_budget": qa.MAX_CONTEXT_TOKENS,
                },
            )
            print("Running retrieval", flush=True)
            retrieval_rows = list(retrieval_results(snapshot, cases))
            lines(out / "retrieval.jsonl", retrieval_rows)
            safety_rows = []
            mcp_rows = []
            if args.split == "heldout":
                print("Running safety cases and fresh MCP stdio", flush=True)
                safety_rows = safety_results(public_path, scratch)
                lines(out / "safety.jsonl", safety_rows)
                try:
                    mcp_rows = asyncio.run(stdio_search(snapshot, out))
                except (TimeoutError, RuntimeError, ValueError) as exc:
                    mcp_rows = [{"passed": False, "error": str(exc) or type(exc).__name__}]
                lines(out / "mcp.jsonl", mcp_rows)
            print("Running graph Q&A", flush=True)
            qa_rows = generation_results(snapshot, cases, args.allow_external)
            lines(out / "answers.jsonl", qa_rows)
            metrics = summarize(retrieval_rows, qa_rows, safety_rows, mcp_rows)
            save(out / "metrics.json", metrics)
            print(json.dumps(metrics, indent=2), flush=True)
    finally:
        os.chdir(start_dir)


if __name__ == "__main__":
    main()
