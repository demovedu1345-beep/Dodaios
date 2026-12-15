"""Supervised website handoffs, scoped to an existing Workspace.

No handler submits to a website, extracts a browser response, applies a patch,
or starts a paid agent. Imports are proposals awaiting local review.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import Response

if TYPE_CHECKING:
    from dodaios.web_ai.service import BridgeStore

BODY_TIMEOUT_SECONDS = 15


class BoundedRoute(APIRoute):
    """Bound streamed bodies before JSON parsing, including chunked requests."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            chunks: list[bytes] = []
            size = 0
            try:
                async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > 1_048_576:
                            raise HTTPException(413, "Request exceeds the one MiB handoff limit.")
                        chunks.append(chunk)
            except TimeoutError as exc:
                raise HTTPException(408, "Request body timed out. Retry the handoff.") from exc
            request._body = b"".join(chunks)  # noqa: SLF001 - Starlette body cache
            response = await handler(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return bounded


router = APIRouter(prefix="/api/web-ai", tags=["web-ai"], route_class=BoundedRoute)


class ExecuteTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    artifact_id: str = Field(min_length=1, max_length=128)
    context_revision: int = Field(ge=1)
    approved: Literal[True]


_EXECUTION_LOCKS: dict[str, asyncio.Lock] = {}


def _execution_scope(task: dict[str, Any], root: Path) -> None:
    if Path(task["project_root"]).resolve() != root.resolve():
        raise HTTPException(403, "Select the task's original Workspace.")


@router.post("/tasks/{task_id}/execute", openapi_extra={"x-jarvis-dangerous": True})
async def execute_task(task_id: str, body: ExecuteTask, request: Request) -> dict[str, Any]:
    async with _EXECUTION_LOCKS.setdefault(task_id, asyncio.Lock()):
        return await _execute_task(task_id, body, request)


async def _execute_task(task_id: str, body: ExecuteTask, request: Request) -> dict[str, Any]:
    from dodaios.agent_chat.runner_cli.plans import supports_cli_runner
    from dodaios.agent_chat.service import session_runner
    from dodaios.ui.web import agent_chat_routes
    from dodaios.web_ai.execution import implementation_prompt

    root = _root(body.workspace_id)
    task = await asyncio.to_thread(_call, "get_task", task_id)
    _execution_scope(task, root)
    svc = await agent_chat_routes._async_service(request)
    session = await asyncio.to_thread(svc.store.get_session, body.session_id)
    session_root = await asyncio.to_thread(Path(session.cwd).resolve) if session else None
    if (
        session is None
        or getattr(session, "computer_id", None)
        or session_root != await asyncio.to_thread(root.resolve)
    ):
        raise HTTPException(422, "Choose a coding session in the task's Workspace.")
    runner = session_runner(session)
    if not supports_cli_runner(runner):
        raise HTTPException(
            422, "Choose a supported local coding runner; API fallback is disabled."
        )
    if svc.is_running(body.session_id):
        raise HTTPException(409, "Wait for the selected session to finish before executing.")
    from dodaios.web_ai.service import BridgeError

    try:
        prompt = implementation_prompt(task, body.artifact_id)
    except BridgeError as exc:
        raise HTTPException(422, str(exc)) from exc
    reserved = await asyncio.to_thread(
        _call,
        "reserve_execution",
        task_id,
        body.context_revision,
        body.artifact_id,
        runner,
        body.session_id,
    )
    execution_id = reserved["execution"]["id"]
    try:
        turn_id = await svc.send(body.session_id, prompt)
    except asyncio.CancelledError:
        await asyncio.shield(
            asyncio.to_thread(
                _call,
                "update_execution",
                task_id,
                execution_id,
                "uncertain",
                "Delivery was interrupted and is uncertain. "
                "Inspect the coding session before retrying.",
            )
        )
        raise
    except Exception:  # broad-except: runner boundary; persist uncertain delivery and re-raise.
        await asyncio.to_thread(
            _call,
            "update_execution",
            task_id,
            execution_id,
            "uncertain",
            "Delivery failed or is uncertain. Inspect the coding session before retrying.",
        )
        raise
    return await asyncio.to_thread(
        _call, "link_execution", task_id, execution_id, body.session_id, turn_id
    )


class CancelExecution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: str = Field(min_length=1, max_length=128)


@router.post("/tasks/{task_id}/execution/cancel", openapi_extra={"x-jarvis-dangerous": True})
async def cancel_execution(task_id: str, body: CancelExecution, request: Request) -> dict[str, Any]:
    from dodaios.ui.web import agent_chat_routes

    async with _EXECUTION_LOCKS.setdefault(task_id, asyncio.Lock()):
        task = await asyncio.to_thread(_call, "get_task", task_id)
        _execution_scope(task, _root(body.workspace_id))
        execution = task.get("execution") or {}
        if execution.get("state") in {"completed", "failed", "cancelled"}:
            return task
        if not execution.get("session_id") or not execution.get("turn_id"):
            raise HTTPException(409, "No linked execution can be interrupted; inspect its session.")
        svc = await agent_chat_routes._async_service(request)
        cancelled = await svc.cancel(execution["session_id"], expected_turn_id=execution["turn_id"])
        if not cancelled:
            raise HTTPException(409, "The linked turn changed or finished; refresh its result.")
        return await asyncio.to_thread(
            _call,
            "update_execution",
            task_id,
            execution["id"],
            "cancelled",
            "Cancellation sent to the linked agent turn.",
        )


@router.get("/tasks/{task_id}/execution", openapi_extra={"x-jarvis-readonly": True})
async def execution_result(task_id: str, workspace_id: str, request: Request) -> dict[str, Any]:
    async with _EXECUTION_LOCKS.setdefault(task_id, asyncio.Lock()):
        return await _execution_result(task_id, workspace_id, request)


async def _execution_result(task_id: str, workspace_id: str, request: Request) -> dict[str, Any]:
    from dodaios.ui.web import agent_chat_routes

    task = await asyncio.to_thread(_call, "get_task", task_id)
    _execution_scope(task, _root(workspace_id))
    execution = task.get("execution") or {}
    if not execution.get("session_id") or not execution.get("turn_id"):
        return await asyncio.to_thread(_call, "reconcile_unlinked_execution", task_id)
    svc = await agent_chat_routes._async_service(request)
    terminal = await asyncio.to_thread(
        svc.store.turn_terminal, execution["session_id"], execution["turn_id"]
    )
    if terminal is not None and execution.get("state") not in {"completed", "failed", "cancelled"}:
        status = terminal.get("payload", {}).get("status")
        state = (
            "completed" if status == "done" else "cancelled" if status == "cancelled" else "failed"
        )
        return await asyncio.to_thread(
            _call,
            "update_execution",
            task_id,
            execution["id"],
            state,
            "Observed linked agent turn completion; test success is not implied.",
        )
    return task


def bridge_store() -> BridgeStore:
    """Opening storage is deferred until a person uses this feature."""
    from dodaios.core.config import DATA_DIR
    from dodaios.web_ai.service import BridgeStore

    return BridgeStore(DATA_DIR / "web-ai.sqlite3")


def _root(workspace_id: str) -> Path:
    from dodaios.agentic_ide.session import get_registry

    workspace = get_registry().get(workspace_id)
    if workspace is None:
        raise HTTPException(404, "Open the task's Workspace to continue.")
    return Path(workspace.folder)


def _call(method: str, *args: Any, **kwargs: Any) -> Any:
    from dodaios.web_ai.service import BridgeError

    try:
        return getattr(bridge_store(), method)(*args, **kwargs)
    except BridgeError as exc:
        raise HTTPException(422, str(exc)) from exc


class CreateTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: str = Field(min_length=1, max_length=128)
    provider: Literal["chatgpt_web", "gemini_web"]
    objective: str = Field(min_length=1, max_length=16_000)
    approved_files: list[str] = Field(default_factory=list, max_length=30)
    expected_output: str = Field(default="", max_length=4000)
    parent_task_id: str | None = Field(default=None, max_length=128)
    max_imports: int = Field(default=3, ge=1, le=5, strict=True)


class ImportResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=262_144)
    kind: Literal["response", "artifact", "proposed_patch"] = "response"
    name: str = Field(default="response.txt", min_length=1, max_length=128)
    context_revision: int = Field(ge=1)


class TaskAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["handoff", "await_result", "pause", "resume", "cancel", "retry"]


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capability: Literal["prepare_prompt", "import_text"] = "prepare_prompt"


@router.post("/tasks/{task_id}/route")
def route_task(task_id: str, body: RouteRequest) -> dict[str, Any]:
    from dodaios.web_ai.routing import select_route
    from dodaios.web_ai.service import provider_specs

    current = _call("get_task", task_id)
    rows = provider_specs()
    # Preparing a manual handoff is local functionality; this flag does not
    # assert that a browser is authenticated or a provider accepted the task.
    for row in rows:
        row["available"] = True
    active = [
        {
            **row,
            "project_id": row["project_root"],
            "provider_id": row["provider"],
            "mode": "supervised",
        }
        for row in _call("list_tasks")
        if row["task_id"] != task_id
        and row["status"]
        in {
            "awaiting_submission",
            "awaiting_result",
            "executing",
            "testing",
        }
    ]
    return select_route(
        rows,
        body.capability,
        approved_files=current["approved_files"],
        in_flight=active,
        project_id=current["project_root"],
        preferred_provider=current["provider"],
        cancelled=current["status"] == "cancelled",
    )


@router.get("/tasks/{task_id}/review", openapi_extra={"x-jarvis-readonly": True})
def review(task_id: str) -> dict[str, Any]:
    from dodaios.web_ai.routing import review_prompt

    current = _call("get_task", task_id)
    if not current["artifacts"]:
        raise HTTPException(409, "Import a result before requesting a local review.")
    try:
        prompt = review_prompt(current)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"prompt": prompt, "execution_started": False}


