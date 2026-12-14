"""Real MCP transport requests exercise isolation, revocation and review-only writes."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dodaios.ui.web.mcp_server_routes import McpSurface
from dodaios.web_ai.mcp import MAX_REQUEST_BYTES, GrantStore, build_mcp_app
from dodaios.web_ai.service import BridgeStore

HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def bridge(tmp_path: Path) -> tuple[BridgeStore, GrantStore, dict[str, Any], dict[str, Any]]:
    project = tmp_path / "project"
    project.mkdir()
    (project / "main.py").write_text("print('approved')\n", encoding="utf-8")
    store = BridgeStore(tmp_path / "tasks.sqlite3")
    task = store.create_task(project, "chatgpt_web", "Explain this file", ["main.py"])
    other = store.create_task(project, "gemini_web", "Review independently", [])
    return store, GrantStore(tmp_path / "grants.sqlite3"), task, other


def client_for(store: BridgeStore, grants: GrantStore) -> TestClient:
    app = FastAPI()
    app.mount(
        "/mcp", build_mcp_app(lambda: store, lambda: grants, surface_factory=McpSurface)
    )
    return TestClient(app)


def rpc(client: TestClient, token: str, method: str, params: dict[str, Any] | None = None) -> Any:
    return client.post(
        "/mcp/",
        headers={**HEADERS, "Authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )


def initialize(client: TestClient, token: str) -> None:
    response = rpc(
        client,
        token,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "local-test-fixture", "version": "1"},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["result"]["serverInfo"]["name"] == "dodaios-web-ai"


def test_credentials_are_hashed_expire_and_revoke(bridge: Any) -> None:
    _store, grants, task, _other = bridge
    issued = grants.issue(task["task_id"])
    assert grants.verify(issued["token"]).task_id == task["task_id"]
    assert grants.verify(issued["token"] + "bad") is None
    assert issued["token"] not in grants.path.read_bytes().decode("latin-1")
    assert "digest" not in grants.list_grants(task["task_id"])[0]
    with sqlite3.connect(grants.path) as db:
        db.execute("UPDATE web_ai_grants SET expires_at=?", (time.time() - 1,))
    assert grants.verify(issued["token"]) is None
    issued = grants.issue(task["task_id"])
    assert grants.revoke(issued["token_id"])
    assert grants.verify(issued["token"]) is None


def test_transport_requires_task_grant_even_for_loopback(bridge: Any) -> None:
    store, grants, _task, _other = bridge
    with client_for(store, grants) as client:
        assert rpc(client, "control-key-is-not-a-task-grant", "tools/list").status_code == 401
        assert client.post("/mcp/", json={}).status_code == 401


def test_real_handshake_and_read_catalog_excludes_submission(bridge: Any) -> None:
    store, grants, task, other = bridge
    token = grants.issue(task["task_id"])["token"]
    with client_for(store, grants) as client:
        initialize(client, token)
        response = rpc(client, token, "tools/list")
        assert response.status_code == 200, response.text
        names = {item["name"] for item in response.json()["result"]["tools"]}
        assert "dodaios_get_approved_file" in names
        assert "dodaios_submit_proposed_patch" not in names
        result = rpc(
            client,
            token,
            "tools/call",
            {
                "name": "dodaios_list_tasks",
                "arguments": {},
            },
        )
        assert task["task_id"] in result.text
        assert other["task_id"] not in result.text


@pytest.mark.parametrize(
    "arguments",
    [
        {"task_id": "other-task"},
        {"project_root": "C:/"},
        {"path": "../../secret"},
    ],
)
def test_mcp_cannot_expand_task_scope(bridge: Any, arguments: dict[str, Any]) -> None:
    store, grants, task, _other = bridge
    token = grants.issue(task["task_id"])["token"]
    with client_for(store, grants) as client:
        result = rpc(
            client,
            token,
            "tools/call",
            {
                "name": "dodaios_get_approved_file",
                "arguments": arguments,
            },
        )
        assert result.status_code == 200, result.text
        assert result.json()["result"]["isError"] is True
        assert "approved')" not in result.text


def test_proposal_is_idempotent_and_never_applies_source(bridge: Any) -> None:
    store, grants, task, _other = bridge
    token = grants.issue(task["task_id"], allow_submit=True)["token"]
    params = {
        "name": "dodaios_submit_proposed_patch",
        "arguments": {"text": "proposed patch only", "context_revision": task["context_revision"]},
    }
    with client_for(store, grants) as client:
        first = rpc(client, token, "tools/call", params)
        assert first.status_code == 200, first.text
        assert not first.json()["result"].get("isError")
        second = rpc(client, token, "tools/call", params)
        assert second.status_code == 200
    assert len(store.get_task(task["task_id"])["artifacts"]) == 1
    assert store.get_task(task["task_id"])["status"] == "review_required"
    receipt = store.get_task(task["task_id"])["verification_results"][0]
    assert receipt["passed"] and not receipt["code_tests_run"]
    assert (Path(task["project_root"]) / "main.py").read_text() == "print('approved')\n"


def test_revocation_checked_on_every_http_request(bridge: Any) -> None:
    store, grants, task, _other = bridge
    issued = grants.issue(task["task_id"])
    with client_for(store, grants) as client:
        initialize(client, issued["token"])
        grants.revoke(issued["token_id"])
        assert rpc(client, issued["token"], "tools/list").status_code == 401


def test_request_body_origin_and_rate_limits(bridge: Any) -> None:
    store, grants, task, _other = bridge
    token = grants.issue(task["task_id"])["token"]
    with client_for(store, grants) as client:
        headers = {**HEADERS, "Authorization": f"Bearer {token}"}
        assert (
            client.post(
                "/mcp/",
                headers={**headers, "Origin": "https://unrelated.invalid"},
                json={},
            ).status_code
            == 403
        )
        assert client.post(
            "/mcp/", headers={**headers, "Origin": "http://[invalid"}, json={}
        ).status_code == 403
        assert (
            client.post(
                "/mcp/",
                headers=headers,
                content=b"x" * (MAX_REQUEST_BYTES + 1),
            ).status_code
            == 413
        )
        grants.rate_limit = 1
        assert rpc(client, token, "tools/list").status_code == 429


def test_read_grant_cannot_submit_by_guessing_tool_name(bridge: Any) -> None:
    store, grants, task, _other = bridge
    token = grants.issue(task["task_id"])["token"]
    with client_for(store, grants) as client:
        result = rpc(
            client,
            token,
            "tools/call",
            {
                "name": "dodaios_submit_proposed_solution",
                "arguments": {"text": "unapproved", "context_revision": 1},
            },
        )
        assert result.json()["result"]["isError"] is True
    assert store.get_task(task["task_id"])["artifacts"] == []
