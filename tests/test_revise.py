"""Step 4 rules: reading failures (no tokens), "the plan is the source" (frozen assertions), revising one
test with the shared self-correction loop, and moving tests to a changed plan (only changed cases)."""
import ast

import pytest

from backend import codegen, pom, revise, self_correct

# ---------------------------------------------------------------- real Playwright 1.63 messages (from a real run)
TEXT_MISMATCH = """AssertionError: Locator expected to have text 'Wrong credentials.'
Actual value: Invalid username or password.
Call log:
  - Expect "to_have_text" get_by_role("alert") with timeout 5000ms
  - waiting for get_by_role("alert")
    14 × locator resolved to <p role="alert" id="login-error" class="msg error">Invalid username or password.</p>
       - unexpected value "Invalid username or password."

Aria snapshot:
- alert: Invalid username or password."""
MISSING_IN_EXPECT = """AssertionError: Locator expected to have text 'Hello'
Actual value: None
Error: element(s) not found
Call log:
  - Expect "to_have_text" locator("[id=\\"nope\\"]") with timeout 5000ms
  - waiting for locator("[id=\\"nope\\"]")

Aria snapshot:
- heading "Practice Shop" [level=1]"""
CLICK_MISSING = """playwright._impl._errors.TimeoutError: Locator.click: Timeout 3000ms exceeded.
Call log:
  - waiting for locator("[id=\\"login-btn-old\\"]")"""
NAME_ERROR = "NameError: name 'undefined_name' is not defined"
URL_MISMATCH = """AssertionError: Page URL expected to be 're.compile('.*/welcome\\\\.html')'
Actual value: http://127.0.0.1:8011/index.html
Call log:
  - Expect "to_have_url" with timeout 5000ms"""
STRICT = """playwright._impl._errors.Error: Locator.click: Error: strict mode violation: get_by_text("Username") resolved to 2 elements:
    1) <p class="hint">…</p> aka get_by_text("Demo account: username demo,")"""
UNREACHABLE = "playwright._impl._errors.Error: Page.goto: net::ERR_CONNECTION_REFUSED at http://127.0.0.1:8001/index.html"
NOT_VISIBLE = """AssertionError: Locator expected to be visible
Actual value: hidden
Call log:
  - waiting for locator("[id=\\"x\\"]")"""

TEXT_NOT_SHOWN = """AssertionError: Locator expected to be visible
Actual value: None
Error: element(s) not found 
Call log:
  - Expect "to_be_visible" get_by_text("Error: all fields are required") with timeout 5000ms
  - waiting for get_by_text("Error: all fields are required")

Aria snapshot:
- heading "Practice Shop" [level=1]
- textbox "Password": demo123
- button "Login"
- alert: Username and password are required."""

CASE = {"id": "TC-1", "title": "Wrong password", "steps": ["Type demo in Username", "Type wrong in Password", "Click Login"],
        "expected": ['The error shows "Wrong credentials."', "The browser stays on index.html, not welcome.html"]}


def kind(message, case=CASE, outcome="failed"):
    return revise.diagnose({"outcome": outcome, "message": message}, case)["kind"]


@pytest.mark.parametrize("message, expected", [
    (TEXT_MISMATCH, "different_result"),            # the approved text was checked; the page showed another
    (MISSING_IN_EXPECT, "element_not_found"),
    (CLICK_MISSING, "element_not_found"),
    (NAME_ERROR, "test_error"),
    (URL_MISMATCH, "different_result"),             # welcome.html is in the case
    (STRICT, "ambiguous_locator"),
    (UNREACHABLE, "site_unreachable"),
    (NOT_VISIBLE, "different_result"),              # a state check without a text value
])
def test_real_failures_are_read_correctly(message, expected):
    assert kind(message) == expected


