"""Signature reuse never caches the mutable inputs to voice routing."""

from types import SimpleNamespace
from unittest.mock import Mock

from dodaios.realtime import session as session_module
from dodaios.realtime.session_parts import turn_planning


class Brain:
    def __init__(self):
        self.inputs = []

    def plan_turn(self, text, **kwargs):
        self.inputs.append((text, kwargs))
        return session_module.TurnPlan(path=session_module.TurnPath.NATIVE_REALTIME)


def host(brain):
    return SimpleNamespace(
        _brain=brain, _delegate_history=[], _active_requires_public_fact_grounding=False
    )


def plan(value, text="hello"):
    return turn_planning._TurnPlanningMixin._plan_turn(value, text)


def test_bound_signature_reused_with_fresh_context_and_grounding(monkeypatch):
    signature = Mock(wraps=turn_planning.inspect.signature)
    monkeypatch.setattr(turn_planning.inspect, "signature", signature)
    brain = Brain()
    value = host(brain)
    plan(value)
    value._delegate_history.append(SimpleNamespace(content="new requirement"))
    value._active_requires_public_fact_grounding = True
    plan(value, "updated")
    assert signature.call_count == 1
    assert brain.inputs[-1] == (
        "updated", {"context": ("new requirement",), "requires_public_fact_grounding": True}
    )


def test_owner_and_callable_replacement_invalidate_cache(monkeypatch):
    signature = Mock(wraps=turn_planning.inspect.signature)
    monkeypatch.setattr(turn_planning.inspect, "signature", signature)
    value = host(Brain())
    plan(value)
    value._brain = Brain()
    plan(value)
    calls = []

    def replacement(text, *, context):
        calls.append(context)
        return session_module.TurnPlan(path=session_module.TurnPath.NATIVE_REALTIME)

    value._brain.plan_turn = replacement
    plan(value)
    plan(value)
    assert signature.call_count == 3
    assert calls == [(), ()]


def test_failed_introspection_is_retried(monkeypatch):
    real_signature = turn_planning.inspect.signature
    signature = Mock(
        side_effect=[ValueError("temporarily unavailable"), real_signature(Brain().plan_turn)]
    )
    monkeypatch.setattr(turn_planning.inspect, "signature", signature)
    brain = Brain()
    value = host(brain)
    plan(value)
    plan(value)
    plan(value)
    assert signature.call_count == 2
    assert brain.inputs[0][1] == {}
    assert brain.inputs[-1][1]["context"] == ()


def test_multimodal_history_keeps_fresh_text_and_excludes_images():
    brain = Brain()
    value = host(brain)
    blocks = [
        {"type": "image", "source": {"data": "PRIVATE_IMAGE_BASE64"}},
        {"type": "text", "text": "first requirement"},
        {"type": "image_url", "text": "not a text block", "image_url": "private"},
    ]
    value._delegate_history = [SimpleNamespace(content=blocks)]
    plan(value)
    assert brain.inputs[-1][1]["context"] == ("first requirement",)
    blocks.append({"type": "text", "text": "updated requirement"})
    plan(value)
    assert brain.inputs[-1][1]["context"] == ("first requirement\nupdated requirement",)
    assert "PRIVATE_IMAGE_BASE64" not in str(brain.inputs)
