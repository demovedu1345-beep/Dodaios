"""Task-scoped, revocable MCP grants and the supervised bridge transport.

This surface never accepts the application's broad control credential. A grant
can read one prepared task and, only when explicitly issued for proposals,
submit untrusted material to its review queue. No public listener is started.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger(__name__)
MAX_REQUEST_BYTES = 300_000
SURFACE_PATH = "/api/web-ai/mcp"
_SUBMIT_PREFIX = "dodaios_submit_"


@dataclass(frozen=True)
class Grant:
    token_id: str
    task_id: str
    allow_submit: bool
    expires_at: float


class GrantStore:
    """Hash-only credentials with atomic revocation and request budgets."""

    def __init__(self, path: Path, *, rate_limit: int = 60) -> None:
        self.path = path
        self.rate_limit = rate_limit
        self._lock = threading.RLock()

    def _db(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.executescript(
            "CREATE TABLE IF NOT EXISTS web_ai_grants ("
            "token_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, digest TEXT NOT NULL, "
            "allow_submit INTEGER NOT NULL, expires_at REAL NOT NULL, "
            "revoked INTEGER DEFAULT 0, "
            "window_start REAL DEFAULT 0, requests INTEGER DEFAULT 0);"
            "CREATE TABLE IF NOT EXISTS web_ai_mcp_audit ("
            "at REAL NOT NULL, token_id TEXT NOT NULL, task_id TEXT NOT NULL, "
            "action TEXT NOT NULL);"
        )
        # Windows inherits its per-user directory ACL. POSIX database files
        # must not inherit a permissive shell umask, even though only hashes
        # and task identifiers are stored here.
        if os.name != "nt":
            os.chmod(self.path, 0o600)
        return db

    def issue(
        self, task_id: str, *, allow_submit: bool = False, ttl_seconds: int = 3600
    ) -> dict[str, Any]:
        """Return the credential once; callers must verify task ownership first."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task_id):
            raise ValueError("Invalid task identifier")
        if not 60 <= ttl_seconds <= 86_400:
            raise ValueError("Grant lifetime must be between 60 seconds and one day")
        token_id = secrets.token_hex(12)
        secret = secrets.token_urlsafe(32)
        expires = time.time() + ttl_seconds
        with self._lock, closing(self._db()) as db, db:
            db.execute(
                "INSERT INTO web_ai_grants "
                "(token_id,task_id,digest,allow_submit,expires_at) VALUES (?,?,?,?,?)",
                (token_id, task_id, _digest(secret), int(allow_submit), expires),
            )
            self._audit(db, token_id, task_id, "issued")
        return {
            "token_id": token_id,
            "token": f"webai_{token_id}_{secret}",
            "task_id": task_id,
            "allow_submit": allow_submit,
            "expires_at": expires,
        }

    def verify(self, token: str | None) -> Grant | None:
        parsed = _parse(token)
        if parsed is None:
            return None
        token_id, secret = parsed
        with self._lock, closing(self._db()) as db:
            row = db.execute("SELECT * FROM web_ai_grants WHERE token_id=?", (token_id,)).fetchone()
        if (
            row is None
            or row["revoked"]
            or row["expires_at"] <= time.time()
            or not hmac.compare_digest(row["digest"], _digest(secret))
        ):
            return None
        return Grant(token_id, row["task_id"], bool(row["allow_submit"]), row["expires_at"])

    def revoke(self, token_id: str) -> bool:
        with self._lock, closing(self._db()) as db, db:
            row = db.execute(
                "SELECT task_id FROM web_ai_grants WHERE token_id=?", (token_id,)
            ).fetchone()
            if row is None:
                return False
            db.execute("UPDATE web_ai_grants SET revoked=1 WHERE token_id=?", (token_id,))
            self._audit(db, token_id, row["task_id"], "revoked")
            return True

    def list_grants(self, task_id: str) -> list[dict[str, Any]]:
        with self._lock, closing(self._db()) as db:
            rows = db.execute(
                "SELECT token_id,task_id,allow_submit,expires_at,revoked "
                "FROM web_ai_grants WHERE task_id=? ORDER BY expires_at DESC",
                (task_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def consume(self, grant: Grant, action: str) -> bool:
        """Check revocation again and spend at most one slot per HTTP request."""
        now = time.time()
        with self._lock, closing(self._db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM web_ai_grants WHERE token_id=?", (grant.token_id,)
            ).fetchone()
            if row is None or row["revoked"] or row["expires_at"] <= now:
                return False
            reset = now - row["window_start"] >= 60
            count = 0 if reset else row["requests"]
            if count >= self.rate_limit:
                self._audit(db, grant.token_id, grant.task_id, "rate_limited")
                return False
            db.execute(
                "UPDATE web_ai_grants SET window_start=?,requests=? WHERE token_id=?",
                (now if reset else row["window_start"], count + 1, grant.token_id),
            )
            self._audit(db, grant.token_id, grant.task_id, action)
            return True

    @staticmethod
    def _audit(db: sqlite3.Connection, token_id: str, task_id: str, action: str) -> None:
        db.execute(
            "INSERT INTO web_ai_mcp_audit VALUES (?,?,?,?)",
            (time.time(), token_id, task_id, action[:80]),
        )


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _parse(token: str | None) -> tuple[str, str] | None:
    if not token or len(token) > 200 or not token.startswith("webai_"):
        return None
    token_id, separator, secret = token[6:].partition("_")
    if not separator or not re.fullmatch(r"[0-9a-f]{24}", token_id) or not secret:
        return None
    return token_id, secret


def default_grants() -> GrantStore:
    """Construct lazily; opening the app never opens a bridge database."""
    from dodaios.core.config import DATA_DIR

    return GrantStore(Path(DATA_DIR) / "web-ai-grants.sqlite3")


_REQUEST_GRANT: ContextVar[Grant | None] = ContextVar("web_ai_grant", default=None)


def _visible_specs(grant: Grant) -> list[dict[str, Any]]:
    from .service import tool_specs

    return [
        spec
        for spec in tool_specs()
        if grant.allow_submit or not spec["name"].startswith(_SUBMIT_PREFIX)
    ]


def _build_server(store_factory: Callable[[], Any]) -> Any:
    """Use the project's MCP SDK transport rather than a protocol imitation."""
    import mcp.types as types
    from mcp.server.lowlevel import Server

    async def listed() -> list[Any]:
        grant = _REQUEST_GRANT.get()
        if grant is None:
            return []
        return [
            types.Tool(
                name=spec["name"],
                description=spec["description"],
                inputSchema=spec["inputSchema"],
                annotations=types.ToolAnnotations(**spec.get("annotations", {})),
            )
            for spec in _visible_specs(grant)
        ]

    async def called(name: str, arguments: dict[str, Any] | None) -> Any:
        import jsonschema

        grant = _REQUEST_GRANT.get()
        try:
            if grant is None:
                raise ValueError("Task authorization required")
            specs = {spec["name"]: spec for spec in _visible_specs(grant)}
            if name not in specs:
                raise ValueError("Tool unavailable for this grant")
            args = dict(arguments or {})
            jsonschema.validate(args, specs[name]["inputSchema"])
            result = await _off_thread(
                lambda: store_factory().mcp_call(
                    grant.task_id, name, args, allow_submit=grant.allow_submit
                )
            )
            return types.CallToolResult(
                content=[
                    types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))
                ]
            )
        except (ValueError, KeyError, jsonschema.ValidationError) as exc:
            log.info("Web AI MCP refused tool %s: %s", name, type(exc).__name__)
            return types.CallToolResult(
                content=[
                    types.TextContent(type="text", text="Request refused by task scope or schema")
                ],
                isError=True,
            )

    # The repository pins SDK 1.x. SDK 2.x keeps the same wire protocol but
    # replaces decorators with callbacks; tolerate it for optional installs.
    server_factory: Any = Server
    if hasattr(Server, "list_tools"):
        server: Any = server_factory("dodaios-web-ai")
        server.list_tools()(listed)
        server.call_tool()(called)
        return server

    async def on_list_tools(_ctx: Any, _params: Any) -> Any:
        return types.ListToolsResult(tools=await listed())

    async def on_call_tool(_ctx: Any, params: Any) -> Any:
        return await called(params.name, params.arguments)

    return server_factory("dodaios-web-ai", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


async def _off_thread(call: Callable[[], Any]) -> Any:
    import asyncio

    return await asyncio.to_thread(call)


async def _reject(send: Any, status: int, message: str) -> None:
    body = json.dumps({"error": message}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"cache-control", b"no-store")],
        }
    )
    await send({"type": "http.response.body", "body": body})