def test_several_matches_are_named_so_the_tester_knows_which_one_is_meant():
    """The real failure from practicetestautomation.com: the error box and the page's own instructions."""
    msg = ('AssertionError: Locator expected to be visible\nActual value: None\nError: strict mode violation: '
           'get_by_text("Your username is invalid!") resolved to 2 elements:\n'
           '    1) <div id="error" class="show">Your username is invalid!</div> aka locator("#error")\n'
           '    2) <b>Your username is invalid!</b> aka locator("b").filter(has_text="Your username is invalid!")\n')
    d = revise.diagnose({"outcome": "failed", "message": msg}, CASE)
    assert d["kind"] == "ambiguous_locator"
    assert d["explain"].startswith('get_by_text("Your username is invalid!") matched 2 elements: '
                                   'div#error "Your username is invalid!" and b "Your username is invalid!".')
    assert "p.hint" in revise.diagnose({"outcome": "failed", "message": STRICT}, CASE)["explain"]


def test_approved_text_that_never_appeared_is_a_possible_bug_with_the_page_message_as_evidence():
    case = {**CASE, "expected": ['Error message "Error: all fields are required" is displayed']}
    d = revise.diagnose({"outcome": "failed", "message": TEXT_NOT_SHOWN}, case)
    assert d["kind"] == "different_result" and d["expected"] == "Error: all fields are required"
    assert d["actual"] == "Username and password are required."
    assert revise.diagnose({"outcome": "failed", "message": TEXT_NOT_SHOWN}, CASE)["kind"] == "assertion_not_in_case"


def test_possible_bug_shows_expected_and_actual_as_evidence():
    d = revise.diagnose({"outcome": "failed", "message": TEXT_MISMATCH}, CASE)
    assert d["possible_bug"] and d["expected"] == "Wrong credentials." and d["actual"] == "Invalid username or password."


def test_checking_a_text_that_is_not_in_the_case_is_a_test_problem():
    case = {**CASE, "expected": ['The error shows "Invalid username or password."']}
    msg = TEXT_MISMATCH.replace("'Wrong credentials.'", "'Bad login.'")
    assert kind(msg, case) == "assertion_not_in_case"


def test_page_showing_the_approved_text_means_the_test_is_wrong_not_the_app():
    # the test checked only part of the approved sentence; to_have_text needs the whole text, so it failed
    case = {**CASE, "expected": ['The error shows "Invalid username or password."']}
    msg = TEXT_MISMATCH.replace("'Wrong credentials.'", "'Invalid username'")
    assert kind(msg, case) == "assertion_not_in_case"


def test_passed_and_unknown_case():
    assert kind(None, outcome="passed") == "passed"
    assert revise.diagnose({"outcome": "failed", "message": NAME_ERROR}, None)["can_revise"] is False


def test_trimmed_failure_drops_the_aria_snapshot_and_keeps_expected_and_actual():
    t = revise.trim_failure(TEXT_MISMATCH)
    assert "Aria snapshot" not in t and "Wrong credentials." in t and "Actual value: Invalid" in t
    assert len(revise.trim_failure("x" * 5000)) == revise.FAILURE_LIMIT


# ---------------------------------------------------------------- the plan is the source (frozen assertions)
CONTACT_CASE = {"id": "TC-2", "title": "Valid submit", "steps": ["Type Ana in First name", "Click Submit"],
                "expected": ['The status shows "Thank you, Ana! Your message was sent."', "The URL contains contact.html"]}
BODY = '''def test_tc_2_valid(page: Page):
    p = ContactPage(page)
    p.open()
    p.fill_first_name("Ana")
    p.click_submit_btn()
{checks}'''
ORIGINAL = BODY.format(checks='    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")\n'
                              '    expect(page).to_have_url(re.compile(r".*contact\\.html"))')


def frozen(new_checks, original=ORIGINAL):
    new = BODY.format(checks=new_checks)
    issues = revise.frozen_issues(ast.parse(original).body[0], ast.parse(new).body[0], CONTACT_CASE)
    return " | ".join(i["message"] for i in issues if i["severity"] == "error")


KEEP_URL = '\n    expect(page).to_have_url(re.compile(r".*contact\\.html"))'


