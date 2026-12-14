"""Supervised handoffs through the existing typed and spoken Workspace gateway.

Preparing a task is local. It neither opens a browser nor submits context to a
website. Source snapshots require the tool executor's explicit user approval.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dodaios.web_ai.service import BridgeStore

log = logging.getLogger(__name__)


async def prepare_auxiliary(
    registry: Any, args: dict[str, Any], threads: Any,
    brief_kit: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    """Local website tasks do not need to initialize a coding session service."""
    if args.get("action") != "brief_kit":
        return await asyncio.to_thread(run_handoff, registry, args)
    threads.service()
    return await brief_kit(args)


def handoff_store() -> BridgeStore:
    """Keep storage and configuration off the application boot path."""
    from dodaios.core.config import DATA_DIR
    from dodaios.web_ai.service import BridgeStore

    return BridgeStore(DATA_DIR / "web-ai.sqlite3")


def run_handoff(registry: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Use an addressed Workspace; never guess a project from generated text."""
    from dodaios.web_ai.service import BridgeError

    workspace_id = args.get("workspace_id")
    workspace = registry.get(workspace_id) if isinstance(workspace_id, str) else None
    if workspace is None:
        return {
            "success": False,
            "status": "needs_clarification",
            "reason": "Select an open Workspace by its workspace_id before preparing a handoff.",
        }
    root = Path(workspace.folder).resolve()
    try:
        action = args["action"]
        if action == "web_prepare":
            files = args.get("approved_files", [])
            if not isinstance(files, list) or any(not isinstance(path, str) for path in files):
                raise BridgeError("Approved files must be a list of relative source paths.")
            if files and args.get("_web_ai_files_approved") is not True:
                return {
                    "success": False,
                    "status": "approval_required",
                    "reason": (
                        "Approve the exact source file selection before preparing its snapshot."
                    ),
                }
            task = handoff_store().create_task(
                project_root=root,
                provider=args.get("web_provider", ""),
                objective=args.get("prompt", ""),
                approved_files=files,
                expected_output=args.get("expected_output", ""),
            )
        elif action == "web_tasks":
            return {"success": True, "status": "ready", "tasks": handoff_store().list_tasks(root)}
        elif action == "web_task":
            task_id = args.get("web_task_id")
            if not isinstance(task_id, str) or not task_id:
                raise BridgeError("Select a persisted Web AI task by its task ID.")
            task = handoff_store().get_task(task_id)
            if Path(task["project_root"]).resolve() != root:
                raise BridgeError("This task belongs to a different Workspace project.")
        else:
            raise BridgeError("Select a supported Web AI handoff action.")
    except BridgeError as exc:
        log.debug("Web AI Workspace handoff refused: %s", exc)
        return {"success": False, "status": "unavailable", "reason": str(exc)}
    return {
        "success": True,
        "status": task["status"],
        "task": task,
        "execution_started": False,
        "requires_user": True,
        "next_step": (
            "Review the prepared context in Workspace Web AI, then copy it to the website."
        ),
    }
