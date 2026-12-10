"use client";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { Activity, BarChart3, Database, GitFork, Github, House, Menu, MessageSquare, Plug, X } from "lucide-react";
import { api, repoName, snapshotLabel, type Catalog, type Repository, type Snapshot } from "@/lib/api";
import { Badge, CopyButton, Message, Select } from "./ui";

const links = [
  ["/", "Home", House], ["/understand", "Understand", MessageSquare],
  ["/repositories", "Repositories", Database], ["/analyse", "Analyse Changes", GitFork],
  ["/mcp", "MCP Integration", Plug], ["/evaluation", "Evaluation", BarChart3],
] as const;

interface Workspace {
  catalog: Catalog | null; error: string; reload: () => Promise<void>;
  repo: Repository | undefined; snapshot: Snapshot | undefined; snapshots: Snapshot[];
  chooseRepo: (id: string) => void; chooseSnapshot: (id: string) => void;
}

const WorkspaceContext = createContext<Workspace | null>(null);
export function useWorkspace() { return useContext(WorkspaceContext)!; }

export function WorkspaceShell({ children }: { children: React.ReactNode }) {
  const route = usePathname();
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [repoId, setRepoId] = useState("");
  const [snapshotId, setSnapshotId] = useState("");
  const [error, setError] = useState("");
  const [mobile, setMobile] = useState(false);

  const reload = useCallback(async () => {
    try {
      const state = await api<Catalog>("/workspace");
      setCatalog(state);
      setRepoId((current) => current || localStorage.getItem("whisperer.repository") || "");
      setSnapshotId((current) => current || localStorage.getItem("whisperer.snapshot") || "");
      setError("");
    } catch (error) { setError((error as Error).message); }
  }, []);
  useEffect(() => { queueMicrotask(() => { void reload(); }); }, [reload]);

  const repo = catalog?.repositories.find((item) => item.repo_id === repoId)
    ?? catalog?.repositories.find((item) => item.available && catalog.snapshots.some((s) => s.repo_id === item.repo_id))
    ?? catalog?.repositories.find((item) => item.available) ?? catalog?.repositories[0];
  const snapshots = catalog?.snapshots.filter((s) => s.repo_id === repo?.repo_id) ?? [];
  const snapshot = snapshots.find((s) => s.snapshot_id === snapshotId) ?? snapshots[0];
  function chooseRepo(id: string) {
    setRepoId(id); setSnapshotId("");
    localStorage.setItem("whisperer.repository", id);
    localStorage.removeItem("whisperer.snapshot");
  }
  function chooseSnapshot(id: string) {
    setSnapshotId(id); localStorage.setItem("whisperer.snapshot", id);
  }

  return <WorkspaceContext.Provider value={{ catalog, error, reload, repo, snapshot, snapshots, chooseRepo, chooseSnapshot }}>
    <a className="skip-link" href="#content">Skip to content</a>
    <header className="topbar">
      <button className="button quiet icon-button menu-toggle" aria-label={mobile ? "Close navigation" : "Open navigation"}
        aria-expanded={mobile} onClick={() => setMobile(!mobile)}>{mobile ? <X size={21} /> : <Menu size={21} />}</button>
      <Link href="/" className="brand" onClick={() => setMobile(false)}><Image src="/mark.svg" width={35} height={35} alt="" priority />
        <span>Codebase <b>Whisperer</b></span></Link>
      <span className="breadcrumb">{links.find(([href]) => href === route)?.[1] ?? "Workspace"}</span>
      <div className="top-actions"><span className="local-label"><span />Local workspace</span>
        <a className="button quiet icon-button" href="https://github.com/SuvirSarabhai/codebase-whisperer"
          target="_blank" rel="noreferrer" title="Project on GitHub" aria-label="Project on GitHub"><Github size={21} /></a></div>
    </header>
    <div className={route === "/understand" ? "workspace workspace-understand" : "workspace"}>
      <aside className={"sidebar " + (mobile ? "mobile-open" : "")}>
        <p className="eyebrow nav-caption">Workspace</p>
        <nav aria-label="Workspace">{links.map(([href, label, Icon]) =>
          <Link key={href} href={href} onClick={() => setMobile(false)} aria-current={route === href ? "page" : undefined}
            className={route === href ? "active" : ""}><Icon size={19} /><span>{label}</span></Link>)}</nav>
        <div className="sidebar-context">
          <p className="eyebrow">Active context</p>
          {repo ? <><strong className="context-name"><Database size={16} />{repoName(repo)}</strong>
            {snapshot ? <><div className="context-snapshot"><code title={snapshot.snapshot_id}>{snapshot.snapshot_id}</code>
              <CopyButton value={snapshot.snapshot_id} label="Copy snapshot ID" compact /></div>
              <SnapshotStatus snapshot={snapshot} /></> : <p className="muted small">No snapshots yet</p>}</>
            : <p className="muted small">{catalog ? "No repository selected" : "Waiting for backend"}</p>}
        </div>
        <div className="backend-state"><Activity size={18} /><div>
          <strong>{error ? "Backend unavailable" : catalog ? "Backend ready" : "Connecting…"}</strong>
          <span>{error ? "Check your local API" : "Local SQLite storage"}</span></div>
          {error && <button className="button quiet" onClick={() => void reload()}>Retry</button>}</div>
      </aside>
      <main id="content" className="main"><div className="page-body">
        {error && <Message>{error} <button className="text-button" onClick={() => void reload()}>Retry</button></Message>}
        {children}
      </div></main>
    </div>
  </WorkspaceContext.Provider>;
}

export function SnapshotStatus({ snapshot }: { snapshot: Snapshot }) {
  if (snapshot.status !== "ready") return <Badge tone={snapshot.status === "failed" ? "danger" : "info"}>{snapshot.status}</Badge>;
  if (snapshot.diagnostics.length || snapshot.retrieval_diagnostic) return <Badge tone="warning">Partial index</Badge>;
  return <Badge tone="success">{snapshot.retrieval_ready ? "Indexed" : "Keyword ready"}</Badge>;
}

export function WorkspacePicker({ snapshot = true }: { snapshot?: boolean }) {
  const state = useWorkspace();
  return <div className={"picker " + (!snapshot ? "single" : "")}>
    <Select label="Repository" value={state.repo?.repo_id ?? ""} onChange={(e) => state.chooseRepo(e.target.value)}>
      {!state.catalog?.repositories.length && <option value="">No repositories</option>}
      {state.catalog?.repositories.map((repo) => <option key={repo.repo_id} value={repo.repo_id}>{repoName(repo)}</option>)}
    </Select>
    {snapshot && <Select label="Snapshot" value={state.snapshot?.snapshot_id ?? ""} onChange={(e) => state.chooseSnapshot(e.target.value)}>
      {!state.snapshots.length && <option value="">No snapshots</option>}
      {state.snapshots.map((item) => <option key={item.snapshot_id} value={item.snapshot_id}>{snapshotLabel(item)} · {item.snapshot_id.slice(-6)}</option>)}
    </Select>}
  </div>;
}
