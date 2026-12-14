"""The production route graph includes the bridge without opening its storage."""

from starlette.routing import Mount


def test_real_web_server_mounts_bridge_without_initializing_storage(tmp_path, monkeypatch):
    from dodaios.agentic_ide import notifications
    from dodaios.clis import shared as cli_shared
    from dodaios.core import config, runtime_refs
    from dodaios.core.bus import EventBus
    from dodaios.core.config import JarvisConfig
    from dodaios.marketplace import plugin_shared
    from dodaios.ui.web.server import WebServer

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    # Assembly publishes process-wide handles. Keep this test's app private:
    # otherwise later Workspace contracts discover its real chat factory and
    # route fixture pane requests into threads instead of their fake gateway.
    monkeypatch.setattr(runtime_refs, "_WEB_APP", [])
    monkeypatch.setattr(runtime_refs, "_MISSION_TOOL_AUTO_APPROVER", [])
    monkeypatch.setattr(notifications, "_publisher", None)
    monkeypatch.setattr(cli_shared, "_active_registry", None)
    monkeypatch.setattr(plugin_shared, "_active_registry", None)
    app = WebServer(JarvisConfig(), bus=EventBus()).app
    # FastAPI can represent included routers lazily; the public schema resolves
    # that graph instead of depending on private route container classes.
    paths = app.openapi()["paths"]
    assert "/api/web-ai/tasks" in paths
    assert "/api/web-ai/tasks/{task_id}/review" in paths
    assert any(
        isinstance(route, Mount) and route.path == "/api/web-ai/mcp"
        for route in app.routes
    )
    assert not (tmp_path / "web-ai.sqlite3").exists()
    assert not (tmp_path / "web-ai-grants.sqlite3").exists()
