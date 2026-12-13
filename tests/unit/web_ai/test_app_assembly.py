"""The production route graph includes the bridge without opening its storage."""

from starlette.routing import Mount


def test_real_web_server_mounts_bridge_without_initializing_storage(tmp_path, monkeypatch):
    from dodaios.core import config
    from dodaios.core.bus import EventBus
    from dodaios.core.config import JarvisConfig
    from dodaios.ui.web.server import WebServer

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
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
