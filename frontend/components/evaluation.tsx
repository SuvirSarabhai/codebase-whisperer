"use client";

import { useEffect, useState } from "react";
import { BarChart3, CheckCircle2, Download, Play, ShieldCheck, TriangleAlert } from "lucide-react";
import { api, downloadJson, evidence, modeLabel, modes, post, reportLabel, spanLabel,
  type Answer, type ChangeReport, type Mode, type SearchResult } from "@/lib/api";
import { Badge, Empty, Message, PageHeading, Panel, Select } from "./ui";
import { useWorkspace, WorkspacePicker } from "./workspace";

interface TestCase { query: string; path: string; line?: number }
interface Outcome {
  mode: Mode; query: string; expected: string; rank: number;
  top: string; valid: number; citations: number; status?: string;
}
interface Run { id: string; snapshot: string; at: string; rows: Outcome[] }
interface SafetyResult { report: string; expected: string; found: string[]; pass: boolean }
const colors = { keyword: "slate", vector: "blue", hybrid: "lilac", graph: "purple" };
const tabs = ["Retrieval comparison", "Citation validity", "Safety benchmark", "Failed cases"] as const;
const storage = "whisperer.evaluation.v1";

function parseCases(value: string): TestCase[] {
  const lines = value.split(/\r?\n/).filter((line) => line.trim());
  if (!lines.length || lines.length > 20) throw new Error("Enter between 1 and 20 labelled queries.");
  return lines.map((line, index) => {
    const [query, path, number, extra] = line.split("\t").map((value) => value.trim());
    if (!query || !path || extra !== undefined || (number && !/^[1-9]\d*$/.test(number))) {
      throw new Error("Line " + (index + 1) + " needs a question, a tab, a repository path, and optionally a tab and line number.");
    }
    return { query, path, line: number ? Number(number) : undefined };
  });
}

function Chart({ title, summary, rows, measure }: {
  title: string; summary: string; rows: Outcome[]; measure: "recall" | "mrr";
}) {
  const entries = modes.map((mode) => {
    const results = rows.filter((item) => item.mode === mode);
    if (!results.length) return { mode, value: null };
    const value = results.reduce((sum, item) => sum + (item.rank ? (measure === "mrr" ? 1 / item.rank : 1) : 0), 0)
      / results.length;
    return { mode, value };
  });
  return <Panel title={title} className="chart-card"><div className="panel-body">
    <p className="muted small">{summary}</p>
    {rows.length ? <div className="chart" aria-label={title}>
      <div className="axis" aria-hidden><span>1.0</span><span>0.75</span><span>0.50</span><span>0.25</span><span>0</span></div>
      <div className="bars">{entries.map(({ mode, value }) => <div key={mode} className="bar-group">
        <div className="bar-track"><div className={"bar " + colors[mode]} style={{ height: (value ?? 0) * 100 + "%" }}>
          <span>{value === null ? "—" : value.toFixed(2)}</span></div></div>
        <span className="bar-label">{modeLabel(mode)}</span>
      </div>)}</div>
    </div> : <Empty title="No measured results"><p>Run a benchmark with labelled queries.</p></Empty>}
  </div></Panel>;
}

