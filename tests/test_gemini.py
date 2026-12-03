"""How the Gemini client copes with busy, slow and broken responses."""
import time

import pytest

from factmate.errors import ServiceError
from factmate.services import gemini
from factmate.services.gemini import GeminiClient, _Unavailable


def client(behaviour, **options):
    """`behaviour` maps a model name to what it does when called."""
    made = GeminiClient("test", list(behaviour), **options)
    made.tried = []

    def call(model, body):
        made.tried.append(model)
        step = behaviour[model]
        if isinstance(step, Exception):
            raise step
        return step() if callable(step) else step

    made._call = call
    return made


def busy(rest=0.01, code="overloaded"):
    return _Unavailable(ServiceError("busy", code), rest)


def test_next_model_takes_over_when_one_is_busy():
    c = client({"a": busy(), "b": {"ok": 1}})
    assert c.generate("x", {}) == {"ok": 1}
    assert (c.last_model, c.calls) == ("b", 1)


def test_second_request_starts_when_the_first_stalls(monkeypatch):
    monkeypatch.setattr(gemini, "STALLED", 0.05)
    c = client({"slow": lambda: time.sleep(2) or {"from": "slow"}, "quick": {"from": "quick"}})
    started = time.monotonic()
    assert c.generate("x", {}) == {"from": "quick"}
    assert time.monotonic() - started < 1


def test_rejected_key_is_reported_at_once():
    c = client({"a": ServiceError("rejected", "auth"), "b": {"ok": 1}})
    with pytest.raises(ServiceError, match="rejected"):
        c.generate("x", {})
    assert c.tried == ["a"]


def test_gives_up_when_offline_or_out_of_time():
    offline = client({"a": busy(code="network")})
    with pytest.raises(ServiceError):
        offline.generate("x", {})
    assert len(offline.tried) == 3
    with pytest.raises(ServiceError):
        client({"a": busy(rest=30)}, patience=0.2).generate("x", {})


def test_a_resting_model_is_tried_again():
    answers = iter([busy(), busy(), {"ok": 1}])

    def step():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert client({"a": step}).generate("x", {}) == {"ok": 1}