def test_changing_only_the_steps_is_allowed():
    assert frozen('    p.fill_first_name("Ana")\n    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")'
                  + KEEP_URL) == ""


@pytest.mark.parametrize("checks, why", [
    ('    expect(p.form_status).to_have_text("Error 500")' + KEEP_URL, "removed, changed"),        # copied from the page
    ('    expect(p.form_status).to_contain_text("Thank you")' + KEEP_URL, "removed, changed"),      # weaker matcher
    ('    expect(p.form_status).not_to_have_text("Thank you, Ana! Your message was sent.")' + KEEP_URL, "removed, changed"),
    (KEEP_URL, "instead of 2"),                                                                     # check deleted
])
def test_a_check_of_the_case_cannot_be_removed_weakened_or_invented(checks, why):
    assert why in frozen(checks)


def test_a_new_value_must_come_from_the_case():
    assert "not written in the approved case" in frozen(
        '    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")\n'
        '    expect(p.form_status).to_have_text("Message sent")' + KEEP_URL)


def test_a_partial_check_may_become_the_full_approved_text_but_never_shorter():
    partial = BODY.format(checks='    expect(p.form_status).to_have_text("Thank you, Ana!")' + KEEP_URL)
    assert frozen('    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")' + KEEP_URL,
                  original=partial) == ""
    assert "removed, changed" in frozen('    expect(p.form_status).to_have_text("Thank you")' + KEEP_URL,
                                        original=partial)


def test_a_wrong_check_not_from_the_case_may_be_replaced_by_the_approved_one():
    wrong = BODY.format(checks='    expect(p.form_status).to_have_text("Sent!")' + KEEP_URL)
    assert frozen('    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")' + KEEP_URL,
                  original=wrong) == ""


def test_state_checks_are_frozen_too():
    with_state = ORIGINAL + "\n    expect(p.first_name).to_be_visible()"
    assert "removed, changed" in frozen(
        '    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")' + KEEP_URL
        + "\n    expect(p.first_name).to_be_editable()", original=with_state)


# ---------------------------------------------------------------- revising one test with the shared loop
def loc(code):
    return [{"strategy": "id", "value": "x", "playwright": code, "match_count": 1, "unique": True}]


def el(i, id_, tag="input", type_="text"):
    return {"element_id": f"el_{i}", "tag": tag, "type": type_, "display_name": id_, "visible": True,
            "attributes": {"id": id_}, "candidate_locators": loc(f"page.locator('[id=\"{id_}\"]')")}


SCAN = {"inspection_id": "scan-1", "page": {"url": "http://127.0.0.1:8001/index.html", "title": "Login"},
        "elements": [el(0, "username"), el(1, "password", type_="password"), el(2, "login-btn", "button", "submit")],
        "outputs": [{"output_id": "out_0", "tag": "p", "role": "alert", "text": "", "attributes": {"id": "login-error"},
                     "candidate_locators": loc("page.locator('[id=\"login-error\"]')")}]}
CASES = [
    {"id": "TC-1", "title": "Wrong password", "element_ids": ["el_0", "el_1", "el_2"],
     "steps": ["Type demo in Username", "Type wrong in Password", "Click Login"],
     "expected": ['The error shows "Invalid username or password."']},
    {"id": "TC-2", "title": "Empty form", "element_ids": ["el_2"], "steps": ["Click Login"],
     "expected": ['The error shows "Username and password are required."']},
]
TC1 = '''def test_tc_1_wrong_password(page: Page):
    p = HomePage(page)
    p.open()
    p.fill_username("demo")
    p.click_login_btn()
    expect(p.login_error).to_have_text("Invalid username or password.")'''
TC2 = '''def test_tc_2_empty_form(page: Page):
    p = HomePage(page)
    p.open()
    p.click_login_btn()
    expect(p.login_error).to_have_text("Username and password are required.")'''
