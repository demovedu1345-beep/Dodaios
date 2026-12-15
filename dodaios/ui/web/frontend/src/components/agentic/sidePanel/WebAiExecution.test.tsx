import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WebAiExecution } from "./WebAiExecution";
import { webAiApi, type WebAiTask } from "@/lib/webAiApi";
import { fetchAgentChatSessions } from "@/lib/agentChatApi";

vi.mock("@/i18n", async (original) => {
  const actual = await original<typeof import("@/i18n")>();
  const t = (key: string) => key;
  return { ...actual, useT: () => t };
});
vi.mock("@/lib/agentChatApi", () => ({ fetchAgentChatSessions: vi.fn().mockResolvedValue([
  { session_id: "local", title: "Ready", provider: "runner", cwd: "/project", running: false },
  { session_id: "busy", title: "Busy", provider: "runner", cwd: "/project", running: true },
  { session_id: "remote", title: "Remote", provider: "runner", cwd: "/project", computer_id: "remote" },
]) }));
vi.mock("@/lib/webAiApi", () => ({ webAiApi: {
  execute: vi.fn(), execution: vi.fn(), cancelExecution: vi.fn(),
} }));

const task: WebAiTask = {
  task_id: "task", provider: "chatgpt_web", objective: "Task", status: "review_required",
  context_revision: 3, artifacts: [{ id: "artifact", name: "proposal", context_revision: 3 }],
};
const running: WebAiTask = { ...task, status: "executing", execution: {
  id: "receipt", state: "running", session_id: "local", turn_id: "real-turn",
} };

beforeEach(() => {
  vi.mocked(webAiApi.execute).mockResolvedValue(running);
  vi.mocked(webAiApi.execution).mockResolvedValue({ ...running, execution: {
    ...running.execution, state: "completed",
  } });
  vi.mocked(webAiApi.cancelExecution).mockResolvedValue({ ...running, execution: {
    ...running.execution, state: "cancelled",
  } });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.restoreAllMocks(); vi.useRealTimers(); });

async function chooseSessionAndArtifact() {
  fireEvent.click(screen.getByRole("combobox", { name: "web_ai.execution_session" }));
  fireEvent.click(await screen.findByRole("option", { name: "Ready / runner" }));
  fireEvent.click(screen.getByRole("combobox", { name: "web_ai.execution_artifact" }));
  fireEvent.click(await screen.findByRole("option", { name: "proposal" }));
}

it("requires explicit artifact, session and approval before linking a real turn", async () => {
  const onTask = vi.fn();
  render(<WebAiExecution task={task} workspaceId="workspace" folder="/project" onTask={onTask} />);
  const start = screen.getByRole("button", { name: "web_ai.execution_start" }) as HTMLButtonElement;
  expect(start.disabled).toBe(true);
  await chooseSessionAndArtifact();
  expect(start.disabled).toBe(true);
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(start);
  await waitFor(() => expect(webAiApi.execute).toHaveBeenCalledWith("task", {
    workspace_id: "workspace", session_id: "local", artifact_id: "artifact",
    context_revision: 3, approved: true,
  }));
  await waitFor(() => expect(onTask).toHaveBeenCalledWith(running));
  expect(screen.queryByText("Busy / runner")).toBeNull();
  expect(screen.queryByText("Remote / runner")).toBeNull();
});

it("shows the backend receipt state and cancels only its linked execution", async () => {
  const onTask = vi.fn();
  render(<WebAiExecution task={running} workspaceId="workspace" folder="/project" onTask={onTask} />);
  expect(screen.getByRole("status").textContent).toContain("web_ai.states.executing");
  fireEvent.click(screen.getByRole("button", { name: "web_ai.actions.cancel" }));
  await waitFor(() => expect(webAiApi.cancelExecution).toHaveBeenCalledWith("task", "workspace"));
  await waitFor(() => expect(onTask).toHaveBeenCalled());
  expect(webAiApi.execute).not.toHaveBeenCalled();
});

it("does not publish a late execution response after leaving the task", async () => {
  let finish!: (value: WebAiTask) => void;
  vi.mocked(webAiApi.execute).mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
  const onTask = vi.fn();
  const view = render(<WebAiExecution task={task} workspaceId="workspace" folder="/project" onTask={onTask} />);
  await chooseSessionAndArtifact();
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "web_ai.execution_start" }));
  view.unmount();
  await act(async () => { finish(running); });
  expect(onTask).not.toHaveBeenCalled();
});

it("discards a running poll that resolves after scoped cancellation", async () => {
  vi.useFakeTimers();
  let finish!: (value: WebAiTask) => void;
  vi.mocked(webAiApi.execution).mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
  const onTask = vi.fn();
  render(<WebAiExecution task={running} workspaceId="workspace" folder="/project" onTask={onTask} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(webAiApi.execution).toHaveBeenCalledTimes(1);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "web_ai.actions.cancel" })); });
  expect(onTask).toHaveBeenCalledTimes(1);
  expect(onTask.mock.calls[0][0].execution.state).toBe("cancelled");
  await act(async () => { finish(running); });
  expect(onTask).toHaveBeenCalledTimes(1);
});

it("refreshes available sessions without leaving the task", async () => {
  vi.mocked(fetchAgentChatSessions).mockResolvedValueOnce([]);
  render(<WebAiExecution task={task} workspaceId="workspace" folder="/project" onTask={vi.fn()} />);
  await waitFor(() => expect(fetchAgentChatSessions).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole("button", { name: "web_ai.refresh" }));
  await waitFor(() => expect(fetchAgentChatSessions).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByRole("combobox", { name: "web_ai.execution_session" }));
  expect(await screen.findByRole("option", { name: "Ready / runner" })).toBeTruthy();
});

it("offers only artifacts from the current context revision", async () => {
  const withOldArtifact = { ...task, artifacts: [...task.artifacts!, {
    id: "old", name: "stale proposal", context_revision: 2,
  }] };
  render(<WebAiExecution task={withOldArtifact} workspaceId="workspace" folder="/project" onTask={vi.fn()} />);
  fireEvent.click(screen.getByRole("combobox", { name: "web_ai.execution_artifact" }));
  expect(await screen.findByRole("option", { name: "proposal" })).toBeTruthy();
  expect(screen.queryByRole("option", { name: "stale proposal" })).toBeNull();
});

it("shows uncertain dispatch as a failed receipt requiring session inspection", () => {
  const uncertain = { ...running, status: "failed", execution: {
    ...running.execution, state: "uncertain", turn_id: null,
    detail: "Inspect the selected session before retrying.",
  } };
  render(<WebAiExecution task={uncertain} workspaceId="workspace" folder="/project" onTask={vi.fn()} />);
  expect(screen.getByRole("status").textContent).toContain("web_ai.states.failed");
  expect(screen.getByRole("status").textContent).toContain("local");
  expect(screen.getByText("Inspect the selected session before retrying.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "web_ai.actions.cancel" })).toBeNull();
  expect((screen.getByRole("button", { name: "web_ai.execution_start" }) as HTMLButtonElement).disabled).toBe(true);
});

it("reconciles a reserved dispatch even when no turn receipt was linked", async () => {
  vi.useFakeTimers();
  const reserved = { ...running, execution: { ...running.execution, state: "reserved", turn_id: null } };
  const onTask = vi.fn();
  render(<WebAiExecution task={reserved} workspaceId="workspace" folder="/project" onTask={onTask} />);
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(webAiApi.execution).toHaveBeenCalledWith("task", "workspace");
  expect(onTask).toHaveBeenCalledTimes(1);
  expect(webAiApi.execute).not.toHaveBeenCalled();
});
