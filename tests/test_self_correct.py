"""The self-correction loop logs every model call, also the ones that brought no answer."""
import pytest

from backend import self_correct, storage
from backend.model_client import ModelError


@pytest.fixture()
def calls_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "MODEL_CALLS_DIR", tmp_path / "calls")
    return tmp_path


def answer(text):
    return {"answer": text, "requested_model": "m", "model": "m", "response_time_ms": 500, "prompt_tokens": 10,
            "completion_tokens": 5, "total_tokens": 15, "token_source": "provider"}


def test_a_failed_call_is_logged_as_failed_with_its_time_and_no_tokens(calls_dir, monkeypatch):
    def busy(messages, max_tokens=None):
        raise ModelError("The model is busy", 503)
    monkeypatch.setattr(self_correct, "call_model", busy)
    with pytest.raises(ModelError):
        self_correct.best_of([{"role": "user", "content": "x"}], lambda a: (a, []), lambda *a: [],
                             purpose="generate_test_plan", inspection_id="scan-1", max_tokens=10)
    [log] = storage.list_model_calls("scan-1")
    assert log["failed"] and log["status"] == 503 and "busy" in log["error"]
    assert log["purpose"] == "generate_test_plan" and log["prompt_tokens"] == 0 and log["response_time_ms"] >= 0


def test_a_failed_repair_attempt_is_logged_and_the_best_answer_is_kept(calls_dir, monkeypatch):
    replies = iter([answer("bad"), ModelError("Rate limit reached", 429)])

    def model(messages, max_tokens=None):
        r = next(replies)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(self_correct, "call_model", model)
    out = self_correct.best_of([{"role": "user", "content": "x"}],
                               lambda a: (a, [{"severity": "error", "message": "wrong"}]), lambda *a: [{"role": "user", "content": "fix"}],
                               purpose="generate_test_plan", inspection_id="scan-2", max_tokens=10)
    assert out["value"] == "bad" and out["totals"]["calls"] == 1
    logs = storage.list_model_calls("scan-2")
    assert [(l["purpose"], l.get("failed", False)) for l in logs] == [("generate_test_plan", False),
                                                                      ("repair_generate_test_plan", True)]