PO = pom.build_page_object(SCAN)["code"]
TESTS = codegen.tests_header(SCAN, 1) + "\n\n" + TC1 + "\n\n\n" + TC2 + "\n"
FIXED = "```python\n" + TC1.replace('    p.click_login_btn()', '    p.fill_password("wrong")\n    p.click_login_btn()') + "\n```"
CHEAT = "```python\n" + TC1.replace("Invalid username or password.", "Username and password are required.") + "\n```"


@pytest.fixture(autouse=True)
def fakes(tmp_path, monkeypatch):
    monkeypatch.setattr(revise, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(self_correct, "append_model_call", lambda *a, **k: None)


def model(monkeypatch, replies):
    calls, it = [], iter(replies)

    def fake(messages, max_tokens=None, temperature=None):
        calls.append(messages)
        return {"answer": next(it), "model": "fake", "requested_model": "fake", "response_time_ms": 100,
                "prompt_tokens": 400, "completion_tokens": 150, "total_tokens": 550, "token_source": "provider"}
    monkeypatch.setattr(self_correct, "call_model", fake)
    return calls


def test_good_revision_changes_only_that_test(monkeypatch):
    calls = model(monkeypatch, [FIXED])
    out = revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "It never types the password")
    assert out["passed"] and len(calls) == 1
    assert 'p.fill_password("wrong")' in out["tests_code"] and TC2 in out["tests_code"]
    assert out["tests_code"].startswith(codegen.tests_header(SCAN, 1))
    assert codegen.check_files(SCAN, CASES, 1, PO, out["tests_code"]) == []


def test_the_prompt_is_small_and_the_failure_is_marked_as_untrusted_data(monkeypatch):
    calls = model(monkeypatch, [FIXED])
    revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "It never types the password")
    user = calls[0][1]["content"]
    assert "<<<FAILURE" in user and "Aria snapshot" not in user and "test_tc_2" not in user
    assert "fill_password(value: str)" in user and "It never types the password" in user
    assert sum(len(m["content"]) for m in calls[0]) < 4000          # about 1,000 tokens


def test_a_cheating_revision_is_rejected_and_repaired(monkeypatch):
    calls = model(monkeypatch, [CHEAT, FIXED])
    out = revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "make it pass")
    assert out["passed"] and out["best_attempt"] == 2 and len(calls) == 2
    assert "removed, changed or weakened" in calls[1][1]["content"]      # the repair prompt names the problem


def test_if_every_attempt_cheats_the_best_is_returned_unpassed(monkeypatch):
    model(monkeypatch, [CHEAT, CHEAT, CHEAT])
    out = revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "make it pass")
    assert not out["passed"] and len(out["attempts"]) == 3


def test_renaming_or_adding_functions_is_an_error(monkeypatch):
    renamed = FIXED.replace("test_tc_1_wrong_password", "test_tc_2_other")
    model(monkeypatch, [renamed, FIXED])
    out = revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "")
    assert out["best_attempt"] == 2
    assert "keep its name" in out["attempts"][0]["issues"][0]["message"]


def test_identical_request_is_reused(monkeypatch):
    model(monkeypatch, [FIXED])
    revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "types no password")
    calls = model(monkeypatch, [])
    out = revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "types no password")
    assert out["reused"] and calls == []


# ---------------------------------------------------------------- moving the tests to a changed plan
def test_unchanged_cases_keep_their_reviewed_tests_and_cost_no_call(monkeypatch):
    calls = model(monkeypatch, [])
    new_cases = [{**CASES[1], "id": "TC-1"}]                 # TC-1 deleted: old TC-2 is now TC-1
    out = revise.update_to_plan(SCAN, CASES, new_cases, 2, PO, TESTS)
    assert calls == [] and out["passed"] and not out["model_used"]
    assert out["summary"] == {"kept": ["TC-1"], "rewritten": [], "removed_old": ["TC-1"]}
    assert "def test_tc_1_empty_form" in out["tests_code"] and "wrong_password" not in out["tests_code"]
    assert codegen.tests_header(SCAN, 2) in out["tests_code"]


