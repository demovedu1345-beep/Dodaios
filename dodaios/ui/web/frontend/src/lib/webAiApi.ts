import { fill, translate } from "@/i18n";

export interface WebAiProvider {
  id: string;
  name?: string;
  label?: string;
  kind?: string;
  available?: boolean;
  capabilities?: Record<string, unknown> | string[];
}

export interface WebAiTask {
  task_id: string;
  provider: string;
  objective: string;
  status: string;
  context_revision: number;
  prompt?: string;
  context?: unknown;
  approved_files?: unknown[];
  artifacts?: unknown[];
  usage?: unknown;
  verification_results?: unknown;
  error?: string | null;
  execution?: Record<string, unknown>;
}

export type WebAiAction = "handoff" | "await_result" | "pause" | "resume" | "cancel" | "retry";

async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/web-ai${path}`, {
    cache: "no-store",
    ...(body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    }),
  });
  // Backend errors are diagnostic detail. The visible explanation uses the
  // same language resolver as the rest of the workspace.
  if (!response.ok) throw new Error(fill(translate("web_ai.request_failed"), { status: response.status }));
  return response.json() as Promise<T>;
}

export const webAiApi = {
  execute: (id: string, body: {workspace_id: string; session_id: string; artifact_id: string; context_revision: number; approved: true}) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/execute`, body),
  execution: (id: string, workspaceId: string) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/execution?workspace_id=${encodeURIComponent(workspaceId)}`),
  cancelExecution: (id: string, workspaceId: string) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/execution/cancel`, { workspace_id: workspaceId }),
  providers: () => request<{ providers: WebAiProvider[] }>("/providers"),
  tasks: (workspaceId: string) => request<{ tasks: WebAiTask[] }>(`/tasks?workspace_id=${encodeURIComponent(workspaceId)}`),
  create: (body: { workspace_id: string; provider: string; objective: string; expected_output: string; approved_files: string[] }) => request<WebAiTask>("/tasks", body),
  task: (id: string) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}`),
  prepare: (id: string) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/prepare`, {}),
  review: (id: string) => request<{ prompt: string; execution_started: false }>(`/tasks/${encodeURIComponent(id)}/review`),
  import: (id: string, body: { text: string; context_revision: number; kind: "response" | "artifact" | "proposed_patch"; name?: string }) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/import`, body),
  verify: (id: string) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/verify`, {}),
  state: (id: string, action: WebAiAction) => request<WebAiTask>(`/tasks/${encodeURIComponent(id)}/state`, { action }),
};

/** Provider destinations are local constants, never URLs from imported content. */
export const WEB_AI_WEBSITES: Readonly<Record<string, string>> = {
  chatgpt_web: "https://chatgpt.com/",
  gemini_web: "https://gemini.google.com/",
};
