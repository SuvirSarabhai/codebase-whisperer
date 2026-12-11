"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Activity, ArrowUpRight, Database, Folder, GitBranch, Github, Layers3, Play, Plus, Search, Trash2, X } from "lucide-react";
import { api, dateLabel, post, recordDate, repoName, snapshotLabel, type Repository } from "@/lib/api";
import { Badge, CopyButton, Empty, LabelEditor, Message, PageHeading, Panel, Select } from "./ui";
import { IndexStatus, SnapshotStatus, useWorkspace } from "./workspace";

export function Repositories() {
  const state = useWorkspace();
  const guest = !!state.catalog?.public;
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [dateBy, setDateBy] = useState("indexed");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [page, setPage] = useState(0);
  const [adding, setAdding] = useState(false);
  const addDialog = useRef<HTMLDialogElement>(null);
  const [kind, setKind] = useState<"local" | "github">("local");
  const [source, setSource] = useState("");
  const [ref, setRef] = useState("");
  const [vectors, setVectors] = useState(true);
  const [alsoIndex, setAlsoIndex] = useState(false);
  const [registration, setRegistration] = useState(false);
  const [addError, setAddError] = useState("");
  const [message, setMessage] = useState("");
  const [notice, setNotice] = useState("");
  const [removal, setRemoval] = useState<Repository>();
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState("");
  const removeDialog = useRef<HTMLDialogElement>(null);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const building = !!state.indexingMessage;
  const selectedIndex = state.repo && state.indexes[state.repo.repo_id];
  const snapshots = state.catalog?.snapshots ?? [];
  const latest = (id: string) => snapshots.find((snapshot) => snapshot.repo_id === id);
  const recent = (repo: Repository) => recordDate(latest(repo.repo_id)?.created_at ?? repo.created_at).getTime();
  const sorted = [...(state.catalog?.repositories ?? [])].sort((a, b) => recent(b) - recent(a));
  const earliest = fromDate ? new Date(fromDate).getTime() : -Infinity;
  const latestAllowed = toDate ? new Date(toDate).getTime() + 59_999 : Infinity;
  const filtered = sorted.filter((repo) => {
    const snapshot = latest(repo.repo_id);
    const attempt = state.indexes[repo.repo_id]?.status;
    const status = attempt === "building" ? "building" : snapshot
      ? (snapshot.diagnostics.length || snapshot.retrieval_diagnostic ? "partial" : "indexed")
      : attempt ?? "unindexed";
    const timestamp = dateBy === "added" ? repo.created_at : snapshot?.created_at;
    const inRange = !fromDate && !toDate || !!timestamp &&
      recordDate(timestamp).getTime() >= earliest && recordDate(timestamp).getTime() <= latestAllowed;
    return inRange && (filter === "all" || filter === status) &&
      repo.canonical_path_or_url.toLowerCase().includes(query.toLowerCase().trim());
  });

  function showAdd() {
    if (guest) { setKind("github"); setAlsoIndex(true); }
    setAddError(""); setAdding(true); addDialog.current?.showModal();
  }
  function revealNewest() {
    setPage(0); setQuery(""); setFilter("all"); setFromDate(""); setToDate("");
  }
  async function index(repo: Pick<Repository, "repo_id" | "source_kind" | "default_ref" | "canonical_path_or_url">, justRegistered = false) {
    const id = repo.repo_id;
    setMessage(""); setNotice("");
    try {
      const snapshot = await state.runIndexing(id, () => post<{ snapshot_id: string }>("/repos/" + id + "/snapshots", {
        repo_id: id, mode: repo.source_kind === "local" && repo.default_ref === "HEAD" ? "worktree" : "base",
        build_vectors: !guest && vectors,
      }));
      if (mounted.current) {
        state.chooseRepo(id); state.chooseSnapshot(snapshot.snapshot_id);
        revealNewest(); setNotice("Index ready for " + repoName(repo) + ".");
      }
    } catch (error) { setMessage((justRegistered ? "Repository registered. Indexing did not complete. " : "") + (error as Error).message); }
  }

  async function register(event: React.FormEvent) {
    event.preventDefault();
    if (registration || state.error || (alsoIndex && building)) return;
    setRegistration(true); setAddError(""); setMessage(""); setNotice("");
    const path = source.trim();
    const branch = ref.trim();
    let id: string;
    try {
      const remote = /^https:\/\/github\.com\//i.test(path);
      if (kind === "github" && !remote) throw new Error("Enter a public HTTPS GitHub repository URL.");
      if (kind === "local" && /^[a-z][a-z0-9+.-]*:\/\//i.test(path)) throw new Error("Enter a local folder path.");
      id = (await post<{ repo_id: string }>("/repos", { source: path, default_ref: branch || null })).repo_id;
      await state.reload(); state.chooseRepo(id);
      setSource(""); setRef(""); addDialog.current?.close(); revealNewest();
      setNotice("Repository registered.");
    } catch (error) { setAddError((error as Error).message); return; }
    finally { setRegistration(false); }
    if (alsoIndex) await index({ repo_id: id, source_kind: kind, default_ref: branch || "HEAD",
      canonical_path_or_url: path }, true);
  }

  async function remove(event: React.FormEvent) {
    event.preventDefault();
    if (!removal || removing || building || state.error) return;
    setRemoving(true); setRemoveError(""); setNotice(""); setMessage("");
    try {
      await api("/repos/" + removal.repo_id, { method: "DELETE" });
      if (state.repo?.repo_id === removal.repo_id) state.chooseRepo("");
      await state.reload();
      removeDialog.current?.close();
      setNotice(repoName(removal) + " was removed from the workspace.");
    } catch (error) { setRemoveError((error as Error).message); }
    finally { setRemoving(false); }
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
      action={<button className="button primary" onClick={showAdd} disabled={!state.catalog || !!state.error || registration}><Plus size={18} />Add repository</button>} />
    {guest && <Message tone="note">Add a public GitHub repository to create a baseline. A guest workspace allows two repositories and expires after six hours.</Message>}
    {building && <Message tone="note">{state.indexingMessage}</Message>}
    {message && !adding && <Message>{message}</Message>}
    {notice && !adding && <Message tone="note">{notice}</Message>}
    <div className="list-controls">
      <label className="search-input"><Search size={17} /><input placeholder="Search repositories…" aria-label="Search repositories"
        value={query} onChange={(e) => { setQuery(e.target.value); setPage(0); }} /></label>
      <Select label="Index status" value={filter} onChange={(e) => { setFilter(e.target.value); setPage(0); }}>
        <option value="all">All statuses</option><option value="indexed">Indexed</option>
        <option value="unindexed">Unindexed</option><option value="partial">Partial</option>
        <option value="building">Building</option><option value="failed">Failed</option>
      </Select>
      <Select label="Date field" value={dateBy} onChange={(e) => { setDateBy(e.target.value); setPage(0); }}>
        <option value="indexed">Last indexed</option><option value="added">Date added</option>
      </Select>
      <label className="field">From<input type="datetime-local" value={fromDate} max={toDate || undefined}
        onInput={(e) => { setFromDate(e.currentTarget.value); setPage(0); }} /></label>
      <label className="field">Through<input type="datetime-local" value={toDate} min={fromDate || undefined}
        onInput={(e) => { setToDate(e.currentTarget.value); setPage(0); }} /></label>
      {(fromDate || toDate) && <button className="button secondary" type="button"
        onClick={() => { setFromDate(""); setToDate(""); setPage(0); }}>Clear dates</button>}
      <button className="button secondary" type="button" onClick={() => void state.reload()}>Reload</button>
    </div>
    <Panel className="repository-table">
      {shown.length ? <>
        <div className="table-wrap"><table><thead><tr><th>Repository</th><th>Actions</th><th>Index status</th>
          <th>Latest snapshot</th><th>Added / Last indexed</th></tr></thead>
          <tbody>{shown.map((repo) => {
            const snapshot = latest(repo.repo_id);
            return <tr key={repo.repo_id}>
              <td><button className="text-button row-name" onClick={() => open(repo)}>
                <Database size={17} />{repoName(repo)}</button>
                <small className="truncate repository-path" title={repo.canonical_path_or_url}>{repo.canonical_path_or_url}</small>
                {!repo.available && <small>Checkout unavailable</small>}</td>
              <td><span className="actions"><Link className="button secondary small-button" href="/understand" onClick={() => open(repo)}>
                Open <ArrowUpRight size={14} /></Link><button className="button secondary small-button"
                  disabled={building || !repo.available || !!state.error || removing}
                  title={state.indexingMessage || (!repo.available ? "The repository checkout is unavailable." : undefined)}
                  onClick={() => void index(repo)}><Play size={13} />{state.indexes[repo.repo_id]?.status === "building" ? "Indexing…" : "Index"}</button>
                {!guest && <button className="button secondary small-button remove-repo" type="button" aria-label={"Remove " + repoName(repo)}
                  title={state.indexingMessage || "Remove repository"} disabled={building || !!state.error || removing}
                  onClick={() => { setRemoval(repo); setRemoveError(""); removeDialog.current?.showModal(); }}>
                  <Trash2 size={14} /></button>}</span></td>
              <td><IndexStatus index={state.indexes[repo.repo_id]} snapshot={snapshot} /></td>
              <td>{snapshot ? <span className="inline-nowrap"><span title={snapshot.snapshot_id}>{snapshotLabel(snapshot)}</span>
                <CopyButton value={snapshot.snapshot_id} label="Copy snapshot ID" compact /></span> : "—"}
                <small className="inline-nowrap"><GitBranch size={13} />{snapshot?.ref || repo.default_ref}</small></td>
              <td className="small"><div>{dateLabel(repo.created_at)}</div>
                <small>{snapshot ? dateLabel(snapshot.created_at) : "Not indexed yet"}</small></td>
            </tr>;
          })}</tbody></table></div>
        <div className="table-footer"><span>{active * 6 + 1}–{active * 6 + shown.length} of {filtered.length} repositories</span>
          <div className="actions"><button className="button secondary small-button" disabled={!active} onClick={() => setPage(active - 1)}>Previous</button>
            <button className="button secondary small-button" disabled={(active + 1) * 6 >= filtered.length} onClick={() => setPage(active + 1)}>Next</button></div></div>
      </> : <Empty title={state.catalog ? "No repositories in this view" : "Loading repositories…"}>
        {state.catalog && <button className="button secondary" onClick={showAdd}>Add a repository</button>}
      </Empty>}
    </Panel>
    <dialog className="form-dialog" aria-label="Add repository" ref={addDialog} onClose={() => setAdding(false)}
      onCancel={(event) => { if (registration) event.preventDefault(); }}>
      <Panel title="Add repository" icon={<Plus size={17} />} action={<button className="button quiet icon-button" aria-label="Close form"
        disabled={registration} onClick={() => addDialog.current?.close()}><X size={18} /></button>}>
        <form className="panel-body stack" onSubmit={register}>
          {!guest && <div className="segmented" role="group" aria-label="Repository source type">
            <button type="button" className={"button " + (kind === "local" ? "selected" : "secondary")}
              aria-pressed={kind === "local"} onClick={() => setKind("local")}><Folder size={17} />Local path</button>
            <button type="button" className={"button " + (kind === "github" ? "selected" : "secondary")}
              aria-pressed={kind === "github"} onClick={() => setKind("github")}><Github size={17} />GitHub URL</button>
          </div>}
          <div className="form-split"><label className="field"><span>{kind === "github" ? "Public GitHub URL" : "Repository path"}</span>
            <input required value={source} placeholder={kind === "github" ? "https://github.com/owner/repository" : "D:\\Projects\\repository"}
              onChange={(e) => setSource(e.target.value)} autoFocus /></label>
            <label className="field"><span>Branch or ref <small>optional</small></span>
              <input value={ref} placeholder={kind === "github" ? "Default branch" : "Current checkout"}
              onChange={(e) => setRef(e.target.value)} /></label></div>
          <label className="check"><input type="checkbox" checked={alsoIndex} disabled={registration || (building && !alsoIndex)}
            onChange={(e) => setAlsoIndex(e.target.checked)} />Index after registration</label>
          {building && <Message tone="note">{state.indexingMessage} You can still register without indexing.</Message>}
          <p className="muted small">{kind === "github" ? "Capture one branch or tag from GitHub." : "Leave blank for working files, or specify a ref to capture its committed files."}</p>
          {addError && <Message>{addError}</Message>}
          <div className="actions right"><button type="button" className="button secondary" disabled={registration} onClick={() => addDialog.current?.close()}>Cancel</button>
            <button className="button primary" disabled={registration || (alsoIndex && building) || !!state.error}>{registration ? "Registering…" : "Register repository"}</button></div>
        </form>
      </Panel>
    </dialog>
    <dialog className="form-dialog" aria-label="Remove repository" ref={removeDialog}
      onCancel={(event) => { if (removing) event.preventDefault(); }}>
      <Panel title="Remove repository" icon={<Trash2 size={17} />}>
        <form className="panel-body stack" onSubmit={remove}>
          <p>Remove <strong>{removal && repoName(removal)}</strong> from the workspace? Its checkout, snapshots, and reports will be kept.</p>
          {building && <Message tone="note">{state.indexingMessage}</Message>}
          {removeError && <Message>{removeError}</Message>}
          <div className="actions right">
            <button type="button" className="button secondary" disabled={removing} autoFocus onClick={() => removeDialog.current?.close()}>Cancel</button>
            <button className="button secondary remove-repo" disabled={removing || building || !!state.error}>{removing ? "Removing…" : "Remove repository"}</button>
          </div>
        </form>
      </Panel>
    </dialog>
    <div className="repo-lower">
      <Panel title="Snapshots" icon={<Layers3 size={18} />} action={state.snapshot && <div className="actions">
        <LabelEditor key={state.snapshot.snapshot_id} id={state.snapshot.snapshot_id} kind="snapshot"
          label={state.snapshot.label} onSave={state.reload} />
        <CopyButton value={state.snapshot.snapshot_id} label="Copy active snapshot ID" compact />
      </div>}><div className="panel-body stack">
        {state.repo && state.snapshots.length ? state.snapshots.map((snapshot) =>
          <button type="button" className="snapshot-row" key={snapshot.snapshot_id}
            aria-pressed={state.snapshot?.snapshot_id === snapshot.snapshot_id}
            onClick={() => state.chooseSnapshot(snapshot.snapshot_id)}>
            <span><strong>{snapshotLabel(snapshot)}</strong><small>{dateLabel(snapshot.created_at)} · {snapshot.snapshot_id.slice(-6)}</small></span><SnapshotStatus snapshot={snapshot} /></button>)
          : selectedIndex?.status === "building" ? <Empty title="Indexing repository…" />
            : <Empty title="No snapshots yet"><p>Index a repository to start exploring its code.</p></Empty>}
      </div></Panel>
      <Panel title="Diagnostics & readiness" icon={<Activity size={18} />}>
        <div className="panel-body stack">
          <div className="key-value"><span>Active repository</span><strong>{state.repo ? repoName(state.repo) : "None"}</strong></div>
          <div className="key-value"><span>Checkout accessible</span><Badge tone={state.repo?.available ? "success" : "neutral"}>
            {state.repo?.available ? "Available" : "Unavailable"}</Badge></div>
          <div className="key-value"><span>Index status</span><IndexStatus index={selectedIndex} snapshot={state.snapshot} /></div>
          {selectedIndex?.status === "failed" && selectedIndex.message !== message && <Message>{selectedIndex.message}</Message>}
          {state.snapshot?.retrieval_diagnostic && <Message tone="note">{state.snapshot.retrieval_diagnostic}</Message>}
          {state.snapshot?.diagnostics.length ? <details><summary>{state.snapshot.diagnostics.length} capture diagnostics</summary>
            <ul className="diagnostics">{state.snapshot.diagnostics.slice(0, 30).map((entry, i) => <li key={i}>{entry}</li>)}</ul></details> : null}
          {!guest && <label className="check"><input type="checkbox" checked={vectors} onChange={(e) => setVectors(e.target.checked)} />
            Build vector index when indexing</label>}
          {(guest || !vectors) && <p className="muted small">Use keyword search with this index. Safety analysis is available without vectors.</p>}
        </div>
      </Panel>
    </div>
  </>;
}
