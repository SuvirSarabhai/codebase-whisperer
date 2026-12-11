"use client";

import { useEffect, useState } from "react";
import { api, post } from "@/lib/api";
import { Badge, Message, PageHeading, Panel, Select } from "./ui";

const providerNames: Record<string, string> = {
  none: "Local search only", anthropic: "Claude (Anthropic)", xai: "Grok (xAI)",
  nim: "NVIDIA NIM", openai: "OpenAI", gemini: "Google Gemini", groq: "Groq",
};

interface ModelSettings {
  provider: string;
  model_id: string;
  max_output_tokens: number | null;
  providers: Record<string, {
    configured: boolean; key_env: string; default_model: string; default_limit: number;
  }>;
}

export function Settings() {
  const [settings, setSettings] = useState<ModelSettings>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    api<ModelSettings>("/settings", { signal: controller.signal }).then(setSettings)
      .catch((error: Error) => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, []);
  const current = settings?.providers[settings.provider];
  return <>
    <PageHeading title="Settings" description="Choose the provider, model, and output limit for external answers." />
    {error && <Message>{error}</Message>}
    {settings && current ? <Panel title="Large language model" className="settings-panel">
      <form className="panel-body stack" onSubmit={async (event) => {
        event.preventDefault(); setBusy(true); setError(""); setSaved(false);
        try {
          const { provider, model_id, max_output_tokens } = settings;
          setSettings(await post<ModelSettings>("/settings", { provider, model_id, max_output_tokens }));
          setSaved(true);
        } catch (error) { setError((error as Error).message); }
        finally { setBusy(false); }
      }}>
        <Select label="Provider" value={settings.provider} disabled={busy}
          onChange={(e) => { setSaved(false); setSettings({
            ...settings, provider: e.target.value, model_id: "", max_output_tokens: null,
          }); }}>
          {Object.entries(providerNames).map(([id, name]) => <option value={id} key={id}>{name}</option>)}
        </Select>
        {settings.provider !== "none" && <>
          <div className="key-value"><span>Server credential</span>
            <Badge tone={current.configured ? "success" : "warning"}>{current.configured ? "Configured" : "Missing"}</Badge></div>
          <p className="muted small">Set <code>{current.key_env}</code> in the backend <code>.env</code> and restart FastAPI after changing credentials.</p>
          <label className="field">Model ID<input maxLength={120} disabled={busy} value={settings.model_id}
            placeholder={current.default_model} onChange={(e) => {
              setSaved(false); setSettings({ ...settings, model_id: e.target.value });
            }} /></label>
          <label className="field">Max output tokens<input type="number" step={1} min={128} max={8192}
            disabled={busy} placeholder={String(current.default_limit)} value={settings.max_output_tokens ?? ""}
            onChange={(e) => {
              setSaved(false); setSettings({ ...settings, max_output_tokens: e.target.value === "" ? null : Number(e.target.value) });
            }} />
            <small>Leave blank for the provider default. Each generation attempt uses this limit. Some models count reasoning toward it.</small>
          </label>
        </>}
        <p className="muted small">Source is sent only when you enable External answers for a question.</p>
        <div className="actions"><button className="button primary" disabled={busy}>
          {busy ? "Saving…" : "Save settings"}</button>{saved && <span role="status">Settings saved</span>}</div>
      </form>
    </Panel> : !error && <div className="loading" role="status">Loading settings…</div>}
  </>;
}
