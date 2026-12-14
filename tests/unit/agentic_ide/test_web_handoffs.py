"""The shared Workspace seam prepares local handoffs without launching runners."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from dodaios.agentic_ide import web_handoffs
from dodaios.agentic_ide.orchestration import WorkspaceOrchestrator
from dodaios.brain.delegate_tool import DelegateTool, parse_target
from dodaios.brain.workspace_tool import WorkspaceOrchestrationTool
from dodaios.core.protocols import ExecutionContext
from dodaios.live.state import LiveLedger
from dodaios.web_ai.service import BridgeStore


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text("print('approved fixture')", encoding="utf-8")
    workspace = SimpleNamespace(id="workspace-one", folder=str(project))
    other = SimpleNamespace(id="workspace-two", folder=str(tmp_path))
    registry = SimpleNamespace(get=lambda key: {workspace.id: workspace, other.id: other}.get(key))
    store = BridgeStore(tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(web_handoffs, "handoff_store", lambda: store)
    return SimpleNamespace(project=project, registry=registry, store=store)


def arguments(**extra):
    return {
        "action": "web_prepare",
        "workspace_id": "workspace-one",
        "web_provider": "chatgpt_web",
        "prompt": "Review a calculator design",
        **extra,
    }


def test_handoff_creation_and_reads_share_persisted_ui_store(rig):
    result = web_handoffs.run_handoff(rig.registry, arguments())
    assert result["success"] is True
    assert result["execution_started"] is False
    assert result["requires_user"] is True
    task = result["task"]
    assert task["approved_files"] == []
    assert "approved fixture" not in task["prompt"]
    assert rig.store.get_task(task["task_id"]) == task
    repeated = web_handoffs.run_handoff(rig.registry, arguments())
    assert repeated["task"]["task_id"] == task["task_id"]
    listed = web_handoffs.run_handoff(rig.registry, arguments(action="web_tasks"))
    assert len(listed["tasks"]) == 1
    read = web_handoffs.run_handoff(
        rig.registry, arguments(action="web_task", web_task_id=task["task_id"])
    )
    assert read["task"]["task_id"] == task["task_id"]


def test_source_selection_requires_explicit_user_approval_before_reading(rig):
    denied = web_handoffs.run_handoff(rig.registry, arguments(approved_files=["main.py"]))
    assert denied["status"] == "approval_required"
    assert denied["success"] is False
    assert rig.store.list_tasks() == []
    accepted = web_handoffs.run_handoff(
        rig.registry, arguments(approved_files=["main.py"], _web_ai_files_approved=True)
    )
    assert "approved fixture" in accepted["task"]["prompt"]


@pytest.mark.parametrize("files", [["../outside.py"], "main.py", [42]])
def test_invalid_source_selection_never_creates_task(rig, files):
    result = web_handoffs.run_handoff(
        rig.registry, arguments(approved_files=files, _web_ai_files_approved=True)
    )
    assert result["success"] is False
    assert rig.store.list_tasks() == []


def test_unknown_workspace_and_cross_project_task_are_refused(rig):
    refused = web_handoffs.run_handoff(rig.registry, arguments(workspace_id="missing"))
    assert refused["success"] is False
    task = web_handoffs.run_handoff(rig.registry, arguments())["task"]
    result = web_handoffs.run_handoff(
        rig.registry,
        arguments(action="web_task", workspace_id="workspace-two", web_task_id=task["task_id"]),
    )
    assert result["success"] is False
    assert "task" not in result


def test_orchestrator_handoff_never_initializes_coding_services(rig, tmp_path: Path):
    class NoRunners:
        def service(self):
            raise AssertionError("Handoffs must not initialize coding services")

        async def run(self, args):
            raise AssertionError("Handoffs must not launch a runner")

    ledger = LiveLedger(tmp_path / "ledger.sqlite3")
    try:
        orchestrator = WorkspaceOrchestrator(rig.registry, NoRunners(), ledger, threads=NoRunners())
        result = asyncio.run(orchestrator.run(arguments()))
        assert result["success"] is True
        assert result["execution_started"] is False
    finally:
        ledger.close()


@pytest.mark.parametrize("approval,success", [(None, False), ("auto", False), ("user", True)])
def test_shared_tool_carries_host_owned_file_approval(rig, approval, success):
    class Gateway:
        async def run(self, args, *, trace_id=""):
            return web_handoffs.run_handoff(rig.registry, args)

    tool = WorkspaceOrchestrationTool(Gateway())
    args = arguments(approved_files=["main.py"], _web_ai_files_approved=True)
    assert tool.risk_tier_for_args(args) == "ask"
    assert tool.risk_tier_for_args(arguments(action="web_tasks")) == "safe"
    ctx = ExecutionContext(uuid4(), "Prepare a review", {}, None, approved_by=approval)
    result = asyncio.run(tool.execute(args, ctx))
    assert result.success is success
    assert len(rig.store.list_tasks()) == int(success)


@pytest.mark.parametrize("approval,success", [(None, False), ("user", True)])
def test_delegate_handoff_preserves_file_approval_and_never_starts_coding(rig, approval, success):
    class Gateway:
        async def run(self, args, *, trace_id=""):
            assert args["action"] == "web_prepare"
            return web_handoffs.run_handoff(rig.registry, args)

    workspace = WorkspaceOrchestrationTool(Gateway())
    delegate = DelegateTool(lambda: {workspace.name: workspace})
    args = {
        "target": "web_ai:gemini_web",
        "task": "Review a calculator design",
        "completion_criteria": "Provide findings",
        "options": {"workspace_id": "workspace-one", "approved_files": ["main.py"]},
    }
    assert parse_target(args["target"]) == ("web_ai", "gemini_web")
    assert isinstance(parse_target("web_ai:unsupported"), str)
    assert delegate.risk_tier_for_args(args) == "ask"
    ctx = ExecutionContext(uuid4(), "Review this design", {}, None, approved_by=approval)
    result = asyncio.run(delegate.execute(args, ctx))
    assert result.success is success
    assert result.output["job_id"] is None
    assert result.output["state"] == ("manual_handoff_ready" if success else "approval_required")
    if success:
        assert result.output["detail"]["execution_started"] is False
        assert result.output["detail"]["task"]["expected_output"] == "Provide findings"