@router.get("/providers", openapi_extra={"x-jarvis-readonly": True})
async def providers() -> dict[str, Any]:
    from dodaios.web_ai.service import provider_specs
    from dodaios.workspace.agents import coding_agent_names, detect_agents

    rows = list(provider_specs())
    coding = set(coding_agent_names())
    for agent in await detect_agents():
        if agent.name in coding:
            rows.append(
                {
                    "id": f"local:{agent.name}",
                    "label": agent.display_name,
                    "available": agent.installed,
                    "version": agent.version,
                    "verified_capabilities": [],
                    "kind": "local",
                    "status": "installed" if agent.installed else "disconnected",
                    "autonomous": False,
                    "execution": "existing_workspace_runner",
                }
            )
    return {"providers": rows, "max_concurrency": 5, "paid_fallback": False}


@router.get("/tasks", openapi_extra={"x-jarvis-readonly": True})
def tasks(workspace_id: str) -> dict[str, Any]:
    return {"tasks": _call("list_tasks", project_root=_root(workspace_id))}


@router.post("/tasks")
def create_task(body: CreateTask) -> dict[str, Any]:
    return _call(
        "create_task",
        project_root=_root(body.workspace_id),
        provider=body.provider,
        objective=body.objective,
        approved_files=body.approved_files,
        expected_output=body.expected_output,
        parent_task_id=body.parent_task_id,
        max_imports=body.max_imports,
    )


@router.get("/tasks/{task_id}", openapi_extra={"x-jarvis-readonly": True})
def task(task_id: str) -> dict[str, Any]:
    return _call("get_task", task_id)


@router.post("/tasks/{task_id}/prepare")
def prepare(task_id: str) -> dict[str, Any]:
    return _call("prepare", task_id)


@router.post("/tasks/{task_id}/import")
def import_result(task_id: str, body: ImportResult) -> dict[str, Any]:
    result = _call(
        "import_result",
        task_id,
        body.text,
        kind=body.kind,
        name=body.name,
        context_revision=body.context_revision,
    )
    # Deterministic post-import processing resumes automatically; applying the
    # untrusted proposal still requires the person's existing review workflow.
    checked = _call("verify", task_id)
    if result.get("duplicate_import"):
        checked["duplicate_import"] = True
    return checked


@router.post("/tasks/{task_id}/state")
def state(task_id: str, body: TaskAction) -> dict[str, Any]:
    return _call("transition", task_id, body.action)


@router.post("/tasks/{task_id}/verify")
def verify(task_id: str) -> dict[str, Any]:
    return _call("verify", task_id)


@router.get("/tasks/{task_id}/audit", openapi_extra={"x-jarvis-readonly": True})
def audit(task_id: str) -> dict[str, Any]:
    return {"events": _call("audit", task_id)}


class GrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allow_submit: bool = False
    ttl_seconds: int = Field(default=3600, ge=60, le=86_400)


@router.post("/tasks/{task_id}/grants", openapi_extra={"x-jarvis-dangerous": True})
def issue_grant(task_id: str, body: GrantRequest) -> dict[str, Any]:
    from dodaios.web_ai.mcp import default_grants

    _call("get_task", task_id)
    return default_grants().issue(task_id, **body.model_dump())


@router.get("/tasks/{task_id}/grants", openapi_extra={"x-jarvis-readonly": True})
def grants(task_id: str) -> dict[str, Any]:
    from dodaios.web_ai.mcp import default_grants

    _call("get_task", task_id)
    return {"grants": default_grants().list_grants(task_id)}


@router.delete("/grants/{token_id}")
def revoke_grant(token_id: str) -> dict[str, bool]:
    from dodaios.web_ai.mcp import default_grants

    return {"revoked": default_grants().revoke(token_id)}
