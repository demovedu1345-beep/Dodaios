import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WebAiExecution } from "./WebAiExecution";
import { webAiApi, type WebAiTask } from "@/lib/webAiApi";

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
afterEach(() => { cleanup(); vi.clearAllMocks(); });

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
