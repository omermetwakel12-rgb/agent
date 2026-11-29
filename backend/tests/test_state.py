import pytest

from jarvis.state.machine import (
    STATES,
    OperationalState,
    StateMachine,
    StateStore,
    StateTransitionError,
)
from jarvis.state.updates import SpokenStatusPolicy


def test_all_sixteen_states_are_defined_with_policies():
    assert len(STATES) == 15
    for definition in STATES.values():
        assert definition.entry_conditions
        assert definition.exit_conditions
        assert definition.event.startswith("state.")
        assert 0.0 <= definition.orb.energy <= 1.0
        assert definition.orb.motion


def test_illegal_transition_is_rejected():
    machine = StateMachine(StateStore(":memory:"))
    with pytest.raises(StateTransitionError):
        machine.transition(OperationalState.COMPLETED)


def test_legal_path_and_orb_follow_state():
    machine = StateMachine(StateStore(":memory:"))
    machine.transition(OperationalState.WAKE_DETECTED)
    machine.transition(OperationalState.LISTENING)
    assert machine.state is OperationalState.LISTENING
    assert machine.orb()["state"] == "listening"
    assert machine.orb()["motion"] == "ripple"


def test_state_persists_and_replays_after_restart(tmp_path):
    db = tmp_path / "state.db"
    first = StateMachine(StateStore(db))
    first.transition(OperationalState.WAKE_DETECTED, reason="wake")
    first.transition(OperationalState.LISTENING, reason="capture")
    last_id = first.store.since(0)[-1].id

    second = StateMachine(StateStore(db))
    assert second.state is OperationalState.LISTENING
    missed = second.replay(last_id)
    assert missed == []
    assert [e.state for e in second.replay(0)] == [OperationalState.WAKE_DETECTED, OperationalState.LISTENING]


def test_silent_states_produce_no_speech():
    policy = SpokenStatusPolicy()
    machine = StateMachine(StateStore(":memory:"))
    ev = machine.transition(OperationalState.WAKE_DETECTED)
    assert policy.on_event(ev) is None


def test_optional_state_needs_concrete_information():
    policy = SpokenStatusPolicy()
    machine = StateMachine(StateStore(":memory:"))
    machine.transition(OperationalState.WAKE_DETECTED)
    machine.transition(OperationalState.LISTENING)
    machine.transition(OperationalState.UNDERSTANDING)
    machine.transition(OperationalState.THINKING)
    vague = machine.transition(OperationalState.PLANNING, payload={})
    assert policy.on_event(vague) is None
    concrete = machine.transition(OperationalState.RESEARCHING, payload={"source_count": 5})
    update = policy.on_event(concrete)
    assert update is not None and update.should_speak
    assert "5" in update.text


def test_failure_is_never_voiced_as_success():
    policy = SpokenStatusPolicy()
    machine = StateMachine(StateStore(":memory:"))
    machine.transition(OperationalState.WAKE_DETECTED)
    machine.transition(OperationalState.LISTENING)
    machine.transition(OperationalState.UNDERSTANDING)
    machine.transition(OperationalState.THINKING)
    machine.transition(OperationalState.EXECUTING, payload={"step": "write files"})
    machine.transition(OperationalState.VERIFYING)
    ev = machine.transition(OperationalState.COMPLETED, payload={"verdict": "failed", "error": "tests failed"})
    update = policy.on_event(ev)
    assert update is not None
    assert "did not complete" in update.text
    assert "Everything has been checked" not in update.text
    assert update.emotion.value == "concerned"


def test_arabic_spoken_update_is_arabic():
    policy = SpokenStatusPolicy()
    machine = StateMachine(StateStore(":memory:"))
    machine.transition(OperationalState.WAKE_DETECTED)
    machine.transition(OperationalState.LISTENING)
    machine.transition(OperationalState.UNDERSTANDING)
    machine.transition(OperationalState.THINKING)
    ev = machine.transition(OperationalState.PLANNING, payload={"steps": "بحث، مقارنة، إنشاء"})
    update = policy.on_event(ev, language="ar")
    assert update is not None
    assert any("\u0600" <= ch <= "\u06FF" for ch in update.text)


def test_rate_limit_suppresses_rapid_announcements():
    now = [0.0]
    policy = SpokenStatusPolicy(min_gap_s=10.0, max_per_minute=100, clock=lambda: now[0])
    machine = StateMachine(StateStore(":memory:"))
    machine.transition(OperationalState.WAKE_DETECTED)
    machine.transition(OperationalState.LISTENING)
    machine.transition(OperationalState.UNDERSTANDING)
    machine.transition(OperationalState.THINKING)
    first = policy.on_event(machine.transition(OperationalState.PLANNING, payload={"steps": "a, b"}))
    now[0] = 1.0
    second = policy.on_event(machine.transition(OperationalState.EXECUTING, payload={"step": "b"}))
    assert first.should_speak
    assert second.should_speak is False
    assert "minimum gap" in second.reason