export function Evaluation() {
  const { snapshot, repo, catalog } = useWorkspace();
  const [selected, setSelected] = useState<Mode[]>(["keyword", "vector", "hybrid", "graph"]);
  const [dataset, setDataset] = useState("");
  const [checkCitations, setCheckCitations] = useState(false);
  const [history, setHistory] = useState<Run[]>([]);
  const [runId, setRunId] = useState("");
  const [tab, setTab] = useState<(typeof tabs)[number]>("Retrieval comparison");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [reportId, setReportId] = useState("");
  const [expectedRule, setExpectedRule] = useState("S03");
  const [safety, setSafety] = useState<SafetyResult[]>([]);
  useEffect(() => {
    queueMicrotask(() => {
      try { setHistory(JSON.parse(localStorage.getItem(storage) ?? "[]") as Run[]); }
      catch { setHistory([]); }
    });
  }, []);
  const available = selected.filter((mode) => mode === "keyword" || snapshot?.retrieval_ready);
  const runs = history.filter((run) => run.snapshot === snapshot?.snapshot_id);
  const result = runs.find((item) => item.id === runId) ?? runs[0];
  const rows = result?.rows ?? [];
  const failures = rows.filter((item) => item.rank === 0 || (item.status && item.status !== "answered"));

  async function run(event: React.FormEvent) {
    event.preventDefault();
    if (!snapshot || !available.length) return;
    const snapshotId = snapshot.snapshot_id;
    setError("");
    try {
      const cases = parseCases(dataset);
      const data: Outcome[] = [];
      let count = 0;
      for (const mode of available) {
        for (const item of cases) {
          setBusy("Evaluating " + (++count) + " of " + (cases.length * available.length));
          const found = await post<SearchResult>("/search", {
            snapshot_id: snapshotId, mode, query: item.query, k: 5,
          });
          if (found.provenance.diagnostics?.length) {
            throw new Error(modeLabel(mode) + " retrieval is unavailable for this run.");
          }
          const sources = await evidence(snapshotId, found.chunk_ids);
          const position = sources.findIndex((entry) => entry.path === item.path &&
            (!item.line || (entry.start_line <= item.line && item.line <= entry.end_line)));
          const row: Outcome = {
            mode, query: item.query, expected: item.path + (item.line ? ":" + item.line : ""),
            rank: position + 1, top: sources[0] ? spanLabel(sources[0]) : "No evidence",
            valid: 0, citations: 0,
          };
          if (checkCitations) {
            const { result: answer } = await post<{ result: Answer }>("/ask", {
              snapshot_id: snapshotId, mode, question: item.query, allow_external: true,
            });
            const published = await evidence(snapshotId, answer.citations.map((entry) => entry.chunk_id));
            row.status = answer.status;
            row.citations = answer.citations.length;
            row.valid = answer.citations.filter((citation) => published.some((item) =>
              citation.chunk_id === item.chunk_id && spanLabel(citation) === spanLabel(item))).length;
          }
          data.push(row);
        }
      }
      const next = { id: crypto.randomUUID(), snapshot: snapshotId, at: new Date().toISOString(), rows: data };
      const updated = [next, ...history].slice(0, 20);
      localStorage.setItem(storage, JSON.stringify(updated)); setHistory(updated); setRunId(next.id);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(""); }
  }

  async function addSafety(event: React.FormEvent) {
    event.preventDefault(); setBusy("Reading report…"); setError("");
    try {
      const report = await api<ChangeReport>("/reports/" + reportId);
      const found = report.findings.filter((finding) => finding.classification === "confirmed").map((finding) => finding.rule_id);
      setSafety([{ report: reportId, expected: expectedRule, found,
        pass: expectedRule === "none" ? found.length === 0 : found.includes(expectedRule) },
        ...safety.filter((item) => item.report !== reportId)]);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(""); }
  }

  return <>
    <PageHeading title="Evaluation" description="Measure retrieval on labelled queries and check change reports against expected findings."
      action={<button className="button primary" disabled={!result && !safety.length}
        onClick={() => downloadJson("whisperer-evaluation", { retrieval: result, safety })}><Download size={17} />Export results</button>} />
    <div className="toolbar panel evaluation-toolbar"><div className="inline-fields"><WorkspacePicker />
      <Select label="Evaluation run" value={result?.id ?? ""} onChange={(e) => setRunId(e.target.value)}>
        {!runs.length && <option value="">No runs yet</option>}
        {runs.map((run) => <option key={run.id} value={run.id}>{new Date(run.at).toLocaleString()}</option>)}
      </Select></div></div>
    <div className="tabs evaluation-tabs" role="group" aria-label="Evaluation view">{tabs.map((item) =>
      <button type="button" key={item} aria-pressed={item === tab} className={tab === item ? "active" : ""}
        onClick={() => setTab(item)}>{item}</button>)}</div>
    {error && <Message>{error}</Message>}
    {busy && <div className="loading" role="status">{busy}</div>}
    <div className="evaluation-content">
    {tab === "Retrieval comparison" && <div className="evaluation-grid">
      <div className="split">
        <Chart title="Recall@5" summary="Share of queries with the expected evidence among the top five." rows={rows} measure="recall" />
        <Chart title="Mean reciprocal rank" summary="Average reciprocal rank of the first relevant result in the top five." rows={rows} measure="mrr" />
      </div>
      <Panel title="Retrieval configuration" icon={<BarChart3 size={17} />}>
        <form className="panel-body stack" onSubmit={run}>
          <p className="muted small">One case per line. Use tab-separated query, path, and optional line number.</p>
          <label className="field"><span>Labelled queries</span><textarea rows={5}
            placeholder={"Where is compute defined?\tmath_ops.py\t3"} value={dataset}
            onChange={(e) => setDataset(e.target.value)} /></label>
          <div className="check-grid">{modes.map((mode) => <label className="check" key={mode}>
            <input type="checkbox" checked={available.includes(mode)} disabled={mode !== "keyword" && !snapshot?.retrieval_ready}
              onChange={(e) => setSelected(e.target.checked ? [...selected, mode] : selected.filter((item) => item !== mode))} />
            {modeLabel(mode)}</label>)}</div>
          {snapshot && !snapshot.retrieval_ready && <p className="muted small">This snapshot only supports keyword retrieval.</p>}
          <label className="check"><input type="checkbox" checked={checkCitations} onChange={(e) => setCheckCitations(e.target.checked)} />
            Also check citations using the external model</label>
          {checkCitations && <Message tone="note">Selected source excerpts will be sent to the configured model provider.</Message>}
          <button className="button primary" disabled={!snapshot || !available.length || !dataset.trim() || !!busy}>
            <Play size={15} />Run evaluation</button>
        </form>
      </Panel>
    </div>}
    {tab === "Citation validity" && <Panel title="Citation validity" icon={<CheckCircle2 size={18} />}>
      {rows.some((row) => row.status) ? <div className="table-wrap"><table><thead><tr><th>Mode</th><th>Valid citations</th>
        <th>Total citations</th><th>Answers unavailable or abstained</th><th>Validity</th></tr></thead>
        <tbody>{modes.map((mode) => {
          const items = rows.filter((row) => row.mode === mode && row.status);
          if (!items.length) return null;
          const valid = items.reduce((sum, row) => sum + row.valid, 0);
          const count = items.reduce((sum, row) => sum + row.citations, 0);
          return <tr key={mode}><td>{modeLabel(mode)}</td><td>{valid}</td><td>{count}</td>
            <td>{items.filter((row) => row.status !== "answered").length}</td><td>{count ? (100 * valid / count).toFixed(1) + "%" : "—"}</td></tr>;
        })}</tbody></table></div> : <Empty title="No citation checks"><p>Enable citation checks in retrieval configuration before running an evaluation.</p></Empty>}
      <div className="panel-body muted small">Validity checks that a citation identifies the captured chunk and line range. It does not grade the answer’s meaning.</div>
    </Panel>}
    {tab === "Safety benchmark" && <Panel title="Safety benchmark" icon={<ShieldCheck size={18} />}>
      <form className="panel-body analysis-form" onSubmit={addSafety}>
        <Select label="Saved change report" value={reportId} onChange={(e) => setReportId(e.target.value)}>
          <option value="">Choose a report</option>
          {catalog?.reports.filter((report) => report.repo_id === repo?.repo_id).map((report) =>
            <option key={report.report_id} value={report.report_id}>{reportLabel(report)}</option>)}</Select>
        <Select label="Expected finding" value={expectedRule} onChange={(e) => setExpectedRule(e.target.value)}>
          <option value="S01">S01 · removed symbol</option><option value="S02">S02 · broken import</option>
          <option value="S03">S03 · incompatible arguments</option><option value="none">No confirmed findings</option></Select>
        <button className="button primary" disabled={!reportId || !!busy}>Check report</button>
      </form>
      {safety.length ? <div className="table-wrap"><table><thead><tr><th>Report</th><th>Expected</th><th>Detected</th><th>Outcome</th></tr></thead>
        <tbody>{safety.map((item) => <tr key={item.report}><td><code>{item.report}</code></td><td>{item.expected}</td>
          <td>{item.found.join(", ") || "None"}</td><td><Badge tone={item.pass ? "success" : "danger"}>{item.pass ? "Pass" : "Miss"}</Badge></td></tr>)}</tbody></table></div>
        : <Empty title="No safety checks"><p>Specify the expected outcome of a saved report to measure detection.</p></Empty>}
    </Panel>}
    {tab === "Failed cases" && <Panel title="Failed cases" icon={<TriangleAlert size={18} />}>
      {failures.length ? <div className="table-wrap"><table><thead><tr><th>Mode</th><th>Query</th><th>Expected evidence</th><th>Top result</th><th>Status</th></tr></thead>
        <tbody>{failures.map((item, i) => <tr key={i}><td>{modeLabel(item.mode)}</td><td>{item.query}</td><td><code>{item.expected}</code></td>
          <td><code>{item.top}</code></td><td><Badge tone="danger">{item.rank ? item.status?.replaceAll("_", " ") : "Miss"}</Badge></td></tr>)}</tbody></table></div>
        : <Empty title={rows.length ? "No failures in this run" : "No evaluation results"}><p>Missed evidence and unavailable or abstained answers appear here.</p></Empty>}
    </Panel>}
    </div>
  </>;
}
