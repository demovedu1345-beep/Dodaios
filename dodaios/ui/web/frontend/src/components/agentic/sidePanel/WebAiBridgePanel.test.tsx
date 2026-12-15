import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/i18n/locales/web_ai/en.json";
import de from "@/i18n/locales/web_ai/de.json";
import es from "@/i18n/locales/web_ai/es.json";
import pt from "@/i18n/locales/web_ai/pt.json";
import zh from "@/i18n/locales/web_ai/zh.json";
import { WebAiBridgePanel } from "./WebAiBridgePanel";
import { webAiApi, type WebAiTask } from "@/lib/webAiApi";
import { openExternalUrl } from "@/lib/openExternal";

const fixture = vi.hoisted(() => ({ workspace: { id: "workspace-a", name: "Example", path: "/project" } as { id: string; name: string; path: string } | null }));
vi.mock("@/store/ideChat", () => ({ usePanelWorkspace: () => fixture.workspace }));
vi.mock("@/lib/openExternal", () => ({ openExternalUrl: vi.fn().mockResolvedValue(true) }));
vi.mock("@/lib/agentChatApi", () => ({ fetchAgentChatSessions: vi.fn().mockResolvedValue([]) }));
vi.mock("@/lib/webAiApi", async (original) => ({
  ...await original<typeof import("@/lib/webAiApi")>(),
  webAiApi: { providers: vi.fn(), tasks: vi.fn(), task: vi.fn(), create: vi.fn(), prepare: vi.fn(), review: vi.fn(), import: vi.fn(), state: vi.fn(), verify: vi.fn() },
}));
vi.mock("@/i18n", async (original) => {
  const actual = await original<typeof import("@/i18n")>();
  const lookup = (key: string): string => {
    const value = key.split(".").reduce<unknown>((node, part) => node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined, en);
    return typeof value === "string" ? value : key;
  };
  return { ...actual, useLocaleChunk: () => true, useT: () => lookup };
});

const task: WebAiTask = {
  task_id: "task-a", provider: "chatgpt_web", objective: "Build a calculator", status: "manual_handoff_ready", context_revision: 2,
  prompt: "Approved context only\nsource/main.ts\nsha256: fixture", artifacts: [], usage: { reported: null, imports: 0 },
};