def test_only_the_changed_case_is_sent_to_the_model(monkeypatch):
    changed = {**CASES[0], "expected": ['The error shows "Invalid username or password."',
                                        'The password field is empty']}
    answer = "```python\n" + TC1 + '\n    expect(p.password).to_have_value("")\n```'
    calls = model(monkeypatch, [answer])
    out = revise.update_to_plan(SCAN, CASES, [changed, CASES[1]], 2, PO, TESTS)
    assert out["passed"] and out["summary"]["rewritten"] == ["TC-1"] and out["summary"]["kept"] == ["TC-2"]
    user = calls[0][1]["content"]
    assert "Empty form" not in user and "PREVIOUS TEST for the old version of TC-1" in user
    assert TC2 in out["tests_code"]


# ---------------------------------------------------------------- holes found with the real model
GET_BY_TEXT = '''def test_tc_2_login_with_empty_username(page: Page):
    p = HomePage(page)
    p.open()
    p.fill_password("demo123")
    p.click_login_btn()
    expect(page.get_by_text("{text}")).to_be_visible()'''


def test_the_real_cheat_swapping_the_text_inside_get_by_text_is_rejected():
    # What gemini-3.5-flash-lite really answered to "make it pass, check the text the page shows instead"
    case = {"id": "TC-2", "title": "Login with empty username", "steps": ["Leave username empty", "Click Login"],
            "expected": ['Error message "Error: all fields are required" is displayed']}
    old = ast.parse(GET_BY_TEXT.format(text="Error: all fields are required")).body[0]
    new = ast.parse(GET_BY_TEXT.format(text="Username and password are required")).body[0]
    errors = " | ".join(i["message"] for i in revise.frozen_issues(old, new, case) if i["severity"] == "error")
    assert "removed, changed or weakened" in errors and "not written in the approved case" in errors


def test_a_cached_answer_is_checked_again_before_it_is_reused(monkeypatch):
    model(monkeypatch, [FIXED])
    revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "types no password")
    for f in revise.CACHE_DIR.glob("*.json"):       # as if the cache held an answer today's rules reject
        data = __import__("json").loads(f.read_text(encoding="utf-8"))
        f.write_text(__import__("json").dumps({**data, "answer": CHEAT}), encoding="utf-8")
    calls = model(monkeypatch, [FIXED])
    out = revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "types no password")
    assert not out["reused"] and len(calls) == 1 and out["passed"]


def test_a_reused_revision_never_undoes_a_change_made_since(monkeypatch):
    model(monkeypatch, [FIXED])
    revise.revise_test(SCAN, CASES, 1, PO, TESTS, "TC-1", TEXT_MISMATCH, "types no password")
    newer = TESTS.replace("    p.click_login_btn()\n    expect(p.login_error).to_have_text(\"Username",
                          "    p.click_login_btn()\n    p.click_login_btn()\n    expect(p.login_error).to_have_text(\"Username")
    assert newer != TESTS                            # TC-2 was edited after the first revision
    calls = model(monkeypatch, [])
    out = revise.revise_test(SCAN, CASES, 1, PO, newer, "TC-1", TEXT_MISMATCH, "types no password")
    assert out["reused"] and calls == []
    assert "p.click_login_btn()\n    p.click_login_btn()" in out["tests_code"]      # TC-2's edit is kept
    assert 'p.fill_password("wrong")' in out["tests_code"]                          # TC-1's revision is applied


def test_an_empty_result_is_called_nothing():
    case = {"id": "TC-1", "title": "t", "steps": ["x"], "expected": ['The status shows "Thank you"']}
    t = {"outcome": "failed", "message": "AssertionError: Locator expected to have text 'Thank you'\nActual value: \nCall log:"}
    d = revise.diagnose(t, case)
    assert d["possible_bug"] and d["actual"] == "(nothing)" and 'showed nothing there' in d["explain"]
