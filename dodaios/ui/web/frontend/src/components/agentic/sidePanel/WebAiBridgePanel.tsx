import { useCallback, useEffect, useRef, useState } from "react";
import { ClipboardCopy, ExternalLink, Globe, Loader2, RefreshCw, Upload } from "lucide-react";
import { fill, useLocaleChunk, useT } from "@/i18n";
import { usePanelWorkspace } from "@/store/ideChat";
import { openExternalUrl } from "@/lib/openExternal";
import { BrandedSelect } from "@/components/ui/select";
import { WebAiExecution } from "./WebAiExecution";
import { WEB_AI_WEBSITES, webAiApi, type WebAiAction, type WebAiProvider, type WebAiTask } from "@/lib/webAiApi";

const BUTTON = "inline-flex items-center justify-center gap-1.5 rounded-md border border-border px-2.5 py-1.5 text-xs hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40";
const INPUT = "w-full rounded-md border border-input bg-background px-2.5 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring";
const MAX_IMPORT_BYTES = 256 * 1024;
const ACTIONS: Readonly<Record<string, readonly WebAiAction[]>> = {
  manual_handoff_ready: ["pause", "cancel"],
  awaiting_submission: ["await_result", "pause", "cancel"],
  awaiting_result: ["pause", "cancel"],
  paused: ["resume", "cancel"],
  failed: ["retry", "cancel"],
  quota_limited: ["retry", "cancel"],
  review_required: ["cancel"],
  result_imported: ["cancel"],
};

