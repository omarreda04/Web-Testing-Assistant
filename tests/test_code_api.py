"""Gate G3: generate code from the approved plan, review/edit it (checked), approve exact versions."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import codegen, self_correct, storage, versions
from backend.code_api import router as code_router
from backend.plan_api import router as plan_router


def loc(code):
    return [{"strategy": "id", "value": "x", "playwright": code, "match_count": 1, "unique": True}]


def el(i, id_, tag="input", type_="text"):
    return {"element_id": f"el_{i}", "tag": tag, "type": type_, "display_name": id_, "visible": True,
            "enabled": True, "attributes": {"id": id_}, "constraints": {},
            "candidate_locators": loc(f"page.locator('[id=\"{id_}\"]')")}


SCAN = {"inspection_id": "scan-1", "page": {"url": "http://127.0.0.1:8001/index.html", "title": "Login"},
        "elements": [el(0, "username"), el(1, "password", type_="password"), el(2, "login-btn", "button", "submit")],
        "outputs": [{"output_id": "out_0", "tag": "p", "role": "alert", "text": "", "attributes": {"id": "login-error"},
                     "candidate_locators": loc("page.locator('[id=\"login-error\"]')")}],
        "element_count": 3}
CASES = [{"title": "Wrong password", "type": "negative", "element_ids": ["el_0", "el_1", "el_2"],
          "steps": ["Type demo in Username", "Type wrong in Password", "Click Login"],
          "expected": ['The error shows "Invalid username or password."'], "basis": "requirement"}]
ANSWER = '''```python
# none
```
```python
def test_tc_1_wrong_password(page: Page):
    p = HomePage(page)
    p.open()
    p.fill_username("demo")
    p.fill_password("wrong")
    p.click_login_btn()
    expect(p.login_error).to_have_text("Invalid username or password.")
```'''
BASE = "/api/inspections/scan-1"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    monkeypatch.setattr(codegen, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(self_correct, "append_model_call", lambda *a, **k: None)
    monkeypatch.setattr(self_correct, "call_model", lambda messages, max_tokens=None, temperature=None: {
        "answer": ANSWER, "model": "fake", "requested_model": "fake", "response_time_ms": 10, "prompt_tokens": 1,
        "completion_tokens": 1, "total_tokens": 2, "token_source": "provider"})
    storage.INSPECTIONS_DIR.mkdir()
    (storage.INSPECTIONS_DIR / "scan-1.json").write_text(json.dumps(SCAN), encoding="utf-8")
    app = FastAPI()
    app.include_router(plan_router)
    app.include_router(code_router)
    return TestClient(app)


def approve_plan(c):
    v = c.put(f"{BASE}/plan", json={"cases": CASES}).json()["version"]
    assert c.post(f"{BASE}/plan/approve", json={"version": v}).status_code == 200


def generated(c):
    approve_plan(c)
    r = c.post(f"{BASE}/code/generate", json={})
    assert r.status_code == 200, r.text
    return r.json()


def files(state):
    return {f["name"]: f for f in state["files"]}


def test_code_needs_an_approved_plan(client):
    client.put(f"{BASE}/plan", json={"cases": CASES})
    r = client.post(f"{BASE}/code/generate", json={})
    assert r.status_code == 400 and "Approve the test plan first" in r.json()["detail"]


def test_generated_code_is_versioned_checked_and_approvable(client):
    s = generated(client)
    assert set(files(s)) == {"pages/home_page.py", "tests/test_home_page.py"}
    assert files(s)["pages/home_page.py"]["source"] == "python" and files(s)["tests/test_home_page.py"]["source"] == "model"
    assert [i for i in s["issues"] if i["severity"] == "error"] == [] and s["can_approve"]
    versions_on_screen = {n: f["version"] for n, f in files(s).items()}
    a = client.post(f"{BASE}/code/approve", json={"versions": versions_on_screen}).json()
    assert a["approval"]["versions"] == versions_on_screen and a["approval"]["plan_version"] == 1


def test_a_dangerous_edit_is_saved_but_blocks_approval(client):
    s = generated(client)
    tests = files(s)["tests/test_home_page.py"]["content"].replace(
        '    p.click_login_btn()', '    p.click_login_btn()\n    open("C:/secret.txt")')
    s = client.put(f"{BASE}/code", json={"files": {"tests/test_home_page.py": tests}}).json()
    assert files(s)["tests/test_home_page.py"]["version"] == 2 and not s["can_approve"]
    r = client.post(f"{BASE}/code/approve", json={"versions": {n: f["version"] for n, f in files(s).items()}})
    assert r.status_code == 400 and "open is not allowed" in r.json()["detail"]


def test_an_unobserved_locator_in_the_page_object_is_an_error(client):
    s = generated(client)
    po = files(s)["pages/home_page.py"]["content"].replace("[id=\"login-btn\"]", "#made-up")
    s = client.put(f"{BASE}/code", json={"files": {"pages/home_page.py": po}}).json()
    assert any("did not match exactly one element" in i["message"] for i in s["issues"])


def test_changing_the_target_url_is_an_error(client):
    s = generated(client)
    po = files(s)["pages/home_page.py"]["content"].replace("http://127.0.0.1:8001/index.html", "https://evil.example/")
    s = client.put(f"{BASE}/code", json={"files": {"pages/home_page.py": po}}).json()
    assert any("approved target" in i["message"] for i in s["issues"])


def test_an_edit_after_approval_cancels_it(client):
    s = generated(client)
    client.post(f"{BASE}/code/approve", json={"versions": {n: f["version"] for n, f in files(s).items()}})
    tests = files(s)["tests/test_home_page.py"]["content"] + "\n# reviewed\n"
    s = client.put(f"{BASE}/code", json={"files": {"tests/test_home_page.py": tests}}).json()
    assert s["approval"] is None


def test_a_newer_plan_makes_the_code_outdated(client):
    s = generated(client)
    client.put(f"{BASE}/plan", json={"cases": CASES + [{**CASES[0], "title": "Another case"}]})
    s = client.get(f"{BASE}/code").json()
    assert s["plan_outdated"] and not s["can_approve"]


def test_approving_an_unchanged_model_plan_creates_no_new_version(client):
    # the model's plan stores "id" first; the tester's save used to add it last: same plan, different text, new version
    from backend import plan_api, versions
    suite = versions.suite_id_for_url(SCAN["page"]["url"])
    model_case = {"id": "TC-1", **CASES[0]}
    versions.save_version(suite, plan_api.PLAN, plan_api._content({"cases": [model_case], "questions": []}, "", {}),
                          "model", "generated", "scan-1")
    r = client.post(f"{BASE}/plan/approve", json={"version": 1})
    assert r.status_code == 200
    v = client.put(f"{BASE}/plan", json={"cases": CASES}).json()["version"]      # approve saves what is on screen
    assert v == 1                                                                 # identical: still v1


def test_approving_after_answering_creates_no_new_version(client):
    # after "Regenerate with my answers" the answered question is stored only under answers; the page sends it back
    # in questions too (it shows answered questions with their answer): same plan, must stay the same version
    from backend import plan_api, versions
    q = "TC-1: Which text is shown?"
    suite = versions.suite_id_for_url(SCAN["page"]["url"])
    versions.save_version(suite, plan_api.PLAN, plan_api._content({"cases": [{"id": "TC-1", **CASES[0]}],
                          "questions": []}, "", {q: "yes"}), "model", "generated", "scan-1")
    v = client.put(f"{BASE}/plan", json={"cases": CASES, "questions": [q], "answers": {q: "yes"}}).json()["version"]
    assert v == 1
    # an emptied answer makes the question open again: that IS a change
    v = client.put(f"{BASE}/plan", json={"cases": CASES, "questions": [q], "answers": {}}).json()
    assert v["version"] == 2 and v["plan"]["questions"] == [q]


def test_a_newer_approved_plan_cancels_the_execution_approval(client):
    approve_plan(client)
    d = client.post(f"{BASE}/code/generate", json={}).json()
    d = client.post(f"{BASE}/code/approve", json={"versions": {f["name"]: f["version"] for f in d["files"]}}).json()
    assert d["approval"]
    changed = [dict(CASES[0], title="Wrong password again")]
    v = client.put(f"{BASE}/plan", json={"cases": changed}).json()["version"]
    client.post(f"{BASE}/plan/approve", json={"version": v})
    d = client.get(f"{BASE}/code").json()
    assert d["plan_outdated"] and d["approval"] is None          # no green badge for code of an older plan


def test_code_of_an_unapproved_plan_points_to_the_plan_first(client):
    approve_plan(client)
    d = client.post(f"{BASE}/code/generate", json={}).json()
    client.put(f"{BASE}/plan", json={"cases": [dict(CASES[0], title="Edited, not approved")]})
    d = client.get(f"{BASE}/code").json()
    assert d["plan_unapproved"] and not d["can_approve"]
    r = client.post(f"{BASE}/code/approve", json={"versions": {f["name"]: f["version"] for f in d["files"]}})
    assert "The test plan is not approved" in r.json()["detail"]
