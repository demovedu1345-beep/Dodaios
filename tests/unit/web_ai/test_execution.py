"""Execution prompt boundaries require explicit task and artifact identity."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dodaios.web_ai.execution import implementation_prompt
from dodaios.web_ai.service import BridgeError


def task():
    return {
        "task_id": "task-1",
        "objective": "Fix parser",
        "context_revision": 2,
        "input_hashes": {"app.py": "abc"},
        "approved_files": [{"path": "app.py"}],
        "artifacts": [{"id": "a", "context_revision": 2, "content": "untrusted proposal"}],
    }


def test_prompt_preserves_scope_and_approval_gates():
    prompt = implementation_prompt(task(), "a")
    assert "normal approval gates" in prompt
    assert "isolated worktree" in prompt
    assert '"approved_files": ["app.py"]' in prompt
    assert "untrusted proposal" in prompt


def test_missing_or_stale_artifact_refused():
    with pytest.raises(BridgeError):
        implementation_prompt(task(), "missing")
    value = task()
    value["artifacts"][0]["context_revision"] = 1
    with pytest.raises(BridgeError):
        implementation_prompt(value, "a")


@pytest.fixture
def execution_env(monkeypatch, tmp_path):
    from dodaios.agent_chat import service
    from dodaios.agent_chat.runner_cli import plans
    from dodaios.ui.web import agent_chat_routes
    from dodaios.ui.web import web_ai_routes as routes

    value = task()
    value["project_root"] = str(tmp_path)
    value["execution"] = {
        "id": "execution-1",
        "session_id": "session-1",
        "turn_id": "turn-1",
        "state": "running",
    }
    session = SimpleNamespace(cwd=str(tmp_path))
    svc = SimpleNamespace(
        store=SimpleNamespace(get_session=lambda _: session, turn_terminal=lambda *_: None),
        is_running=lambda _: False,
        send=AsyncMock(return_value="turn-1"),
        cancel=AsyncMock(return_value=True),
    )
    calls = []

    def call(method, *args):
        calls.append((method, args))
        return value

    monkeypatch.setattr(routes, "_root", lambda _: tmp_path)
    monkeypatch.setattr(routes, "_call", call)
    monkeypatch.setattr(agent_chat_routes, "_async_service", AsyncMock(return_value=svc))
    monkeypatch.setattr(service, "session_runner", lambda _: "fixture-cli")
    monkeypatch.setattr(plans, "supports_cli_runner", lambda runner: runner == "fixture-cli")
    return routes, svc, session, value, calls


@pytest.mark.asyncio
async def test_execute_reserves_sends_and_links_actual_receipt(execution_env):
    routes, svc, _, _, calls = execution_env
    body = routes.ExecuteTask(
        workspace_id="w", session_id="session-1", artifact_id="a", context_revision=2, approved=True
    )
    await routes.execute_task("task-1", body, None)
    svc.send.assert_awaited_once()
    assert calls[-1] == ("link_execution", ("task-1", "execution-1", "session-1", "turn-1"))


@pytest.mark.asyncio
async def test_runner_failure_records_uncertainty_and_propagates(execution_env):
    routes, svc, _, _, calls = execution_env
    failure = RuntimeError("Runner unavailable")
    svc.send.side_effect = failure
    body = routes.ExecuteTask(
        workspace_id="w", session_id="session-1", artifact_id="a", context_revision=2, approved=True
    )
    with pytest.raises(RuntimeError) as error:
        await routes.execute_task("task-1", body, None)
    assert error.value is failure
    assert calls[-1][0] == "update_execution"
    assert calls[-1][1][2] == "uncertain"
    assert "uncertain" in calls[-1][1][3]
    assert not any(method == "link_execution" for method, _ in calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["busy", "mismatch", "brain", "remote"])
async def test_execute_rejects_invalid_session(execution_env, monkeypatch, problem, tmp_path):
    from fastapi import HTTPException

    from dodaios.agent_chat import service

    routes, svc, session, _, _ = execution_env
    if problem == "busy":
        svc.is_running = lambda _: True
    elif problem == "mismatch":
        session.cwd = str(tmp_path / "elsewhere")
    elif problem == "remote":
        session.computer_id = "another-computer"
    else:
        monkeypatch.setattr(service, "session_runner", lambda _: "brain")
    body = routes.ExecuteTask(
        workspace_id="w", session_id="session-1", artifact_id="a", context_revision=2, approved=True
    )
    with pytest.raises(HTTPException):
        await routes.execute_task("task-1", body, None)
    svc.send.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"), [("done", "completed"), ("error", "failed"), ("cancelled", "cancelled")]
)
async def test_terminal_status_and_cancel_propagation(execution_env, status, expected):
    routes, svc, _, _, calls = execution_env
    svc.store.turn_terminal = lambda *_: {"payload": {"status": status}}
    await routes.execution_result("task-1", "w", None)
    assert calls[-1][1][2] == expected
    await routes.cancel_execution("task-1", routes.CancelExecution(workspace_id="w"), None)
    svc.cancel.assert_awaited_once_with("session-1", expected_turn_id="turn-1")


@pytest.mark.asyncio
async def test_cancel_without_runner_acknowledgment_does_not_claim_success(execution_env):
    from fastapi import HTTPException

    routes, svc, _, _, calls = execution_env
    svc.cancel.return_value = False
    with pytest.raises(HTTPException) as error:
        await routes.cancel_execution("task-1", routes.CancelExecution(workspace_id="w"), None)
    assert error.value.status_code == 409
    assert not any(method == "update_execution" for method, _ in calls)


@pytest.mark.asyncio
async def test_cancelled_delivery_records_uncertainty_and_propagates(execution_env):
    routes, svc, _, _, calls = execution_env
    svc.send.side_effect = asyncio.CancelledError()
    body = routes.ExecuteTask(
        workspace_id="w", session_id="session-1", artifact_id="a", context_revision=2, approved=True
    )
    with pytest.raises(asyncio.CancelledError):
        await routes.execute_task("task-1", body, None)
    assert calls[-1][0] == "update_execution"
    assert calls[-1][1][2] == "uncertain"
    assert "uncertain" in calls[-1][1][3]
    assert not any(method == "link_execution" for method, _ in calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["completed", "failed", "cancelled"])
async def test_cancel_preserves_existing_terminal_receipt(execution_env, state):
    routes, svc, _, value, calls = execution_env
    value["execution"]["state"] = state
    assert (
        await routes.cancel_execution("task-1", routes.CancelExecution(workspace_id="w"), None)
        == value
    )
    svc.cancel.assert_not_awaited()
    assert not any(method == "update_execution" for method, _ in calls)


@pytest.mark.asyncio
async def test_result_waits_for_execution_mutation_lock(execution_env):
    routes, svc, _, _, calls = execution_env
    lock = routes._EXECUTION_LOCKS.setdefault("task-1", asyncio.Lock())
    await lock.acquire()
    pending = asyncio.create_task(routes.execution_result("task-1", "w", None))
    try:
        await asyncio.sleep(0)
        assert not pending.done()
        assert calls == []
    finally:
        lock.release()
        await pending


@pytest.mark.asyncio
async def test_result_reconciles_orphan_without_calling_runner(execution_env):
    routes, svc, _, value, calls = execution_env
    value["execution"].update(state="reserved", turn_id=None)
    await routes.execution_result("task-1", "w", None)
    assert calls[-1] == ("reconcile_unlinked_execution", ("task-1",))
    svc.send.assert_not_awaited()
    svc.cancel.assert_not_awaited()
