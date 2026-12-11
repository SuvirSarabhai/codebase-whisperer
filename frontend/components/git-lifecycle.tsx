"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { GitBranch } from "lucide-react";
import { api, dateLabel, post } from "@/lib/api";
import { Badge, Empty, Message, PageHeading, Panel } from "./ui";
import { useWorkspace, WorkspacePicker } from "./workspace";

interface Activity {
  ref: string;
  action: "created" | "updated" | "deleted";
  before: string | null;
  after: string | null;
  detected_at: string;
}
interface Watch {
  enabled: boolean;
  last_checked_at: string | null;
  error: string | null;
  unread: number;
  events: Activity[];
}

export function GitLifecycle() {
  const { repo } = useWorkspace();
  return <>
    <PageHeading title="Git Lifecycle" description="Watch public GitHub branches and tags for changes." />
    <Panel><div className="panel-body"><WorkspacePicker snapshot={false} /></div></Panel>
    {repo?.source_kind === "github" ? <RepositoryWatch key={repo.repo_id} repoId={repo.repo_id} /> :
      <Empty title="Select a GitHub repository">
        <Link className="text-button" href="/repositories">Register a public GitHub URL</Link>
      </Empty>}
  </>;
}

function RepositoryWatch({ repoId }: { repoId: string }) {
  const path = "/repos/" + repoId + "/git-lifecycle";
  const [watch, setWatch] = useState<Watch>();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    function load() {
      void api<Watch>(path, { signal: controller.signal }).then((value) => {
        if (!controller.signal.aborted) setWatch(value);
      }).catch((error: Error) => {
        if (!controller.signal.aborted) setError(error.message);
      });
    }
    load();
    const timer = window.setInterval(load, 5000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [path]);

  async function act(action: "watch" | "pause" | "check" | "read") {
    setPending(true); setError("");
    try { setWatch(await post<Watch>(path, { action })); }
    catch (error) { setError((error as Error).message); }
    finally { setPending(false); }
  }

  return <Panel title="Repository activity" icon={<GitBranch size={18} />}
    action={watch && <Badge tone={watch.enabled ? "success" : "neutral"}>
      {watch.enabled ? "Watching" : "Paused"}
    </Badge>}>
    <div className="panel-body stack">
      <div className="actions">
        <button className="button primary" disabled={!watch || pending} onClick={() => void act(watch?.enabled ? "pause" : "watch")}>
          {watch?.enabled ? "Pause monitoring" : "Watch repository"}
        </button>
        <button className="button secondary" disabled={!watch || pending} onClick={() => void act("check")}>Check now</button>
        <button className="button secondary" disabled={!watch?.unread || pending} onClick={() => void act("read")}>Mark as read</button>
        {watch?.unread ? <Badge tone="info">{watch.unread} new</Badge> : null}
      </div>
      <p className="muted small">Checks about once a minute while the backend is running. The first check records the starting branch and tag tips.</p>
      {watch?.last_checked_at && <p className="muted small">Last checked {dateLabel(watch.last_checked_at)}</p>}
      {error && <Message>{error}</Message>}
      {watch?.error && <Message>{watch.error}. The previous ref state was kept.</Message>}
      {watch?.events.length ? <div className="table-wrap"><table>
        <thead><tr><th>Ref</th><th>Change</th><th>Previous</th><th>Current</th><th>Detected</th></tr></thead>
        <tbody>{watch.events.map((event) => {
          const branch = event.ref.startsWith("refs/heads/");
          return <tr key={event.detected_at + event.ref}>
            <td>{branch ? "Branch" : "Tag"} <code>{event.ref.replace(/^refs\/(heads|tags)\//, "")}</code></td>
            <td><Badge tone={event.action === "deleted" ? "warning" : "info"}>{event.action}</Badge></td>
            <td><code title={event.before ?? undefined}>{event.before?.slice(0, 10) ?? "—"}</code></td>
            <td><code title={event.after ?? undefined}>{event.after?.slice(0, 10) ?? "—"}</code></td>
            <td>{dateLabel(event.detected_at)}</td>
          </tr>;
        })}</tbody>
      </table></div> : <Empty title={watch ? "No changes detected yet" : "Loading Git activity…"} />}
      <Link className="text-button" href="/analyse">Go to Analyse Changes</Link>
    </div>
  </Panel>;
}