beforeEach(() => {
  fixture.workspace = { id: "workspace-a", name: "Example", path: "/project" };
  vi.mocked(webAiApi.providers).mockResolvedValue({ providers: [
    { id: "chatgpt_web", name: "ChatGPT Web" }, { id: "gemini_web", name: "Gemini Web" }, { id: "local:example", label: "Local runner", kind: "local" },
  ] });
  vi.mocked(webAiApi.tasks).mockResolvedValue({ tasks: [] });
  vi.mocked(webAiApi.create).mockResolvedValue(task);
  vi.mocked(webAiApi.task).mockResolvedValue(task);
  vi.mocked(webAiApi.prepare).mockResolvedValue({ ...task, context_revision: 3 });
  vi.mocked(webAiApi.review).mockResolvedValue({ prompt: "Review-only handoff", execution_started: false });
  vi.mocked(webAiApi.state).mockImplementation(async (_id, action) => ({ ...task, status: action === "handoff" ? "awaiting_submission" : "awaiting_result" }));
  vi.mocked(webAiApi.import).mockResolvedValue({ ...task, status: "review_required", artifacts: [{ content: "<script>throw 'unsafe'</script>", quarantined: true }] });
  vi.mocked(webAiApi.verify).mockResolvedValue({ ...task, verification_results: [{ check: "context", ok: true }] });
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

async function prepare() {
  render(<WebAiBridgePanel />);
  await screen.findByText("ChatGPT Web");
  fireEvent.change(screen.getByLabelText(en.web_ai.objective), { target: { value: task.objective } });
  fireEvent.change(screen.getByLabelText(en.web_ai.approved_files), { target: { value: "source/main.ts\nsource/math.ts" } });
  fireEvent.click(screen.getByRole("button", { name: en.web_ai.prepare }));
  await screen.findByRole("button", { name: en.web_ai.copy });
}

describe("supervised website bridge", () => {
  it("blocks generic mutation of an uncertain dispatch while preserving its recovery detail", async () => {
    vi.mocked(webAiApi.create).mockResolvedValueOnce({ ...task, status: "failed", execution: {
      state: "uncertain", session_id: "selected-session", turn_id: null,
      detail: "Inspect the selected session before retrying.",
    } });
    await prepare();
    expect(await screen.findByText("Inspect the selected session before retrying.")).toBeTruthy();
    fireEvent.change(screen.getByLabelText(en.web_ai.response), { target: { value: "Another proposal" } });
    for (const label of [en.web_ai.refresh_context, en.web_ai.import, en.web_ai.verify, en.web_ai.open, en.web_ai.artifact]) {
      expect((screen.getByRole("button", { name: label }) as HTMLButtonElement).disabled).toBe(true);
    }
    expect(screen.queryByRole("button", { name: en.web_ai.actions.retry })).toBeNull();
    expect(screen.queryByRole("button", { name: en.web_ai.actions.cancel })).toBeNull();
    expect(webAiApi.state).not.toHaveBeenCalled();
    expect(webAiApi.import).not.toHaveBeenCalled();
  });

  it("opens a saved task through the themed history picker", async () => {
    vi.mocked(webAiApi.tasks).mockResolvedValueOnce({ tasks: [task] });
    render(<WebAiBridgePanel />);
    const picker = await screen.findByRole("combobox", { name: en.web_ai.history });
    await waitFor(() => expect(picker.hasAttribute("disabled")).toBe(false));
    fireEvent.click(picker);
    fireEvent.click(await screen.findByRole("option", { name: /Build a calculator/ }));
    await waitFor(() => expect(webAiApi.task).toHaveBeenCalledWith("task-a"));
    await waitFor(() => {
      expect((screen.getByLabelText(en.web_ai.context_preview) as HTMLTextAreaElement).value).toBe(task.prompt);
    });
    expect(webAiApi.create).not.toHaveBeenCalled();
  });
  it("prepares explicit paths, copies exact context, opens a fixed website and requires manual response import", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    await prepare();
    expect(webAiApi.create).toHaveBeenCalledWith({ workspace_id: "workspace-a", provider: "chatgpt_web", objective: task.objective, expected_output: "", approved_files: ["source/main.ts", "source/math.ts"] });
    fireEvent.click(screen.getByRole("button", { name: en.web_ai.copy }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(task.prompt));
    await waitFor(() => expect(screen.getByRole("button", { name: en.web_ai.open }).hasAttribute("disabled")).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: en.web_ai.open }));
    await waitFor(() => expect(openExternalUrl).toHaveBeenCalledExactlyOnceWith("https://chatgpt.com/"));
    expect(webAiApi.import).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole("button", { name: en.web_ai.import }).hasAttribute("disabled")).toBe(true));
    fireEvent.change(screen.getByLabelText(en.web_ai.response), { target: { value: "Manual response" } });
    fireEvent.click(screen.getByRole("button", { name: en.web_ai.import }));
    await waitFor(() => expect(webAiApi.import).toHaveBeenCalledWith("task-a", { text: "Manual response", context_revision: 2, kind: "response" }));
    await screen.findByText(en.web_ai.imported);
    expect(document.querySelector("script")).toBeNull();
    expect(screen.getByText(/quarantined/, { selector: "pre" }).textContent).toContain("<script>");
  });

  it("clears context when switching workspaces and never submits a local provider as a website", async () => {
    const { rerender } = render(<WebAiBridgePanel />);
    await screen.findByText("ChatGPT Web");
    const local = screen.getByText("Local runner").closest("button");
    expect(local?.disabled).toBe(true);
    fixture.workspace = null;
    rerender(<WebAiBridgePanel />);
    expect(screen.getByText(en.web_ai.choose_workspace)).toBeTruthy();
    expect(screen.queryByLabelText(en.web_ai.context_preview)).toBeNull();
    expect(webAiApi.create).not.toHaveBeenCalled();
  });

  it("reports browser failure without claiming a submitted or authenticated task", async () => {
    vi.mocked(openExternalUrl).mockResolvedValueOnce(false);
    await prepare();
    fireEvent.click(screen.getByRole("button", { name: en.web_ai.open }));
    await screen.findByText(en.web_ai.browser_failed);
    expect(webAiApi.state).not.toHaveBeenCalled();
    expect(screen.getByText(en.web_ai.auth_unknown)).toBeTruthy();
  });

  it("passes acceptance criteria into the prepared task", async () => {
    render(<WebAiBridgePanel />);
    await screen.findByText("ChatGPT Web");
    fireEvent.change(screen.getByLabelText(en.web_ai.objective), { target: { value: task.objective } });
    fireEvent.change(screen.getByLabelText(en.web_ai.expected_output), { target: { value: "Keyboard accessible with tests" } });
    fireEvent.click(screen.getByRole("button", { name: en.web_ai.prepare }));
    await waitFor(() => expect(webAiApi.create).toHaveBeenCalledWith(expect.objectContaining({ expected_output: "Keyboard accessible with tests" })));
  });

  it("rejects invalid UTF-8 artifacts before import", async () => {
    await prepare();
    const file = new File([new Uint8Array([0xff])], "response.txt");
    Object.defineProperty(file, "arrayBuffer", { value: async () => new Uint8Array([0xff]).buffer });
    fireEvent.change(screen.getByLabelText(en.web_ai.artifact, { selector: "input" }), { target: { files: [file] } });
    await screen.findByRole("alert");
    expect(screen.getByRole("alert").textContent).toBe(en.web_ai.file_refused);
    expect(webAiApi.import).not.toHaveBeenCalled();
  });

  it("enforces the UTF-8 byte limit for pasted multibyte responses", async () => {
    await prepare();
    fireEvent.change(screen.getByLabelText(en.web_ai.response), { target: { value: "漢".repeat(100000) } });
    fireEvent.click(screen.getByRole("button", { name: en.web_ai.import }));
    await screen.findByRole("alert");
    expect(webAiApi.import).not.toHaveBeenCalled();
  });

  it("ships matching translation keys and placeholders in every supported locale", () => {
    const flatten = (value: object): string[] => Object.entries(value).flatMap(([key, nested]) => typeof nested === "object" ? flatten(nested).map((entry) => `${key}.${entry}`) : [`${key}:${[...String(nested).matchAll(/\{[^}]+\}/g)].map((entry) => entry[0]).sort().join(",")}`]).sort();
    for (const locale of [de, es, pt, zh]) expect(flatten(locale)).toEqual(flatten(en));
  });
});
