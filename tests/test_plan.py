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
        loc = {"strategy": "id", "value": name, "playwright": f"page.locator('[id=\"{name}\"]')",
               "match_count": 1, "unique": True}
        return {"element_id": f"el_{i}", "display_name": name, "tag": tag, "type": "text", "visible": True,
                "enabled": True, "attributes": {"id": name}, "constraints": {}, "candidate_locators": [loc]}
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


def run(replies, force=False, selection=None, answers=None, previous=None):
    calls = []
    it = iter(replies)

    def fake(messages, max_tokens=None, temperature=None):
        calls.append(messages)
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return reply(r)
    _monkeypatch.setattr(self_correct, "call_model", fake)   # the shared loop makes the call
    out = tp.generate_plan(inspection(), selection or {"goal": "", "element_ids": []}, "reqs", answers or {}, force, previous or [])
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


def test_issues_are_tagged_with_their_case_for_the_screen():
    """The screen groups issues by case: each case issue carries its number, title and the text without the prefix.
    The whole message is unchanged (the model's repair prompt uses it); plan-wide issues have no case."""
    second = {**plan_of()["cases"][0], "title": "Second case", "element_ids": ["el_99"]}
    plan = {"cases": [plan_of(basis="assumption")["cases"][0], second], "questions": []}
    issues = tp.validate_plan(plan, valid_ids())
    unknown = next(i for i in issues if "unknown element_ids" in i["message"])
    assert unknown["case"] == 2 and unknown["title"] == "Second case"
    assert unknown["message"] == 'Case 2 ("Second case"): ' + unknown["detail"]
    assumption = next(i for i in issues if "is an assumption" in i["message"])
    assert assumption["case"] == 1 and assumption["detail"] == "expected result is an assumption. Please confirm it."
    plan_wide = next(i for i in issues if "no question" in i["message"])
    assert "case" not in plan_wide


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


# ---------------------------------------------------------------- module 2 hardening (2026-12-10)
def test_element_ids_may_be_separated_by_spaces_commas_or_semicolons():
    for typed in ("el_0 el_1", "el_0, el_1", "el_0;el_1", ["el_0 el_1"]):
        assert tp.normalize_case({"element_ids": typed})["element_ids"] == ["el_0", "el_1"], typed


def test_question_sent_as_an_object_becomes_plain_text():
    q = tp.normalize_questions([{"question": "TC-1: Which text?"}, "TC-2: Where?", {"other": "TC-3: x"}])
    assert q == ["TC-1: Which text?", "TC-2: Where?", "TC-3: x"]


def test_case_using_an_element_without_locator_is_a_problem():
    issues = tp.validate_plan(plan_of(element_ids=["el_0"]), valid_ids(), (), {"el_0"})
    assert "no unique locator" in messages(issues)


def test_elements_without_locator_are_left_out_of_the_prompt():
    scan = inspection()
    scan["elements"][2]["candidate_locators"] = []          # e.g. a checkbox with nothing to identify it
    els, scope, left_out = tp.scope_elements(scan, {"element_ids": ["el_0", "el_2"]})
    assert [e["element_id"] for e in els] == ["el_0"] and left_out == ["el_2"]


def test_only_unfindable_elements_selected_gives_a_clear_error():
    scan = inspection()
    for e in scan["elements"]:
        e["candidate_locators"] = []
    with pytest.raises(ValueError, match="unique locator"):
        tp.generate_plan(scan, {"goal": "", "element_ids": ["el_0"]}, "reqs", {})


def test_outputs_are_in_the_prompt():
    scan = inspection()
    scan["outputs"] = [{"output_id": "out_1", "tag": "p", "role": "status", "text": "", "visible": True,
                        "candidate_locators": [{"unique": True, "playwright": "page.locator('[id=\"form-status\"]')"}]}]
    msgs = tp.build_plan_messages(scan, [], "", "reqs", {}, tp.scope_outputs(scan))
    assert '"output_id":"out_1"' in msgs[1]["content"] and '"kind":"status"' in msgs[1]["content"]


