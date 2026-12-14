"""`scripts/agent_land.py` asks GitHub to queue a green pull request."""

from __future__ import annotations

import json
import subprocess

import pytest

from scripts import agent_land


class FakeGh:
    """Records every command and answers `gh pr view` / `gh pr merge`."""

    def __init__(self, view: dict | None, *, view_code: int = 0, merge_code: int = 0) -> None:
        self.view, self.view_code, self.merge_code = view, view_code, merge_code
        self.commands: list[list[str]] = []

    def __call__(self, cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        self.commands.append(cmd)
        if cmd[:3] == ["gh", "pr", "view"]:
            return subprocess.CompletedProcess(cmd, self.view_code, json.dumps(self.view), "")
        return subprocess.CompletedProcess(cmd, self.merge_code, "", "refused")


def test_a_ready_pull_request_is_queued_on_green_with_the_agents_own_login():
    gh = FakeGh({"number": 7, "isDraft": False, "labels": [{"name": "auto-merge"}]})
    assert agent_land.queue_when_green("claude/x", gh) is True
    assert gh.commands[-1] == ["gh", "pr", "merge", "claude/x", "--auto", "--squash"]


def test_a_draft_or_an_opted_out_pull_request_is_never_queued():
    for view in (
        {"number": 7, "isDraft": True, "labels": []},
        {"number": 7, "isDraft": False, "labels": [{"name": "no-auto-merge"}]},
        {"number": 7, "isDraft": False, "labels": [{"name": "needs-human"}]},
        {"number": 7, "isDraft": False, "labels": [{"name": "wip"}]},
    ):
        gh = FakeGh(view)
        assert agent_land.queue_when_green("claude/x", gh) is False
        assert all(cmd[:3] != ["gh", "pr", "merge"] for cmd in gh.commands), view


def test_a_refusal_or_an_unreadable_pull_request_never_fails_the_landing():
    refused = FakeGh({"number": 7, "isDraft": False, "labels": []}, merge_code=1)
    assert agent_land.queue_when_green("claude/x", refused) is False
    unreadable = FakeGh(None, view_code=1)
    assert agent_land.queue_when_green("claude/x", unreadable) is False
    assert len(unreadable.commands) == 1


@pytest.mark.parametrize("create_code", [0, 1])
@pytest.mark.parametrize("branch", ["codex/explicit-head", "feature/explicit-head"])
def test_landing_names_the_pushed_head_without_cli_branch_inference(
    monkeypatch, create_code, branch
):
    commands = []
    queued = []
    fetched_main = "1" * 40
    integrated = []

    def fake_run(cmd, **kwargs):
        commands.append(cmd)
        if cmd == ["git", "rev-parse", "--abbrev-ref", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, branch + "\n", "")
        if cmd == ["git", "rev-parse", "--verify", "FETCH_HEAD^{commit}"]:
            return subprocess.CompletedProcess(cmd, 0, fetched_main + "\n", "")
        if "origin/main" in cmd:
            raise AssertionError("A custom fetch mapping can leave this tracking ref stale")
        if cmd[:3] == ["gh", "pr", "view"]:
            return subprocess.CompletedProcess(cmd, 1, "", "no pull request")
        if cmd[:3] == ["gh", "pr", "create"]:
            assert cmd[cmd.index("--head") + 1] == branch
            labels = []
            if branch.startswith(agent_land.agent_integrate.AGENT_BRANCH_PREFIXES):
                # A repository without custom labels must still accept this PR.
                assert "--label" not in cmd
            else:
                labels = [{"name": cmd[cmd.index("--label") + 1]}]
            assert agent_land.agent_integrate.eligible(
                {"headRefName": branch, "baseRefName": "main", "labels": labels}
            )
            push = ["git", "push", "--set-upstream", "origin", f"HEAD:refs/heads/{branch}"]
            assert push in commands
            return subprocess.CompletedProcess(cmd, create_code, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(agent_land, "run", fake_run)

    def integrate(upstream, *args):
        integrated.append(upstream)
        return {"status": "up-to-date"}

    monkeypatch.setattr(
        agent_land.agent_integrate, "update", integrate
    )
    monkeypatch.setattr(agent_land, "push_lfs_objects", lambda *args: True)
    monkeypatch.setattr(agent_land, "queue_when_green", queued.append)
    monkeypatch.setattr(agent_land, "report_gate", lambda: None)
    assert agent_land.main(["--skip-gates", "--skip-tests"]) == (7 if create_code else 0)
    assert ["git", "fetch", "--quiet", "origin", "refs/heads/main"] in commands
    assert integrated == [fetched_main]
    assert queued == ([] if create_code else [branch])


@pytest.mark.parametrize("resolve_code", [0, 1])
def test_unresolved_fetched_main_stops_before_integration_or_push(monkeypatch, resolve_code):
    commands = []

    def fake_run(cmd, **kwargs):
        commands.append(cmd)
        if cmd == ["git", "rev-parse", "--abbrev-ref", "HEAD"]:
            return subprocess.CompletedProcess(cmd, 0, "agent/fetch-failure\n", "")
        if cmd == ["git", "rev-parse", "--verify", "FETCH_HEAD^{commit}"]:
            return subprocess.CompletedProcess(cmd, resolve_code, "", "unresolved")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def unexpected_integration(*args):
        raise AssertionError("Unresolved main must never reach integration")

    monkeypatch.setattr(agent_land, "run", fake_run)
    monkeypatch.setattr(agent_land.agent_integrate, "update", unexpected_integration)
    assert agent_land.main(["--skip-gates", "--skip-tests"]) == 2
    assert not any(cmd[:2] == ["git", "push"] or cmd[0] == "gh" for cmd in commands)
