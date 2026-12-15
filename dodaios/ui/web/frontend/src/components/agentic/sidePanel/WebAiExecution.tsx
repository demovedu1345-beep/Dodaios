import { useEffect, useState, useRef } from "react";
import { BrandedSelect } from "@/components/ui/select";
import { useT } from "@/i18n";
import { fetchAgentChatSessions, type AgentChatSession } from "@/lib/agentChatApi";
import { webAiApi, type WebAiTask } from "@/lib/webAiApi";

function folderKey(value: string) {
  const normalized = value.replace(/\\/g, "/").replace(/\/+$/, "");
  return /^[a-z]:\//i.test(normalized) ? normalized.toLowerCase() : normalized;
}

export function WebAiExecution({ task, workspaceId, folder, onTask }: {task: WebAiTask; workspaceId: string; folder: string; onTask: (task: WebAiTask) => void}) {
  const t = useT();
  const live = useRef(true);
  const polling = useRef(false);
  const operation = useRef(0);
  const mutating = useRef(false);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const [sessions, setSessions] = useState<AgentChatSession[]>([]);
  const [session, setSession] = useState("");
  const [artifact, setArtifact] = useState("");
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [sessionRefresh, setSessionRefresh] = useState(0);
  const artifacts = (task.artifacts ?? []).filter((item): item is { id: string; name?: string; context_revision: number } => {
    if (!item || typeof item !== "object") return false;
    const row = item as Record<string, unknown>;
    return typeof row.id === "string" && !!row.id && row.context_revision === task.context_revision
      && (row.name === undefined || typeof row.name === "string");
  });
  useEffect(() => {
    let alive = true;
    setSession(""); setArtifact(""); setApproved(false); setSessions([]);
    fetchAgentChatSessions().then((rows) => { if (alive) setSessions(rows.filter((row) => !!folder && !row.running && !row.computer_id && folderKey(row.cwd ?? "") === folderKey(folder))); }).catch(() => { if (alive) setError(t("web_ai.failure")); });
    return () => { alive = false; };
  }, [folder, t, sessionRefresh]);
  const active = ["reserved", "running"].includes(String(task.execution?.state ?? ""));
  useEffect(() => {
    if (!active) return;
    let current = true;
    const timer = setInterval(() => {
      if (polling.current || mutating.current) return;
      const epoch = operation.current;
      polling.current = true;
      void webAiApi.execution(task.task_id, workspaceId).then((result) => {
        if (current && live.current && epoch === operation.current) onTask(result);
      }).catch((cause) => {
        if (current && live.current && epoch === operation.current) setError(cause instanceof Error ? cause.message : t("web_ai.failure"));
      }).finally(() => { polling.current = false; });
    }, 2000);
    return () => { current = false; clearInterval(timer); };
  }, [active, task.task_id, task.execution?.turn_id, workspaceId, onTask, t]);
  const invoke = async (launch: boolean, cancel = false) => {
    if (mutating.current) return;
    if (launch && (!approved || !session || !artifacts.some((row) => row.id === artifact) || task.execution)) return;
    const epoch = ++operation.current;
    mutating.current = true;
    setBusy(true); setError("");
    try { const result = launch ? await webAiApi.execute(task.task_id, {workspace_id: workspaceId, session_id: session, artifact_id: artifact, context_revision: task.context_revision, approved: true}) : cancel ? await webAiApi.cancelExecution(task.task_id, workspaceId) : await webAiApi.execution(task.task_id, workspaceId); if (live.current && epoch === operation.current) { onTask(result); setApproved(false); } }
    catch (cause) { if (live.current && epoch === operation.current) setError(cause instanceof Error ? cause.message : t("web_ai.failure")); }
    finally { mutating.current = false; if (live.current) setBusy(false); }
  };
  return <section className="space-y-2 border-t border-border pt-3">
    <h3 className="text-xs font-medium">{t("web_ai.execution_title")}</h3>
    {!task.execution && <button type="button" disabled={busy} onClick={() => setSessionRefresh((value) => value + 1)} className="rounded border border-border px-3 py-2 text-xs">{t("web_ai.refresh")}</button>}
    <BrandedSelect ariaLabel={t("web_ai.execution_session")} value={session} disabled={busy || !!task.execution} onValueChange={(value) => { setSession(value); setApproved(false); }} options={[{value:"",label:t("web_ai.select_task")},...sessions.map((row) => ({value:row.session_id,label:`${row.title} / ${row.provider}`}))]} />
    <BrandedSelect ariaLabel={t("web_ai.execution_artifact")} value={artifact} disabled={busy || !!task.execution} onValueChange={(value) => { setArtifact(value); setApproved(false); }} options={[{value:"",label:t("web_ai.select_task")},...artifacts.map((row) => ({value:row.id,label:row.name || row.id}))]} />
    <label className="flex items-start gap-2 text-xs"><input type="checkbox" checked={approved} disabled={busy || !!task.execution} onChange={(event) => setApproved(event.target.checked)} />{t("web_ai.execution_approve")}</label>
    <button type="button" disabled={busy || !approved || !session || !artifact || task.status !== "review_required" || !!task.execution} onClick={() => void invoke(true)} className="rounded border border-border px-3 py-2 text-xs disabled:opacity-40">{t("web_ai.execution_start")}</button>
    {task.execution && <><button type="button" disabled={busy} onClick={() => void invoke(false)} className="ml-2 rounded border border-border px-3 py-2 text-xs">{t("web_ai.refresh")}</button>{active && !!task.execution.turn_id && <button type="button" disabled={busy} onClick={() => void invoke(false, true)} className="ml-2 rounded border border-border px-3 py-2 text-xs">{t("web_ai.actions.cancel")}</button>}<p role="status" className="break-all text-xs">{t(`web_ai.states.${active ? "executing" : task.execution.state === "uncertain" ? "failed" : String(task.execution.state ?? task.status)}`)} / {String(task.execution.session_id ?? "")} / {String(task.execution.turn_id ?? "")}</p>{!!task.execution.detail && <p className="text-xs text-muted-foreground">{String(task.execution.detail)}</p>}</>}
    {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
  </section>;
}
