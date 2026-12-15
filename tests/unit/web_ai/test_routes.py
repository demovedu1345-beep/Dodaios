"""Real HTTP handoffs use durable storage and stay behind the surface boundary."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dodaios.ui.web import web_ai_routes
from dodaios.ui.web.mcp_server_routes import McpSurface
from dodaios.ui.web.surface_security import SurfaceSecurity
from dodaios.web_ai.mcp import GrantStore, build_mcp_app
from dodaios.web_ai.service import BridgeStore

pytestmark = pytest.mark.no_auto_web_auth
BASE = "http://127.0.0.1:47821"
UI_TOKEN = "fixture-ui-session"  # noqa: S105 - synthetic session credential


@pytest.fixture
def fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text("print('fixture')\n", encoding="utf-8")
    store = BridgeStore(tmp_path / "tasks.db")
    grants = GrantStore(tmp_path / "grants.db")
    monkeypatch.setattr(web_ai_routes, "bridge_store", lambda: store)
    monkeypatch.setattr(web_ai_routes, "_root", lambda workspace_id: project)
    from dodaios.web_ai import mcp

    monkeypatch.setattr(mcp, "default_grants", lambda: grants)
    app = FastAPI()
    app.include_router(web_ai_routes.router)
    app.mount(
        "/api/web-ai/mcp",
        build_mcp_app(lambda: store, lambda: grants, surface_factory=McpSurface),
    )
    secured = SurfaceSecurity(
        app,
        control_key_validator=lambda _token: False,
        session_validator=lambda token: token == UI_TOKEN,
    )
    client = TestClient(secured, base_url=BASE, client=("127.0.0.1", 50001))
    headers = {"Authorization": f"Bearer {UI_TOKEN}", "Origin": BASE}
    return SimpleNamespace(
        client=client, headers=headers, store=store, grants=grants, project=project
    )


def create(fixture):
    response = fixture.client.post(
        "/api/web-ai/tasks",
        headers=fixture.headers,
        json={
            "workspace_id": "fixture",
            "provider": "chatgpt_web",
            "objective": "Explain the approved file",
            "approved_files": ["main.py"],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_approved_proposal_links_a_runner_turn_and_persists_its_result(fixture, monkeypatch):
    """Exercise real HTTP/storage; the runner is a non-billing local fake."""
    from unittest.mock import AsyncMock

    from dodaios.agent_chat import service
    from dodaios.agent_chat.runner_cli import plans
    from dodaios.ui.web import agent_chat_routes

    terminal = []
    svc = SimpleNamespace(
        store=SimpleNamespace(
            get_session=lambda _: SimpleNamespace(cwd=str(fixture.project)),
            turn_terminal=lambda *_: terminal[0] if terminal else None,
        ),
        is_running=lambda _: False,
        send=AsyncMock(return_value="fixture-turn"),
    )
    monkeypatch.setattr(agent_chat_routes, "_async_service", AsyncMock(return_value=svc))
    monkeypatch.setattr(service, "session_runner", lambda _: "fixture-runner")
    monkeypatch.setattr(plans, "supports_cli_runner", lambda value: value == "fixture-runner")
    with fixture.client:
        created = create(fixture)
        task_id = created["task_id"]
        imported = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/import", headers=fixture.headers,
            json={"text": "Synthetic reviewed proposal", "context_revision": 1},
        )
        assert imported.status_code == 200, imported.text
        body = {
            "workspace_id": "fixture", "session_id": "fixture-session",
            "artifact_id": imported.json()["artifacts"][0]["id"],
            "context_revision": 1, "approved": False,
        }
        refused = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/execute", headers=fixture.headers, json=body,
        )
        assert refused.status_code == 422
        svc.send.assert_not_awaited()
        body["approved"] = True
        started = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/execute", headers=fixture.headers, json=body,
        )
        assert started.status_code == 200, started.text
        assert started.json()["execution"]["state"] == "running"
        svc.send.assert_awaited_once()
        assert "Synthetic reviewed proposal" in svc.send.await_args.args[1]
        terminal.append({"payload": {"status": "done"}})
        result = fixture.client.get(
            f"/api/web-ai/tasks/{task_id}/execution?workspace_id=fixture",
            headers=fixture.headers,
        )
        assert result.status_code == 200, result.text
        receipt = BridgeStore(fixture.store.path).get_task(task_id)
        assert receipt["execution"]["state"] == "completed"
        assert receipt["execution"]["turn_id"] == "fixture-turn"
        assert "test success is not implied" in receipt["execution"]["detail"]
        assert (fixture.project / "main.py").read_text() == "print('fixture')\n"


def test_http_handoff_import_and_restart_are_real_persistence(fixture) -> None:
    with fixture.client:
        task = create(fixture)
        task_id = task["task_id"]
        assert task["status"] == "manual_handoff_ready"
        assert "print('fixture')" in task["prompt"]
        assert create(fixture)["task_id"] == task_id
        for action in ("handoff", "await_result"):
            assert (
                fixture.client.post(
                    f"/api/web-ai/tasks/{task_id}/state",
                    headers=fixture.headers,
                    json={"action": action},
                ).status_code
                == 200
            )
        proposal = {"text": "Use a responsive layout.", "context_revision": 1}
        result = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/import", headers=fixture.headers, json=proposal
        )
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["status"] == "review_required"
        assert body["artifacts"][0]["quarantined"]
        assert body["verification_results"][0]["code_tests_run"] is False
        again = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/import", headers=fixture.headers, json=proposal
        )
        assert again.json()["duplicate_import"]
        recovered = BridgeStore(fixture.store.path).get_task(task_id)
        assert len(recovered["artifacts"]) == 1


def test_two_provider_review_chain_keeps_results_scoped_and_unexecuted(fixture) -> None:
    """Exercise the local pipeline with explicitly synthetic website responses."""
    with fixture.client:
        first = create(fixture)
        first_id = first["task_id"]
        assert fixture.client.post(
            f"/api/web-ai/tasks/{first_id}/state",
            headers=fixture.headers,
            json={"action": "handoff"},
        ).status_code == 200
        imported = fixture.client.post(
            f"/api/web-ai/tasks/{first_id}/import",
            headers=fixture.headers,
            json={"text": "Synthetic fixture: add keyboard support.", "context_revision": 1},
        ).json()
        assert imported["status"] == "review_required"
        second = fixture.client.post(
            "/api/web-ai/tasks",
            headers=fixture.headers,
            json={
                "workspace_id": "fixture",
                "provider": "gemini_web",
                "objective": "Independently review keyboard accessibility",
                "approved_files": ["main.py"],
                "parent_task_id": first_id,
            },
        ).json()
        second_id = second["task_id"]
        assert second["parent_task_id"] == first_id
        assert fixture.client.post(
            f"/api/web-ai/tasks/{second_id}/state",
            headers=fixture.headers,
            json={"action": "handoff"},
        ).status_code == 200
        checked = fixture.client.post(
            f"/api/web-ai/tasks/{second_id}/import",
            headers=fixture.headers,
            json={"text": "Synthetic review: verify focus order.", "context_revision": 1},
        ).json()
        assert checked["verification_results"][0]["passed"] is True
        assert checked["verification_results"][0]["code_tests_run"] is False
        review = fixture.client.get(
            f"/api/web-ai/tasks/{second_id}/review", headers=fixture.headers
        ).json()
        assert "verify focus order" in review["prompt"]
        assert review["execution_started"] is False
        restarted = BridgeStore(fixture.store.path)
        assert restarted.get_task(first_id)["artifacts"][0]["quarantined"] is True
        assert restarted.get_task(second_id)["artifacts"][0]["quarantined"] is True
        assert (fixture.project / "main.py").read_text(encoding="utf-8") == "print('fixture')\n"


def test_bad_or_oversized_input_never_enters_the_store(fixture) -> None:
    with fixture.client:
        response = fixture.client.post(
            "/api/web-ai/tasks",
            headers=fixture.headers,
            json={
                "workspace_id": "fixture",
                "provider": "chatgpt_web",
                "objective": "Review",
                "approved_files": ["../outside.py"],
            },
        )
        assert response.status_code == 422
        response = fixture.client.post(
            "/api/web-ai/tasks", headers=fixture.headers, content=b"x" * 1_048_577
        )
        assert response.status_code == 413
        assert fixture.store.list_tasks() == []


def test_old_context_import_is_rejected_and_cancel_is_persistent(fixture) -> None:
    with fixture.client:
        task = create(fixture)
        task_id = task["task_id"]
        (fixture.project / "main.py").write_text("print('changed')", encoding="utf-8")
        prepared = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/prepare", headers=fixture.headers
        )
        assert prepared.json()["context_revision"] == 2
        refused = fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/import",
            headers=fixture.headers,
            json={"text": "old result", "context_revision": 1},
        )
        assert refused.status_code == 422
        fixture.client.post(
            f"/api/web-ai/tasks/{task_id}/state", headers=fixture.headers, json={"action": "cancel"}
        )
        assert BridgeStore(fixture.store.path).get_task(task_id)["status"] == "cancelled"


def test_task_grant_only_authenticates_exact_mcp_path_and_revokes(fixture) -> None:
    with fixture.client:
        task = create(fixture)
        issued = fixture.client.post(
            f"/api/web-ai/tasks/{task['task_id']}/grants", headers=fixture.headers, json={}
        )
        assert issued.status_code == 200, issued.text
        grant = issued.json()
        headers = {
            "Authorization": f"Bearer {grant['token']}",
            "Accept": "application/json, text/event-stream",
        }
        assert (
            fixture.client.get(
                "/api/web-ai/tasks?workspace_id=fixture", headers=headers
            ).status_code
            == 401
        )
        assert fixture.client.get("/api/web-ai/providers", headers=headers).status_code == 401
        response = fixture.client.post(
            "/api/web-ai/mcp/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "local-http-fixture", "version": "1"},
                },
            },
        )
        assert response.status_code == 200, response.text
        assert fixture.client.delete(
            f"/api/web-ai/grants/{grant['token_id']}", headers=fixture.headers
        ).json()["revoked"]
        assert fixture.client.post("/api/web-ai/mcp/", headers=headers, json={}).status_code == 401


def test_foreign_browser_cannot_create_tasks(fixture) -> None:
    with fixture.client:
        headers = {**fixture.headers, "Origin": "https://foreign.example"}
        response = fixture.client.post("/api/web-ai/tasks", headers=headers, json={})
        assert response.status_code == 403


def test_import_budget_is_explicit_and_strict(fixture) -> None:
    with fixture.client:
        body = {
            "workspace_id": "fixture",
            "provider": "chatgpt_web",
            "objective": "A bounded review",
            "max_imports": 1,
        }
        response = fixture.client.post("/api/web-ai/tasks", headers=fixture.headers, json=body)
        assert response.status_code == 200
        assert response.json()["usage"]["max_imports"] == 1
        for invalid in (True, 0, 6, "3"):
            response = fixture.client.post(
                "/api/web-ai/tasks",
                headers=fixture.headers,
                json={**body, "max_imports": invalid},
            )
            assert response.status_code == 422


def test_stalled_http_body_has_a_bounded_timeout(monkeypatch) -> None:
    monkeypatch.setattr(web_ai_routes, "BODY_TIMEOUT_SECONDS", 0.01)
    app = FastAPI()
    app.include_router(web_ai_routes.router)
    messages = []

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    asyncio.run(
        app(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "POST",
                "scheme": "http",
                "path": "/api/web-ai/tasks",
                "raw_path": b"/api/web-ai/tasks",
                "query_string": b"",
                "root_path": "",
                "headers": [(b"content-type", b"application/json")],
                "server": ("127.0.0.1", 47821),
                "client": ("127.0.0.1", 50001),
            },
            receive,
            send,
        )
    )
    assert messages[0]["status"] == 408


def test_oversized_review_returns_actionable_error(fixture) -> None:
    with fixture.client:
        created = create(fixture)
        for index in range(3):
            fixture.store.import_result(created["task_id"], str(index) + "sample " * 26_000)
        response = fixture.client.get(
            f"/api/web-ai/tasks/{created['task_id']}/review", headers=fixture.headers
        )
        assert response.status_code == 422
        assert "smaller proposal" in response.json()["detail"]