/** Text import never executes commands or renders HTML supplied by a website. */
export function WebAiBridgePanel() {
  const ready = useLocaleChunk("web_ai");
  const t = useT();
  const workspace = usePanelWorkspace();
  const workspaceId = workspace?.id ?? "";
  const activeWorkspace = useRef(workspaceId);
  activeWorkspace.current = workspaceId;
  const generation = useRef(0);
  const [providers, setProviders] = useState<WebAiProvider[]>([]);
  const [tasks, setTasks] = useState<WebAiTask[]>([]);
  const [task, setTask] = useState<WebAiTask | null>(null);
  const [provider, setProvider] = useState("chatgpt_web");
  const [objective, setObjective] = useState("");
  const [expectedOutput, setExpectedOutput] = useState("");
  const [files, setFiles] = useState("");
  const [response, setResponse] = useState("");
  const [artifactName, setArtifactName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const importFile = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    if (!workspaceId) return;
    const current = ++generation.current;
    setBusy(true); setError("");
    try {
      const [nextProviders, nextTasks] = await Promise.all([webAiApi.providers(), webAiApi.tasks(workspaceId)]);
      if (generation.current !== current) return;
      setProviders(nextProviders.providers); setTasks(nextTasks.tasks);
    } catch (cause) {
      if (generation.current === current) setError(cause instanceof Error ? cause.message : t("web_ai.failure"));
    } finally { if (generation.current === current) setBusy(false); }
  }, [workspaceId, t]);

  useEffect(() => {
    setTask(null); setTasks([]); setResponse(""); setArtifactName(""); setError(""); setNotice("");
    setObjective(""); setExpectedOutput(""); setFiles("");
    if (ready) void refresh();
    return () => { generation.current += 1; };
  }, [workspaceId, ready, refresh]);

  const run = async (action: () => Promise<void>) => {
    const current = generation.current;
    setBusy(true); setError(""); setNotice("");
    try { await action(); }
    catch (cause) { if (current === generation.current) setError(cause instanceof Error ? cause.message : t("web_ai.failure")); }
    finally { if (current === generation.current) setBusy(false); }
  };
  const acceptTask = (next: WebAiTask) => {
    if (activeWorkspace.current !== workspaceId) return;
    setTask(next);
    setTasks((existing) => [next, ...existing.filter((item) => item.task_id !== next.task_id)]);
  };
  const create = () => run(async () => {
    const next = await webAiApi.create({ workspace_id: workspaceId, provider, objective: objective.trim(), expected_output: expectedOutput.trim(), approved_files: files.split(/\r?\n/).map((path) => path.trim()).filter(Boolean) });
    if (activeWorkspace.current !== workspaceId) return;
    acceptTask(next); setResponse(""); setArtifactName("");
  });
  const website = task ? WEB_AI_WEBSITES[task.provider] : undefined;
  const uncertainExecution = task?.execution?.state === "uncertain";
  const taskBlocked = !!task && (uncertainExecution || ["cancelled", "completed", "paused", "executing"].includes(task.status));
  const openWebsite = () => run(async () => {
    if (!task || !website) return;
    if (!(await openExternalUrl(website))) throw new Error(t("web_ai.browser_failed"));
    // Opening a website confirms only the handoff, never account authentication.
    if (task.status === "manual_handoff_ready") acceptTask(await webAiApi.state(task.task_id, "handoff"));
    if (activeWorkspace.current === workspaceId) setNotice(t("web_ai.browser_opened"));
  });
  const copyPrompt = () => run(async () => {
    if (!task?.prompt) return;
    try { await navigator.clipboard.writeText(task.prompt); }
    catch { throw new Error(t("web_ai.copy_failed")); }
    if (activeWorkspace.current === workspaceId) setNotice(t("web_ai.copied"));
  });
  const copyReview = () => run(async () => {
    if (!task) return;
    const review = await webAiApi.review(task.task_id);
    try { await navigator.clipboard.writeText(review.prompt); }
    catch { throw new Error(t("web_ai.copy_failed")); }
    if (activeWorkspace.current === workspaceId) setNotice(t("web_ai.review_copied"));
  });
  const importResponse = () => run(async () => {
    if (!task) return;
    if (new TextEncoder().encode(response).length > MAX_IMPORT_BYTES) throw new Error(t("web_ai.file_refused"));
    const next = await webAiApi.import(task.task_id, { text: response, context_revision: task.context_revision, kind: artifactName ? "artifact" : "response", ...(artifactName ? { name: artifactName } : {}) });
    if (activeWorkspace.current !== workspaceId) return;
    acceptTask(next); setResponse(""); setArtifactName(""); setNotice(t("web_ai.imported"));
  });
  const chooseFile = (file: File | undefined) => run(async () => {
    if (!file) return;
    if (file.size > MAX_IMPORT_BYTES || !/\.(txt|md|json|diff|patch|py|js|jsx|ts|tsx|html|css)$/i.test(file.name)) throw new Error(t("web_ai.file_refused"));
    let text: string;
    try { text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer()); }
    catch { throw new Error(t("web_ai.file_refused")); }
    if (text.includes("\0")) throw new Error(t("web_ai.file_refused"));
    if (activeWorkspace.current !== workspaceId) return;
    setResponse(text); setArtifactName(file.name);
  });
  const statusLabel = (status: string) => {
    const key = `web_ai.states.${status}`;
    const label = t(key);
    return label === key ? t("web_ai.states.unsupported_integration") : label;
  };

  if (!ready) return <div className="flex justify-center p-6"><Loader2 className="h-4 w-4 animate-spin" /></div>;
  if (!workspaceId) return <p className="p-4 text-sm text-muted-foreground">{t("web_ai.choose_workspace")}</p>;

  return <section className="h-full space-y-4 overflow-y-auto p-4 text-sm" aria-label={t("web_ai.title")} aria-busy={busy}>
    <header className="flex items-start justify-between gap-3">
      <div><h2 className="font-semibold">{t("web_ai.title")}</h2><p className="mt-1 break-all text-xs text-muted-foreground">{workspace?.name}</p></div>
      <button type="button" className={BUTTON} disabled={busy} aria-label={t("web_ai.refresh")} onClick={() => void refresh()}><RefreshCw className="h-3.5 w-3.5" /></button>
    </header>
    <p className="rounded-lg border border-border bg-muted/30 p-3 text-xs text-muted-foreground">{t("web_ai.supervised_hint")}</p>
    {error && <p role="alert" className="break-words rounded-md border border-destructive/30 p-2 text-xs text-destructive">{error}</p>}
    {notice && <p role="status" className="text-xs text-muted-foreground">{notice}</p>}
    <div className="grid gap-2">
      {providers.map((item) => <button type="button" key={item.id} disabled={busy || !WEB_AI_WEBSITES[item.id]} aria-pressed={provider === item.id}
        onClick={() => setProvider(item.id)} className={`flex items-center gap-2 rounded-lg border p-3 text-left ${provider === item.id ? "border-primary bg-primary/5" : "border-border"}`}>
        <Globe className="h-4 w-4 shrink-0 text-muted-foreground" /><span className="min-w-0 flex-1"><span className="block font-medium">{item.label ?? item.name}</span><span className="block text-xs text-muted-foreground">{t(WEB_AI_WEBSITES[item.id] ? "web_ai.manual_capability" : "web_ai.local_capability")}</span></span>
      </button>)}
    </div>
    <form className="space-y-3" onSubmit={(event) => { event.preventDefault(); void create(); }}>
      <label className="block space-y-1 text-xs text-muted-foreground"><span>{t("web_ai.objective")}</span><textarea required maxLength={16000} rows={3} value={objective} onChange={(event) => setObjective(event.target.value)} className={INPUT} /></label>
      <label className="block space-y-1 text-xs text-muted-foreground"><span>{t("web_ai.expected_output")}</span><textarea maxLength={4000} rows={2} value={expectedOutput} onChange={(event) => setExpectedOutput(event.target.value)} className={INPUT} /></label>
      <label className="block space-y-1 text-xs text-muted-foreground"><span>{t("web_ai.approved_files")}</span><textarea rows={2} value={files} onChange={(event) => setFiles(event.target.value)} placeholder={t("web_ai.files_hint")} className={`${INPUT} font-mono text-xs`} /></label>
      <button type="submit" disabled={busy || !objective.trim() || !providers.some((item) => item.id === provider && !!WEB_AI_WEBSITES[item.id])} className={`${BUTTON} w-full bg-primary text-primary-foreground hover:bg-primary/90`}>{t("web_ai.prepare")}</button>
    </form>
    <div className="block space-y-1 text-xs text-muted-foreground"><span>{t("web_ai.history")}</span><BrandedSelect
      ariaLabel={t("web_ai.history")} placeholder={t("web_ai.select_task")} className="w-full"
      value={task?.task_id ?? ""} disabled={busy}
      options={tasks.map((item) => ({ value: item.task_id, label: `${item.objective.slice(0, 70)} - ${statusLabel(item.status)}` }))}
      onValueChange={(id) => { if (id) void run(async () => { acceptTask(await webAiApi.task(id)); setResponse(""); setArtifactName(""); }); }}
    /></div>
    {task && <article className="space-y-3 border-t border-border pt-4">
      <WebAiExecution key={`${workspaceId}:${task.task_id}:${task.context_revision}`} task={task} workspaceId={workspaceId} folder={workspace?.path ?? ""} onTask={acceptTask} />
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="break-words font-medium">{task.objective}</h3><span className="rounded-full bg-muted px-2 py-1 text-xs">{statusLabel(task.status)}</span></div>
      <p className="text-xs text-muted-foreground">{fill(t("web_ai.revision"), { revision: task.context_revision })}</p>
      <details open className="rounded-lg border border-border p-3"><summary className="cursor-pointer text-xs font-medium">{t("web_ai.context_preview")}</summary><textarea readOnly value={task.prompt ?? ""} rows={10} aria-label={t("web_ai.context_preview")} className="mt-2 w-full resize-y bg-transparent font-mono text-xs outline-none" /></details>
      <div className="flex flex-wrap gap-2"><button type="button" disabled={busy || !task.prompt} className={BUTTON} onClick={() => void copyPrompt()}><ClipboardCopy className="h-3.5 w-3.5" />{t("web_ai.copy")}</button><button type="button" disabled={busy || !website || taskBlocked} className={BUTTON} onClick={() => void openWebsite()}><ExternalLink className="h-3.5 w-3.5" />{t("web_ai.open")}</button></div>
      <button type="button" disabled={busy || taskBlocked} className={BUTTON} onClick={() => void run(async () => acceptTask(await webAiApi.prepare(task.task_id)))}>{t("web_ai.refresh_context")}</button>
      <p className="text-xs text-muted-foreground">{t("web_ai.auth_unknown")}</p>
      <label className="block space-y-1 text-xs text-muted-foreground"><span>{t("web_ai.response")}</span><textarea rows={5} maxLength={MAX_IMPORT_BYTES} value={response} onChange={(event) => { setResponse(event.target.value); setArtifactName(""); }} className={`${INPUT} font-mono text-xs`} /></label>
      {artifactName && <p className="break-all text-xs text-muted-foreground">{artifactName}</p>}
      <div className="flex flex-wrap gap-2"><button type="button" disabled={busy || !response.trim() || taskBlocked} className={BUTTON} onClick={() => void importResponse()}>{t("web_ai.import")}</button><button type="button" disabled={busy || taskBlocked} className={BUTTON} onClick={() => importFile.current?.click()}><Upload className="h-3.5 w-3.5" />{t("web_ai.artifact")}</button></div>
      <input ref={importFile} type="file" hidden accept=".txt,.md,.json,.diff,.patch,.py,.js,.jsx,.ts,.tsx,.html,.css" onChange={(event) => { void chooseFile(event.target.files?.[0]); event.target.value = ""; }} aria-label={t("web_ai.artifact")} />
      <div className="flex flex-wrap gap-2">{(uncertainExecution ? [] : ACTIONS[task.status] ?? []).map((action) => <button type="button" key={action} disabled={busy} className={BUTTON} onClick={() => void run(async () => acceptTask(await webAiApi.state(task.task_id, action)))}>{t(`web_ai.actions.${action}`)}</button>)}</div>
      <button type="button" className={BUTTON} disabled={busy || taskBlocked} onClick={() => void run(async () => acceptTask(await webAiApi.verify(task.task_id)))}>{t("web_ai.verify")}</button>
      <p className="text-xs text-muted-foreground">{t("web_ai.verify_hint")}</p>
      {!!task.verification_results && <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify(task.verification_results, null, 2)}</pre>}
      <details className="rounded-lg border border-border p-3"><summary className="cursor-pointer text-xs font-medium">{t("web_ai.review")}</summary><p className="my-2 text-xs text-muted-foreground">{t("web_ai.review_hint")}</p><pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words text-xs">{JSON.stringify(task.artifacts ?? [], null, 2)}</pre></details>
      <button type="button" className={BUTTON} disabled={busy || !task.artifacts?.length} onClick={() => void copyReview()}>{t("web_ai.copy_review")}</button>
      <details className="rounded-lg border border-border p-3"><summary className="cursor-pointer text-xs font-medium">{t("web_ai.usage")}</summary><p className="mt-2 text-xs text-muted-foreground">{t("web_ai.usage_hint")}</p><pre className="mt-2 whitespace-pre-wrap break-words text-xs">{JSON.stringify(task.usage ?? {}, null, 2)}</pre></details>
    </article>}
  </section>;
}
