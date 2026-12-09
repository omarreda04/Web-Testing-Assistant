import json

import pytest

from backend import self_correct
from backend import test_plan as tp
from backend.model_client import ModelError

GOOD = {
    "cases": [{
        "title": "Submit with valid data", "type": "positive", "element_ids": ["el_0", "el_1"],
        "steps": ["Type Ana in First name", "Type ana@example.com in Email address", "Click Submit"],
        "expected": ["The status text reads: Thank you, Ana! Your message was sent."], "basis": "observed"}],
    "questions": [],
}


def inspection():
    def el(i, name, tag="input"):
        return {"element_id": f"el_{i}", "display_name": name, "tag": tag, "type": "text", "visible": True,
                "enabled": True, "attributes": {"id": name}, "constraints": {}, "candidate_locators": []}
    return {"inspection_id": "x1", "page": {"title": "T", "url": "http://t/", "text_snapshot": "hi"},
            "elements": [el(0, "first-name"), el(1, "email"), el(2, "submit", "button")]}


def reply(plan, **usage):
    text = plan if isinstance(plan, str) else json.dumps(plan)
    return {"answer": text, "model": "fake", "requested_model": "fake", "response_time_ms": 100,
            "prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70, "token_source": "provider",
            "settings": {}}


@pytest.fixture(autouse=True)
def fakes(tmp_path, monkeypatch):
    global _monkeypatch
    _monkeypatch = monkeypatch       # run() replaces the model through it, so the fake is undone after each test
    monkeypatch.setattr(tp, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(self_correct, "append_model_call", lambda *a, **k: None)


def run(replies, force=False, selection=None, answers=None):
    calls = []
    it = iter(replies)

    def fake(messages, max_tokens=None, temperature=None):
        calls.append(messages)
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return reply(r)
    _monkeypatch.setattr(self_correct, "call_model", fake)   # the shared loop makes the call
    out = tp.generate_plan(inspection(), selection or {"goal": "", "element_ids": []}, "reqs", answers or {}, force)
    return out, calls


# ---------------------------------------------------------------- validation
def valid_ids():
    return {"el_0", "el_1", "el_2"}


def plan_of(**changes):
    case = {**tp.normalize_case(GOOD["cases"][0]), **changes}
    return {"cases": [case], "questions": []}


def messages(issues):
    return " ".join(i["message"] for i in issues if i["severity"] == "error")


def test_good_plan_has_no_errors():
    assert tp.errors_of(tp.validate_plan(plan_of(), valid_ids())) == []


def test_unknown_element_is_an_error():
    assert "unknown element_ids" in messages(tp.validate_plan(plan_of(element_ids=["el_99"]), valid_ids()))


def test_vague_expected_is_an_error():
    assert "too vague" in messages(tp.validate_plan(plan_of(expected=["Works as expected"]), valid_ids()))


def test_short_but_concrete_expected_is_not_vague():
    # The real case from the login page: 3 words, but an exact URL is perfectly checkable.
    for e in ("Navigate to http://127.0.0.1:8001/welcome.html", "Opens welcome.html", "Shows 3 items"):
        assert tp.errors_of(tp.validate_plan(plan_of(expected=[e]), valid_ids())) == [], e


def test_short_expected_without_anything_checkable_is_only_a_warning():
    issues = tp.validate_plan(plan_of(expected=["Error shown"]), valid_ids())
    assert tp.errors_of(issues) == [] and any("very short" in i["message"] for i in issues)


def test_vague_phrase_with_exact_text_is_fine():
    assert tp.errors_of(tp.validate_plan(plan_of(expected=['Login is successful: "Welcome, demo!"']), valid_ids())) == []


def test_assumption_without_question_is_an_error():
    assert "no question" in messages(tp.validate_plan(plan_of(basis="assumption"), valid_ids()))


def test_assumption_with_question_is_only_a_warning():
    plan = {**plan_of(basis="assumption"), "questions": ["What is the exact error text?"]}
    issues = tp.validate_plan(plan, valid_ids())
    assert tp.errors_of(issues) == [] and any(i["severity"] == "warning" for i in issues)


def test_normalize_accepts_strings_and_numbering():
    c = tp.normalize_case({"title": "t", "steps": "1. a\n2. b", "expected": "x y z w", "element_ids": "el_0, el_1"})
    assert c["steps"] == ["a", "b"] and c["element_ids"] == ["el_0", "el_1"]


def test_extract_json_handles_fences_and_chatter():
    assert tp.extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        tp.extract_json("no json here")


# ---------------------------------------------------------------- self-correction loop
def test_good_first_answer_needs_one_call():
    out, calls = run([GOOD])
    assert out["passed"] and len(calls) == 1 and out["plan"]["cases"][0]["id"] == "TC-1"


def test_bad_then_good_is_repaired_with_a_short_prompt():
    bad = {"cases": [{**GOOD["cases"][0], "element_ids": ["el_99"]}], "questions": []}
    out, calls = run([bad, GOOD])
    assert out["passed"] and out["best_attempt"] == 2 and len(calls) == 2
    repair = calls[1][1]["content"]
    assert "unknown element_ids" in repair and "PAGE TEXT" not in repair       # problems only, no page text again
    assert len(repair) < len(calls[0][1]["content"]) * 1.5


def test_best_attempt_wins_even_if_it_is_not_the_last():
    one_problem = {"cases": [{**GOOD["cases"][0], "expected": ["works as expected"]}], "questions": []}
    two_problems = {"cases": [{**GOOD["cases"][0], "expected": ["works as expected"], "element_ids": ["el_99"]}], "questions": []}
    out, calls = run([two_problems, one_problem, two_problems])
    assert not out["passed"] and out["best_attempt"] == 2 and len(calls) == tp.MAX_ATTEMPTS


def test_model_error_after_a_usable_plan_keeps_that_plan():
    bad = {"cases": [{**GOOD["cases"][0], "expected": ["works as expected"]}], "questions": []}
    out, _ = run([bad, ModelError("rate limit", 429)])
    assert not out["passed"] and out["plan"]["cases"] and "model_error" in out["attempts"][-1]


def test_model_error_on_first_call_is_raised():
    with pytest.raises(ModelError):
        run([ModelError("down", 502)])


def test_garbage_everywhere_raises():
    with pytest.raises(ModelError):
        run(["nope", "nope", "nope"])


def test_identical_request_is_reused_and_costs_no_call():
    run([GOOD])
    out, calls = run([])           # would raise StopIteration if the model were called
    assert out["reused"] and calls == []


def test_force_skips_the_cache():
    run([GOOD])
    out, calls = run([GOOD], force=True)
    assert not out["reused"] and len(calls) == 1


def test_reused_plan_is_the_same_as_the_fresh_one():
    fresh, _ = run([GOOD])
    reused, _ = run([])
    assert reused["plan"] == fresh["plan"] and reused["scope"] == fresh["scope"]


def test_cache_file_from_the_old_format_is_ignored_not_a_crash():
    run([GOOD])
    for f in tp.CACHE_DIR.glob("*.json"):      # rewrite it the way the old code stored plans: no "value"
        old = json.loads(f.read_text(encoding="utf-8"))
        f.write_text(json.dumps({"plan": old["value"], "model": old["model"], "passed": True}), encoding="utf-8")
    out, calls = run([GOOD])
    assert not out["reused"] and len(calls) == 1


def test_every_model_call_log_line_records_the_scope(monkeypatch):
    logged = []
    monkeypatch.setattr(self_correct, "append_model_call", lambda _id, record: logged.append(record))
    run(["nope", GOOD])
    assert [r["purpose"] for r in logged] == ["generate_test_plan", "repair_test_plan"]
    assert all(r["scope"] == "all visible" for r in logged)


def test_answered_questions_are_not_asked_again():
    plan = {**GOOD, "questions": ["What is the error text?", "Is the name required?"]}
    out, _ = run([plan], answers={"What is the error text?": "Please enter a valid email address."})
    assert out["plan"]["questions"] == ["Is the name required?"]


def test_only_selected_elements_are_sent():
    only_el0 = {"cases": [{**GOOD["cases"][0], "element_ids": ["el_0"]}], "questions": []}
    _, calls = run([only_el0], selection={"goal": "", "element_ids": ["el_0"]})
    text = calls[0][1]["content"]
    assert '"element_id":"el_0"' in text and '"element_id":"el_1"' not in text