def test_fewer_questions_after_the_tester_answered():
    many = {**GOOD, "questions": ["TC-1: a?", "TC-1: b?", "TC-1: c?", "TC-1: d?"]}
    out, _ = run([many])
    assert len(out["plan"]["questions"]) == tp.MAX_QUESTIONS           # first round: 3
    out, calls = run([many], answers={"TC-1: earlier?": "yes"})
    assert len(out["plan"]["questions"]) == tp.MAX_FOLLOWUP_QUESTIONS  # later rounds: 1
    assert "at most 1" in calls[0][1]["content"]


def test_a_field_called_message_is_not_a_message_without_quotes():
    def warnings(e):
        return " ".join(i["message"] for i in tp.validate_plan(plan_of(expected=[e]), valid_ids()))
    assert "does not quote" not in warnings("The Message field (el_0) is empty")      # an element's name
    assert "does not quote" in warnings("An error message appears in the status line (out_1)")
    assert "does not quote" in warnings("The status line (out_1) shows an error message")


def test_observed_basis_must_quote_text_that_is_really_on_the_page():
    seen = tp.observed_corpus({"page": {"text_snapshot": "All fields are required. The email must contain an @."},
                               "elements": [], "outputs": []})
    def errs(expected, steps=("Click Submit",)):
        p = plan_of(expected=[expected], steps=list(steps), basis="observed")
        return messages(tp.validate_plan(p, valid_ids(), (), (), seen))
    assert errs('The status line (out_1) shows "All fields are required."') == ""          # on the page (any case)
    assert "does not appear" in errs('The status line shows "Please enter a valid email address."')  # a guess
    assert errs('The First name field shows "Ana"', steps=['Type "Ana" into First name']) == ""   # typed in a step
    # the same guess is fine when it is honestly labelled as coming from the requirements
    p = plan_of(expected=['Shows "Please enter a valid email address."'], basis="requirement")
    assert messages(tp.validate_plan(p, valid_ids(), (), (), seen)) == ""


def test_observed_text_in_an_output_must_be_what_it_showed_when_scanned():
    scan = {"page": {"text_snapshot": "All fields are required. The email must contain an @ and a domain."},
            "elements": [], "outputs": [{"output_id": "out_1", "text": ""}, {"output_id": "out_0", "text": "Contact us"}]}
    seen, shown = tp.observed_corpus(scan), tp.output_texts(scan)
    def errs(expected, basis="observed"):
        return messages(tp.validate_plan(plan_of(expected=[expected], basis=basis), valid_ids(), (), (), seen, shown))
    # the hint text is on the page, but the status line was EMPTY when scanned: showing it there is a result, not observed
    assert "never observed" in errs('The status line (out_1) shows "The email must contain an @ and a domain."')
    assert errs('The heading (out_0) shows "Contact us"') == ""                       # really there at scan time
    assert errs('The status line (out_1) shows "All fields are required."', basis="requirement") == ""


def test_regenerate_with_answers_sends_the_current_cases_and_reports_dropped_ones():
    previous = [dict(GOOD["cases"][0], id="TC-1"), dict(GOOD["cases"][0], id="TC-2", title="Reset clears the form")]
    out, calls = run([GOOD], answers={"TC-1: which text?": "Thank you"}, previous=previous)
    prompt = calls[0][1]["content"]
    assert "CURRENT PLAN" in prompt and "Reset clears the form" in prompt
    assert out["dropped"] == ["Reset clears the form"]          # the new plan only kept the first case
    out, calls = run([GOOD])                                     # a normal Generate starts fresh
    assert "CURRENT PLAN" not in calls[0][1]["content"] and out["dropped"] == []


def test_a_case_that_still_uses_a_removed_element_cannot_be_approved():
    p = plan_of(steps=["Click [removed: Reset]"])
    msg = messages(tp.validate_plan(p, valid_ids()))
    assert "still uses [removed: Reset], an element that is no longer on the page" in msg
