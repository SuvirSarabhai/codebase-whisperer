"use client";
import Link from "next/link";
import { useState } from "react";
import { Activity, ArrowUpRight, Database, Folder, GitBranch, Github, Layers3, Play, Plus, Search, X } from "lucide-react";
import { dateLabel, post, repoName, type Repository } from "@/lib/api";
import { Badge, CopyButton, Empty, Message, PageHeading, Panel, Select } from "./ui";
import { SnapshotStatus, useWorkspace } from "./workspace";

export function Repositories() {
  const state = useWorkspace();
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState<"local" | "github">("local");
  const [source, setSource] = useState("");
  const [ref, setRef] = useState("");
  const [vectors, setVectors] = useState(true);
  const [alsoIndex, setAlsoIndex] = useState(false);
  const [building, setBuilding] = useState("");
  const [registration, setRegistration] = useState(false);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState("");
  const snapshots = state.catalog?.snapshots ?? [];
  const latest = (id: string) => snapshots.find((snapshot) => snapshot.repo_id === id);
  const sorted = [...(state.catalog?.repositories ?? [])].sort((a, b) =>
    Number(b.available) - Number(a.available) || (latest(b.repo_id)?.created_at ?? "").localeCompare(latest(a.repo_id)?.created_at ?? ""));
  const filtered = sorted.filter((repo) => {
    const snapshot = latest(repo.repo_id);
    const status = building === repo.repo_id ? "building" : failed === repo.repo_id ? "failed" :
      snapshot?.diagnostics.length || snapshot?.retrieval_diagnostic ? "partial" : snapshot ? "indexed" : "unindexed";
    return (filter === "all" || filter === status) &&
      repo.canonical_path_or_url.toLowerCase().includes(query.toLowerCase().trim());
  });

  async function index(id: string) {
    setBuilding(id); setFailed(""); setMessage("");
    try {
      const snapshot = await post<{ snapshot_id: string }>("/repos/" + id + "/snapshots", {
        repo_id: id, mode: "worktree", build_vectors: vectors,
      });
      await state.reload();
      state.chooseRepo(id); state.chooseSnapshot(snapshot.snapshot_id);
    } catch (error) { setFailed(id); setMessage((error as Error).message); }
    finally { setBuilding(""); }
  }

  async function register(event: React.FormEvent) {
    event.preventDefault(); setRegistration(true); setMessage("");
    try {
      const path = source.trim();
      const remote = /^https:\/\/github\.com\//i.test(path);
      if (kind === "github" && !remote) throw new Error("Enter a public HTTPS GitHub repository URL.");
      if (kind === "local" && /^[a-z][a-z0-9+.-]*:\/\//i.test(path)) throw new Error("Enter a local folder path.");
      const saved = await post<{ repo_id: string }>("/repos", { source: path, default_ref: ref.trim() || null });
      await state.reload(); state.chooseRepo(saved.repo_id);
      setSource(""); setRef(""); setAdding(false); setPage(0);
      if (alsoIndex) await index(saved.repo_id);
    } catch (error) { setMessage((error as Error).message); }
    finally { setRegistration(false); }
  }

  const active = Math.min(page, Math.max(0, Math.ceil(filtered.length / 6) - 1));
  const shown = filtered.slice(active * 6, active * 6 + 6);
  function open(repo: Repository) {
    state.chooseRepo(repo.repo_id);
    const snapshot = latest(repo.repo_id);
    if (snapshot) state.chooseSnapshot(snapshot.snapshot_id);
  }

  return <>
    <PageHeading title="Repositories" description="Register a repository, build snapshots, and check indexing readiness."
      action={<button className="button primary" onClick={() => setAdding(true)}><Plus size={18} />Add repository</button>} />
    {message && <Message>{message}</Message>}
    <div className="list-controls">
      <label className="search-input"><Search size={17} /><input placeholder="Search repositories…" aria-label="Search repositories"
        value={query} onChange={(e) => { setQuery(e.target.value); setPage(0); }} /></label>
      <Select label="Index status" value={filter} onChange={(e) => { setFilter(e.target.value); setPage(0); }}>
        <option value="all">All statuses</option><option value="indexed">Indexed</option>
        <option value="unindexed">Unindexed</option><option value="partial">Partial</option>
        <option value="building">Building</option><option value="failed">Failed</option>
      </Select>
      <button className="button secondary" type="button" onClick={() => void state.reload()}>Reload</button>
    </div>
    <Panel>
      {shown.length ? <>
        <div className="table-wrap"><table><thead><tr><th>Repository</th><th>Path / URL</th><th>Ref</th><th>Index status</th>
          <th>Latest snapshot</th><th>Last indexed</th><th>Actions</th></tr></thead>
          <tbody>{shown.map((repo) => {
            const snapshot = latest(repo.repo_id);
            return <tr key={repo.repo_id}>
              <td><button className="text-button row-name" onClick={() => open(repo)}>
                <Database size={17} />{repoName(repo)}</button>
                <small>{repo.source_kind === "github" ? "GitHub" : "Local path"}{!repo.available ? " · Unavailable" : ""}</small></td>
              <td><span className="truncate repository-path" title={repo.canonical_path_or_url}>{repo.canonical_path_or_url}</span></td>
              <td><span className="inline-nowrap"><GitBranch size={15} />{repo.default_ref}</span></td>
              <td>{building === repo.repo_id ? <Badge tone="info">Building…</Badge> : failed === repo.repo_id ? <Badge tone="danger">Failed</Badge>
                : snapshot ? <SnapshotStatus snapshot={snapshot} /> : <Badge>Unindexed</Badge>}</td>
              <td>{snapshot ? <span className="inline-nowrap"><code>{snapshot.snapshot_id.slice(0, 12)}…</code>
                <CopyButton value={snapshot.snapshot_id} label="Copy snapshot ID" compact /></span> : "—"}</td>
              <td className="small">{snapshot ? dateLabel(snapshot.created_at) : "—"}</td>
              <td><span className="actions"><Link className="button secondary small-button" href="/understand" onClick={() => open(repo)}>
                Open <ArrowUpRight size={14} /></Link><button className="button secondary small-button"
                  disabled={!!building || !repo.available} onClick={() => void index(repo.repo_id)}><Play size={13} />Index</button></span></td>
            </tr>;
          })}</tbody></table></div>
        <div className="table-footer"><span>{active * 6 + 1}–{active * 6 + shown.length} of {filtered.length} repositories</span>
          <div className="actions"><button className="button secondary small-button" disabled={!active} onClick={() => setPage(active - 1)}>Previous</button>
            <button className="button secondary small-button" disabled={(active + 1) * 6 >= filtered.length} onClick={() => setPage(active + 1)}>Next</button></div></div>
      </> : <Empty title={state.catalog ? "No repositories in this view" : "Loading repositories…"}>
        {state.catalog && <button className="button secondary" onClick={() => { setFilter("all"); setQuery(""); setAdding(true); }}>Add a repository</button>}
      </Empty>}
    </Panel>
    <div className="repo-lower">
      {adding ? <Panel title="Add repository" icon={<Plus size={17} />} action={<button className="button quiet icon-button" aria-label="Close form"
        onClick={() => setAdding(false)}><X size={18} /></button>}>
        <form className="panel-body stack" onSubmit={register}>
          <div className="segmented" role="group" aria-label="Repository source type">
            <button type="button" className={"button " + (kind === "local" ? "selected" : "secondary")}
              aria-pressed={kind === "local"} onClick={() => setKind("local")}><Folder size={17} />Local path</button>
            <button type="button" className={"button " + (kind === "github" ? "selected" : "secondary")}
              aria-pressed={kind === "github"} onClick={() => setKind("github")}><Github size={17} />GitHub URL</button>
          </div>
          <div className="form-split"><label className="field"><span>{kind === "github" ? "Public GitHub URL" : "Repository path"}</span>
            <input required value={source} placeholder={kind === "github" ? "https://github.com/owner/repository" : "D:\\Projects\\repository"}
              onChange={(e) => setSource(e.target.value)} /></label>
            <label className="field"><span>Ref <small>optional</small></span><input value={ref} placeholder="HEAD"
              onChange={(e) => setRef(e.target.value)} /></label></div>
          <label className="check"><input type="checkbox" checked={alsoIndex} onChange={(e) => setAlsoIndex(e.target.checked)} />Index after registration</label>
          <div className="actions right"><button type="button" className="button secondary" onClick={() => setAdding(false)}>Cancel</button>
            <button className="button primary" disabled={registration || !!building || !!state.error}>{registration ? "Registering…" : "Register repository"}</button></div>
        </form>
      </Panel> : <Panel title="Snapshots" icon={<Layers3 size={18} />}><div className="panel-body stack">
        {state.repo && state.snapshots.length ? state.snapshots.slice(0, 5).map((snapshot) =>
          <button type="button" className="snapshot-row" key={snapshot.snapshot_id} onClick={() => state.chooseSnapshot(snapshot.snapshot_id)}>
            <span><code>{snapshot.snapshot_id}</code><small>{snapshot.mode} · {dateLabel(snapshot.created_at)}</small></span><SnapshotStatus snapshot={snapshot} /></button>)
          : <Empty title="No snapshots yet"><p>Index a repository to start exploring its code.</p></Empty>}
      </div></Panel>}
      <Panel title="Diagnostics & readiness" icon={<Activity size={18} />}>
        <div className="panel-body stack">
          <div className="key-value"><span>Active repository</span><strong>{state.repo ? repoName(state.repo) : "None"}</strong></div>
          <div className="key-value"><span>Checkout accessible</span><Badge tone={state.repo?.available ? "success" : "neutral"}>
            {state.repo?.available ? "Available" : "Unavailable"}</Badge></div>
          <div className="key-value"><span>Snapshot</span>{state.snapshot ? <SnapshotStatus snapshot={state.snapshot} /> : <Badge>Unindexed</Badge>}</div>
          {state.snapshot?.retrieval_diagnostic && <Message tone="note">{state.snapshot.retrieval_diagnostic}</Message>}
          {state.snapshot?.diagnostics.length ? <details><summary>{state.snapshot.diagnostics.length} capture diagnostics</summary>
            <ul className="diagnostics">{state.snapshot.diagnostics.slice(0, 30).map((entry, i) => <li key={i}>{entry}</li>)}</ul></details> : null}
          <label className="check"><input type="checkbox" checked={vectors} onChange={(e) => setVectors(e.target.checked)} />
            Build vector index when indexing</label>
          {!vectors && <p className="muted small">Use keyword search with this index. Safety analysis is available without vectors.</p>}
        </div>
      </Panel>
    </div>
  </>;
}
