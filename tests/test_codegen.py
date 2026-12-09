import ast

import pytest

from backend import codegen, self_correct
from backend.model_client import ModelError


def loc(code):
    return [{"strategy": "id", "value": "x", "playwright": code, "match_count": 1, "unique": True}]


def el(i, id_, tag="input", type_="text"):
    return {"element_id": f"el_{i}", "tag": tag, "type": type_, "display_name": id_, "visible": True,
            "attributes": {"id": id_}, "candidate_locators": loc(f"page.locator('[id=\"{id_}\"]')")}


INSPECTION = {
    "inspection_id": "scan-1", "page": {"url": "http://127.0.0.1:8001/index.html", "title": "Login"},
    "elements": [el(0, "username"), el(1, "password", type_="password"), el(2, "login-btn", "button", "submit")],
    "outputs": [{"output_id": "out_0", "tag": "p", "role": "alert", "text": "",
                 "attributes": {"id": "login-error"}, "candidate_locators": loc("page.locator('[id=\"login-error\"]')")}],
}
CASES = [
    {"id": "TC-1", "title": "Wrong password", "element_ids": ["el_0", "el_1", "el_2"],
     "steps": ["Type demo in Username", "Type wrong in Password", "Click Login"],
     "expected": ['The error shows "Invalid username or password."']},
    {"id": "TC-2", "title": "Empty form", "element_ids": ["el_2"], "steps": ["Click Login"],
     "expected": ['The error shows "Username and password are required."']},
]

HELPERS = '''```python
def login(self, username, password):
    self.fill_username(username)
    self.fill_password(password)
    self.click_login_btn()
```'''
TESTS = '''```python
def test_tc_1_wrong_password(page: Page):
    p = HomePage(page)
    p.open()
    p.login("demo", "wrong")
    expect(p.login_error).to_have_text("Invalid username or password.")


def test_tc_2_empty_form(page: Page):
    p = HomePage(page)
    p.open()
    p.click_login_btn()
    expect(p.login_error).to_have_text("Username and password are required.")
```'''
GOOD = HELPERS + "\n" + TESTS


def reply(text):
    return {"answer": text, "model": "fake", "requested_model": "fake", "response_time_ms": 100,
            "prompt_tokens": 300, "completion_tokens": 200, "total_tokens": 500, "token_source": "provider"}


