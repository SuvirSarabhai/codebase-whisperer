"use client";
import { useState } from "react";
import Link from "next/link";
import { Activity, ChevronRight, Download, FileCode2, GitFork, Play, TriangleAlert } from "lucide-react";
import { api, dateLabel, downloadJson, post, reportLabel, snapshotLabel, type ChangeReport, type Finding, type ReportRef } from "@/lib/api";
import { Badge, CopyButton, Empty, LabelEditor, Message, PageHeading, Panel, Select, SourcePreview } from "./ui";
import { useWorkspace, WorkspacePicker } from "./workspace";

const ruleNames: Record<string, string> = {
  S01: "Removed referenced symbol", S02: "Broken internal import", S03: "Incompatible function arguments",
  S04: "Removed test", S05: "Newly skipped test",
};
const tone = (severity: string) => severity === "high" || severity === "critical" ? "danger" : "warning";

export function Analyse() {
  const state = useWorkspace();
  const id = state.repo?.repo_id;
  const [selection, setSelection] = useState<{ repo?: string; base?: string; current?: string }>({});
  const [result, setResult] = useState<ChangeReport>();
  const [findingId, setFindingId] = useState("");
  const [filter, setFilter] = useState("all");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const remote = state.repo?.source_kind === "github";
  const baselines = state.snapshots.filter((snapshot) => snapshot.mode === "base" && snapshot.status === "ready");
  const worktrees = state.snapshots.filter((snapshot) => snapshot.mode === "worktree" && snapshot.status === "ready");
  const sameRepo = selection.repo === id;
  const baseline = baselines.find((snapshot) => sameRepo && snapshot.snapshot_id === selection.base) ?? baselines[0];
  const current = worktrees.find((snapshot) => sameRepo && snapshot.snapshot_id === selection.current) ??
    worktrees.find((snapshot) => snapshot.base_sha === baseline?.base_sha) ?? worktrees[0];
  const report = result?.repo_id === id ? result : undefined;
  const saved = state.catalog?.reports.filter((report) => report.repo_id === id) ?? [];
  const activeReport = saved.find((item) => item.report_id === report?.report_id);
  const snapshotName = (identifier: string) => {
    const snapshot = state.snapshots.find((item) => item.snapshot_id === identifier);
    return snapshot ? snapshotLabel(snapshot) : identifier;
  };
  const visible = report?.findings.filter((item) => filter === "all" || item.severity === filter) ?? [];
  const finding = visible.find((item) => item.finding_id === findingId) ?? visible[0];
  const mismatch = !!(baseline && current && baseline.base_sha !== current.base_sha);

  async function capture() {
    if (!id) return;
    setBusy("Capturing snapshots…"); setError("");
    try {
      const pair = await state.runIndexing(id, async () => {
        const base = await post<{ snapshot_id: string }>("/repos/" + id + "/snapshots", {
          repo_id: id, mode: "base", build_vectors: false,
        });
        const info = await api<{ base_sha: string }>("/snapshots/" + base.snapshot_id);
        const tree = await post<{ snapshot_id: string }>("/repos/" + id + "/snapshots", {
          repo_id: id, mode: "worktree", base_sha: info.base_sha, build_vectors: false,
        });
        return { repo: id, base: base.snapshot_id, current: tree.snapshot_id };
      });
      setSelection(pair);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(""); }
  }
  async function fetchAndCompare() {
    if (!id || !baseline) return;
    setBusy("Fetching and comparing commits…"); setError(""); setNotice("");
    try {
      const compared = await state.runIndexing(id, () =>
        post<{ report_id: string | null; current_snapshot_id: string }>("/repos/" + id + "/fetch-compare", {
          baseline_snapshot_id: baseline.snapshot_id,
        }));
      if (compared.report_id) {
        await run(compared.report_id);
      } else {
        setNotice("The GitHub ref still points to the selected baseline commit.");
      }
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(""); }
  }
  async function run(reportId?: string) {
    setBusy(reportId ? "Loading report…" : "Analysing changes…"); setError(""); setNotice("");
    try {
      const idToRead = reportId ?? (await post<{ report_id: string }>("/analyze", {
        repo_id: id, base_snapshot_id: baseline?.snapshot_id, current_snapshot_id: current?.snapshot_id,
      })).report_id;
      const result = await api<ChangeReport>("/reports/" + idToRead);
      setResult(result); setFindingId(""); setFilter("all");
      setSelection({ repo: result.repo_id, base: result.base_snapshot_id, current: result.current_snapshot_id });
      await state.reload();
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(""); }
  }
  function previews(item: Finding) {
    const groups: { label: string; snapshot: string; source: ReportRef[] }[] = [
      { label: "Baseline", snapshot: report!.base_snapshot_id, source: item.base_evidence },
      { label: remote ? "Fetched commit" : "Working tree", snapshot: report!.current_snapshot_id, source: item.current_evidence },
    ];
    return groups.map((group) => <div key={group.label} className="stack"><h3>{group.label}</h3>
      {group.source.length ? group.source.slice(0, 5).map((ref, i) => ref.path && ref.span &&
        <SourcePreview key={i} snapshotId={group.snapshot} reference={{
          path: ref.path, start_line: ref.span[0], end_line: ref.span[1],
        }} />) : <p className="muted">No captured source reference.</p>}</div>);
  }
  const changedSelection = report && (report.base_snapshot_id !== baseline?.snapshot_id ||
    (!remote && report.current_snapshot_id !== current?.snapshot_id));

  return <>
    <PageHeading title="Analyse changes" description="Compare a baseline with your working tree or the latest commit on GitHub." />
    <Panel className="analysis-controls"><div className="panel-body">
      <div className="analysis-form"><WorkspacePicker snapshot={false} />
        <Select label="Baseline snapshot" value={baseline?.snapshot_id ?? ""} onChange={(e) =>
          setSelection({ repo: id, base: e.target.value, current: undefined })}>
          {!baselines.length && <option value="">No baseline snapshots</option>}
          {baselines.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{snapshotLabel(snapshot)} · {dateLabel(snapshot.created_at)}</option>)}
        </Select>
        {remote ? <div className="field"><span>Compare against</span>
          <strong>{state.repo?.default_ref === "HEAD" ? "GitHub default branch" : state.repo?.default_ref}</strong>
        </div> : <Select label="Current snapshot" value={current?.snapshot_id ?? ""} onChange={(e) =>
          setSelection({ repo: id, base: baseline?.snapshot_id, current: e.target.value })}>
          {!worktrees.length && <option value="">No working-tree snapshots</option>}
          {worktrees.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{snapshotLabel(snapshot)} · {dateLabel(snapshot.created_at)}</option>)}
        </Select>}
        {remote ? <button className="button primary" disabled={!!busy || !baseline || !!state.indexingMessage || !!state.error}
          onClick={() => void fetchAndCompare()}><Play size={16} />Fetch latest and compare</button>
          : <button className="button primary" disabled={!!busy || !id || !baseline || !current || mismatch}
            onClick={() => void run()}><Play size={16} />Run analysis</button>}
      </div>
      <div className="analysis-actions">
        {!remote && <button className="button secondary" disabled={!!busy || !state.repo?.available ||
          !!state.indexingMessage || !!state.error} onClick={() => void capture()}>
          <GitFork size={16} />Capture baseline + worktree</button>}
        {saved.length > 0 && <Select label="Saved report" value={report?.report_id ?? ""} onChange={(e) => { if (e.target.value) void run(e.target.value); }} disabled={!!busy}>
          <option value="">Open a saved report…</option>
          {saved.map((item) => <option key={item.report_id} value={item.report_id}>{reportLabel(item)}</option>)}
        </Select>}
      </div>
      {state.indexingMessage && <Message tone="note">{state.indexingMessage}</Message>}
      {remote && !baseline && <Message tone="note">Index this repository in Repositories to create a baseline snapshot.</Message>}
      {!busy && state.repo?.source_kind === "local" && !state.repo.available && <Message tone="note">
        The local checkout is unavailable. Restore the folder to capture new snapshots.</Message>}
      {!remote && mismatch && <Message tone="note">Choose snapshots with the same base commit, or capture a fresh pair.</Message>}
      {notice && <Message tone="note">{notice}</Message>}
      {busy && <div className="loading compact" role="status">{busy}</div>}
      {error && <Message>{error}</Message>}
    </div></Panel>
    {report ? <>
      {changedSelection && <Message tone="note">The displayed report belongs to the previously analysed snapshot pair.</Message>}
      <div className="metrics panel">
        {[["Confirmed findings", report.findings.filter((f) => f.classification === "confirmed").length, TriangleAlert],
          ["Potentially impacted", new Set(report.impact_paths.map((path) => path.reachable_symbol)).size, Activity],
          ["Changed symbols", report.changed_symbols.length, GitFork],
          ["Files cited", new Set(report.findings.flatMap((f) => [...f.base_evidence, ...f.current_evidence]).map((ref) => ref.path).filter(Boolean)).size, FileCode2]
        ].map(([label, value, MetricIcon]) => {
          const Icon = MetricIcon as typeof Activity;
          return <div className="metric" key={String(label)}><Icon size={20} /><div><strong>{String(value)}</strong><span>{String(label)}</span></div></div>;
        })}
      </div>
      <div className="analysis-grid">
        <Panel title={"Findings (" + report.findings.length + ")"} icon={<TriangleAlert size={17} />}>
          <div className="panel-body stack"><Select label="Severity" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="all">All severities</option>
            {Array.from(new Set(report.findings.map((item) => item.severity))).map((severity) => <option key={severity}>{severity}</option>)}
          </Select>
          {visible.length ? visible.map((item) => <button key={item.finding_id}
            className={"finding-card " + (finding?.finding_id === item.finding_id ? "active" : "")}
            onClick={() => setFindingId(item.finding_id)}><span><strong>{item.rule_id} · {ruleNames[item.rule_id] ?? "Finding"}</strong>
              <Badge tone={tone(item.severity)}>{item.severity}</Badge></span><p>{item.explanation}</p></button>)
            : <Empty title={report.findings.length ? "No matches for this filter" : "No supported findings detected"} />}
          </div>
        </Panel>
        <div className="stack">
          <Panel title={finding ? finding.rule_id + " · " + (ruleNames[finding.rule_id] ?? "Finding") : "Report details"}
            action={finding && <Badge tone={tone(finding.severity)}>{finding.classification}</Badge>}>
            <div className="panel-body stack">
              {finding && <><p>{finding.explanation}</p><div className="split-preview">{previews(finding)}</div></>}
              <div className="report-meta"><span><strong>{activeReport?.label || "Change report"}</strong> <code>{report.report_id}</code></span>
                <CopyButton value={report.report_id} compact label="Copy report ID" />
                <LabelEditor key={report.report_id} id={report.report_id} kind="report"
                  label={activeReport?.label} onSave={state.reload} />
                <CopyButton value={JSON.stringify(report, null, 2)} label="Copy report" />
                <button className="button secondary" onClick={() => downloadJson(report.report_id, report)}><Download size={16} />Export JSON</button></div>
              <div className="report-context">
                <span title={report.base_snapshot_id}>Baseline <strong>{snapshotName(report.base_snapshot_id)}</strong></span>
                <span title={report.current_snapshot_id}>Worktree <strong>{snapshotName(report.current_snapshot_id)}</strong></span></div>
            </div>
          </Panel>
          <Panel title="Potential impact" icon={<GitFork size={17} />}><div className="panel-body stack">
            {report.impact_paths.length ? report.impact_paths.slice(0, 20).map((item, i) => <div className="impact-row" key={i}>
              <Badge>{item.graph}</Badge><div className="impact-path">{item.path.map((step, j) =>
                <span key={j}>{j > 0 && <ChevronRight size={13} />}<code>{step}</code></span>)}</div>
              {!!item.evidence?.length && <div className="muted small">{item.evidence.map((edge) => edge.path + ":" + edge.span?.[0]).join(" · ")}</div>}</div>)
              : <p className="muted">No potential paths were found for these changes.</p>}
            {report.impact_paths.length > 20 && <p className="muted small">Showing 20 paths. Export the report for the rest.</p>}
            {report.test_candidates.length > 0 && <details><summary>{report.test_candidates.length} test candidates</summary>
              <pre>{JSON.stringify(report.test_candidates.slice(0, 20), null, 2)}</pre></details>}
            {report.truncated && <Message tone="note">Impact traversal was truncated.</Message>}
            {Object.keys(report.coverage_unknowns).length > 0 && <div className="coverage">
              {Object.entries(report.coverage_unknowns).map(([key, value]) =>
                <Badge key={key}>{key.replaceAll("_", " ")} · {value}</Badge>)}</div>}
            {report.diagnostics.map((message, i) => <Message tone="note" key={i}>{message}</Message>)}
          </div></Panel>
        </div>
      </div>
    </> : <Panel><Empty title="No comparison open"><p>{state.repo ? "Run analysis on a snapshot pair or open a saved report." :
      <Link href="/repositories">Register a repository to begin.</Link>}</p></Empty></Panel>}
  </>;
}