def build_mcp_app(
    store_factory: Callable[[], Any],
    grant_factory: Callable[[], GrantStore] = default_grants,
    *,
    surface_factory: Callable[[str, Callable[[], Any]], Any],
) -> Any:
    """Build a bounded task-only Streamable HTTP app; no listener or tunnel."""
    import asyncio

    surface = surface_factory("web-ai", lambda: _build_server(store_factory))

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            return
        headers = {key.lower(): value.decode("latin-1") for key, value in scope.get("headers", [])}
        origin = headers.get(b"origin")
        if origin:
            try:
                parsed = urlsplit(origin)
            except ValueError:
                log.info("Web AI MCP refused malformed Origin header")
                await _reject(send, 403, "Invalid request origin")
                return
            if parsed.scheme not in {"http", "https"} or parsed.netloc != headers.get(b"host"):
                await _reject(send, 403, "Cross-origin requests are not allowed")
                return
        scheme, _, token = headers.get(b"authorization", "").partition(" ")
        grants = grant_factory()
        grant = await _off_thread(
            lambda: grants.verify(token if scheme.lower() == "bearer" else None)
        )
        if grant is None:
            await _reject(send, 401, "A live task-scoped grant is required")
            return
        if scope.get("method") != "POST":
            await _reject(send, 405, "Use POST for the stateless MCP transport")
            return
        if not await _off_thread(lambda: grants.consume(grant, "request")):
            await _reject(send, 429, "Request budget exceeded or grant revoked")
            return
        body = bytearray()
        try:
            async with asyncio.timeout(15):
                while True:
                    event = await receive()
                    if event.get("type") == "http.disconnect":
                        return
                    body.extend(event.get("body", b""))
                    if len(body) > MAX_REQUEST_BYTES:
                        await _reject(send, 413, "MCP request is too large")
                        return
                    if not event.get("more_body"):
                        break
        except TimeoutError:
            log.info("Web AI MCP request body timed out")
            await _reject(send, 408, "MCP request body timed out")
            return
        # A grant can be revoked while the client is still sending its body.
        # Recheck before any tool runs instead of preserving its earlier access.
        grant = await _off_thread(lambda: grants.verify(token))
        if grant is None:
            await _reject(send, 401, "The task-scoped grant expired or was revoked")
            return
        sent = False

        async def replay() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}
            return await receive()

        manager = await surface.manager()
        if manager is None:
            await _reject(send, 503, "The optional MCP transport is unavailable")
            return
        context = _REQUEST_GRANT.set(grant)
        try:
            await manager.handle_request(scope, replay, send)
        finally:
            _REQUEST_GRANT.reset(context)

    return app