@pytest.fixture(autouse=True)
def fakes(tmp_path, monkeypatch):
    monkeypatch.setattr(codegen, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(self_correct, "append_model_call", lambda *a, **k: None)


def run(replies, monkeypatch, force=False):
    calls, it = [], iter(replies)

    def fake(messages, max_tokens=None, temperature=None):
        calls.append(messages)
        r = next(it)
        if isinstance(r, Exception):
            raise r
        return reply(r)
    monkeypatch.setattr(self_correct, "call_model", fake)
    return codegen.generate_code(INSPECTION, CASES, 3, force), calls


def check(tests, helpers=""):
    from backend import pom
    base = pom.build_page_object(INSPECTION)
    hs, h_issues = codegen.check_helpers(codegen.split_reply(helpers)[1] if helpers else "", base["members"])
    _, issues = codegen.check_tests(codegen.split_reply(tests)[1], "HomePage", base["members"], hs, CASES)
    return " | ".join(i["message"] for i in h_issues + issues if i["severity"] == "error")


TC2 = codegen.split_reply(TESTS)[1].split("\n\n\n")[1]   # the second test on its own


# ---------------------------------------------------------------- the whole step
def test_good_answer_gives_two_valid_files_in_one_call(monkeypatch):
    out, calls = run([GOOD], monkeypatch)
    assert out["passed"] and len(calls) == 1 and out["helpers"] == ["login"]
    po, tests = out["files"]["pages/home_page.py"], out["files"]["tests/test_home_page.py"]
    assert "def login(self, username, password):" in po and "Helpers suggested by the model" in po
    assert "from pages.home_page import HomePage" in tests and "approved test plan v3" in tests
    ast.parse(po), ast.parse(tests)


def test_prompt_is_small_and_has_no_page_text(monkeypatch):
    _, calls = run([GOOD], monkeypatch)
    user = calls[0][1]["content"]
    assert "login_btn (el_2" in user and "click_login_btn()" in user and "PAGE TEXT" not in user


def test_missing_test_is_repaired_and_the_best_attempt_is_kept(monkeypatch):
    only_tc1 = HELPERS + "\n" + TESTS.split("\n\n\ndef test_tc_2")[0] + "\n```"
    out, calls = run([only_tc1, GOOD], monkeypatch)
    assert out["passed"] and out["best_attempt"] == 2 and "There is no test for TC-2" in calls[1][1]["content"]


def test_best_attempt_wins_even_if_it_is_not_the_last(monkeypatch):
    one_error = HELPERS + "\n" + TESTS.replace("p.click_login_btn()", "p.click_submit()")
    garbage = "sorry, I cannot"
    out, _ = run([garbage, one_error, garbage], monkeypatch)
    assert not out["passed"] and out["best_attempt"] == 2 and out["error_count"] == 1


def test_identical_request_is_reused(monkeypatch):
    run([GOOD], monkeypatch)
    out, calls = run([], monkeypatch)
    assert out["reused"] and calls == []


def test_model_error_first_is_raised(monkeypatch):
    with pytest.raises(ModelError):
        run([ModelError("rate limit", 429)], monkeypatch)


# ---------------------------------------------------------------- the checks
def test_good_code_has_no_errors():
    assert check(TESTS, HELPERS) == ""


@pytest.mark.parametrize("bad_line, expected_error", [
    ("p.page.locator('#login-error').click()", "page object's members"),          # invented locator via p.page
    ("page.locator('#login-error').click()", "page.locator() is not allowed"),
    ("p.click_submit()", "has no member 'click_submit'"),
    ("import os", "do not import"),
    ("open('secrets.txt')", "open is not allowed"),
    ("try:\n        p.click_login_btn()\n    except Exception:\n        pass", "try/except could hide"),
    ("if False:\n        p.click_login_btn()", "an if could skip"),
    ("pytest.skip('later')", "pytest is not allowed"),
])
def test_dangerous_or_weakening_code_is_an_error(bad_line, expected_error):
    code = TC2.replace("    p.click_login_btn()", "    " + bad_line, 1)
    assert expected_error in check(code + "\n\n" + codegen.split_reply(TESTS)[1].split("\n\n\n")[0], HELPERS)


def test_test_without_assertion_is_an_error():
    code = codegen.split_reply(TESTS)[1].replace(
        '    expect(p.login_error).to_have_text("Username and password are required.")', "")
    assert "no expect(...) assertion" in check(code, HELPERS)


def test_missing_and_unknown_cases_are_errors():
    code = codegen.split_reply(TESTS)[1].replace("test_tc_2_", "test_tc_9_")
    errors = check(code, HELPERS)
    assert "no approved case TC-9" in errors and "no test for TC-2" in errors


def test_assertion_text_not_in_the_plan_is_only_a_warning():
    from backend import pom
    code = codegen.split_reply(TESTS)[1].replace("Invalid username or password.", "Something else")
    base = pom.build_page_object(INSPECTION)
    hs, _ = codegen.check_helpers(codegen.split_reply(HELPERS)[1], base["members"])
    _, issues = codegen.check_tests(code, "HomePage", base["members"], hs, CASES)
    assert not [i for i in issues if i["severity"] == "error"]
    assert any("not in the approved case" in i["message"] for i in issues)


@pytest.mark.parametrize("helper, expected_error", [
    ("def login(self, u):\n    self.page.locator('#x').fill(u)", "no locators"),
    ("def login(self, u):\n    import os", "Import"),
    ("def fill_username(self, u):\n    self.fill_password(u)", "same name as an existing"),
    ("def login(self, u):\n    x = u\n    self.fill_username(x)", "Assign"),
])
def test_helpers_may_only_call_existing_methods(helper, expected_error):
    from backend import pom
    _, issues = codegen.check_helpers(helper, pom.build_page_object(INSPECTION)["members"])
    assert expected_error in " ".join(i["message"] for i in issues)
