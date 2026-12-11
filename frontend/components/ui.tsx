"use client";

import { useEffect, useRef, useState } from "react";
import { Activity, Check, ChevronDown, CircleAlert, Copy, FileCode2, GitBranch,
  GitFork, Layers3, Search, X } from "lucide-react";
import { api, modeLabel, modes, post, spanLabel, type Mode, type SourceRef } from "@/lib/api";

export function PageHeading({ title, description, action }: {
  title: string; description: string; action?: React.ReactNode;
}) {
  return <header className="page-heading"><div><h1>{title}</h1><p>{description}</p></div>{action}</header>;
}
export function Panel({ title, icon, action, children, className = "" }: {
  title?: string; icon?: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string;
}) {
  return <section className={"panel " + className}>{title && <header className="panel-heading">
    <h2>{icon}{title}</h2>{action}</header>}{children}</section>;
}
export function Select({ label, children, ...props }: React.SelectHTMLAttributes<HTMLSelectElement> & {
  label: string;
}) {
  return <label className="field"><span>{label}</span><span className="select-wrap">
    <select {...props}>{children}</select><ChevronDown aria-hidden size={15} /></span></label>;
}
export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return <div className="empty"><div className="empty-icon"><Activity size={21} /></div>
    <strong>{title}</strong>{children && <div>{children}</div>}</div>;
}
export function Message({ children, tone = "danger" }: { children: React.ReactNode; tone?: "danger" | "note" }) {
  return <div className={"message " + tone} role={tone === "danger" ? "alert" : "status"}>
    <CircleAlert size={17} /><span>{children}</span></div>;
}
export function Badge({ children, tone = "neutral" }: { children: React.ReactNode; tone?: string }) {
  return <span className={"badge " + tone}>{children}</span>;
}
export function CopyButton({ value, label = "Copy", compact = false }: {
  value: string; label?: string; compact?: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  return <button type="button" className={"button secondary " + (compact ? "icon-button" : "")}
    aria-label={label} title={failed ? "Clipboard unavailable" : copied ? "Copied" : label}
    disabled={!value} onClick={async () => {
      try {
        await navigator.clipboard.writeText(value); setCopied(true); setFailed(false);
        setTimeout(() => setCopied(false), 1500);
      } catch { setFailed(true); }
    }}>{copied ? <Check size={15} /> : <Copy size={15} />}{!compact && (failed ? "Clipboard unavailable" : copied ? "Copied" : label)}</button>;
}
export function LabelEditor({ id, kind, label, onSave }: {
  id: string; kind: "snapshot" | "report"; label?: string; onSave: () => Promise<void>;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return <>
    <button type="button" className="button secondary small-button" onClick={() => {
      setName(label ?? ""); setError(""); dialog.current?.showModal();
    }}>Rename {kind}</button>
    <dialog className="form-dialog" aria-label={"Rename " + kind} ref={dialog}>
      <Panel title={"Rename " + kind}>
        <form className="panel-body stack" onSubmit={async (e) => {
          e.preventDefault(); setBusy(true); setError("");
          try {
            const endpoint = kind === "snapshot" ? "/snapshots/" : "/reports/";
            await post(endpoint + id + "/label", { label: name });
            await onSave(); dialog.current?.close();
          } catch (error) { setError((error as Error).message); }
          finally { setBusy(false); }
        }}>
          <label className="field">Display name<input autoFocus value={name} maxLength={80}
            onChange={(e) => setName(e.target.value)} placeholder="e.g. Before auth refactor" /></label>
          <p className="muted small">Leave blank to clear the name. The ID stays <code>{id}</code>.</p>
          {error && <Message>{error}</Message>}
          <div className="actions right"><button type="button" className="button secondary"
            onClick={() => dialog.current?.close()}>Cancel</button>
            <button className="button primary" disabled={busy}>{busy ? "Saving…" : "Save name"}</button></div>
        </form>
      </Panel>
    </dialog>
  </>;
}

const modeIcons = { keyword: Search, vector: Layers3, hybrid: GitBranch, graph: GitFork };
export function Modes({ current, onChange }: { current: Mode; onChange: (mode: Mode) => void }) {
  return <div className="mode-group" role="group" aria-label="Retrieval mode">{modes.map((mode) => {
    const Icon = modeIcons[mode];
    return <button key={mode} type="button" className={"button mode " + (mode === current ? "selected" : "")}
      aria-pressed={mode === current} onClick={() => onChange(mode)}><Icon size={15} />{modeLabel(mode)}</button>;
  })}</div>;
}

export function SourcePreview({ snapshotId, reference, onClose }: {
  snapshotId: string; reference: SourceRef; onClose?: () => void;
}) {
  const [result, setResult] = useState<{ key: string; text?: string; error?: string }>();
  const key = snapshotId + "/" + spanLabel(reference);
  const { path, start_line, end_line } = reference;
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      path, start: String(start_line), ...(end_line ? { end: String(Math.min(end_line, start_line + 119)) } : {}),
    });
    api<{ text: string }>("/snapshots/" + snapshotId + "/source?" + params, { signal: controller.signal })
      .then(({ text }) => setResult({ key, text }))
      .catch((error: Error) => { if (!controller.signal.aborted) setResult({ key, error: error.message }); });
    return () => controller.abort();
  }, [snapshotId, path, start_line, end_line, key]);

  return <div className="source">
    <header><span><FileCode2 size={15} />{end_line ? spanLabel(reference) : path}</span>
      {onClose && <button className="button quiet icon-button" aria-label="Close preview" onClick={onClose}><X size={16} /></button>}</header>
    {result?.key !== key ? <div className="loading compact">Loading source…</div>
      : result.error ? <Message>{result.error}</Message>
      : <pre aria-label="Captured source">{(result.text ?? "").replace(/\r\n/g, "\n").replace(/\n$/, "").split("\n")
        .map((line, index) => <span className="code-line" key={index}><span>{start_line + index}</span><code>{line || " "}</code></span>)}</pre>}
  </div>;
}
