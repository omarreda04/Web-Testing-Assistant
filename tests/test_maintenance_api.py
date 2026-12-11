"""Maintenance through the API with the real v1/v2 contact-page scans: approved plan + code on v1 ->
rescan (v2) -> report -> gate G4 -> the plan, page object and tests move to v2 -> G3 again -> rerun affected."""
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import codegen, maintenance_api, run_api, self_correct, storage, versions
from backend.code_api import router as code_router
from backend.maintenance_api import router as maintenance_router
from backend.plan_api import router as plan_router
from backend.run_api import router as run_router

FIX = Path(__file__).resolve().parent / "fixtures"
CASES = [
    {"title": "Empty form shows an error", "type": "negative", "element_ids": ["el_4"], "basis": "requirement",
     "steps": ["Click Submit"], "expected": ['The status shows "All fields are required."']},
    {"title": "Reset clears the form", "type": "ui", "element_ids": ["el_1", "el_5"], "basis": "requirement",
     "steps": ["Type Ana in First name", "Click Reset"], "expected": ['First name has the value ""']},
    {"title": "Valid message is sent", "type": "positive", "element_ids": ["el_1", "el_2", "el_3", "el_4"],
     "basis": "requirement", "steps": ["Type Ana, ana@example.com and Hello", "Click Submit"],
     "expected": ['The status shows "Thank you, Ana! Your message was sent."']},
]
TESTS = '''```python
# none
```
```python
def test_tc_1_empty_form(page: Page):
    p = ContactPage(page)
    p.open()
    p.click_submit_btn()
    expect(p.form_status).to_have_text("All fields are required.")


def test_tc_2_reset(page: Page):
    p = ContactPage(page)
    p.open()
    p.fill_first_name("Ana")
    p.click_reset_btn()
    expect(p.first_name).to_have_value("")


def test_tc_3_valid(page: Page):
    p = ContactPage(page)
    p.open()
    p.fill_first_name("Ana")
    p.fill_email("ana@example.com")
    p.fill_message("Hello")
    p.click_submit_btn()
    expect(p.form_status).to_have_text("Thank you, Ana! Your message was sent.")
```'''


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    monkeypatch.setattr(run_api, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(codegen, "CACHE_DIR", tmp_path / "code_cache")
    monkeypatch.setattr(maintenance_api, "CACHE_DIR", tmp_path / "m_cache")
    monkeypatch.setattr(self_correct, "append_model_call", lambda *a, **k: None)
    replies = [TESTS]
    monkeypatch.setattr(self_correct, "call_model", lambda messages, max_tokens=None, temperature=None: {
        "answer": replies.pop(0), "model": "fake", "requested_model": "fake", "response_time_ms": 10,
        "prompt_tokens": 300, "completion_tokens": 60, "total_tokens": 360, "token_source": "provider"})
    storage.INSPECTIONS_DIR.mkdir()
    for v in ("v1", "v2"):
        (storage.INSPECTIONS_DIR / f"{v}-contact.json").write_bytes((FIX / f"scan_{v}_contact.json").read_bytes())
    app = FastAPI()
    for r in (plan_router, code_router, run_router, maintenance_router):
        app.include_router(r)
    c = TestClient(app)
    s = c.put("/api/inspections/v1-contact/plan", json={"cases": CASES}).json()
    assert c.post("/api/inspections/v1-contact/plan/approve", json={"version": s["version"]}).status_code == 200
    code = c.post("/api/inspections/v1-contact/code/generate", json={}).json()
    assert code["issues"] == [], code["issues"]
    c.post("/api/inspections/v1-contact/code/approve",
           json={"versions": {f["name"]: f["version"] for f in code["files"]}})
    return {"c": c, "replies": replies}


def report(c):
    r = c.get("/api/inspections/v2-contact/maintenance").json()
    assert r["available"], r
    return r, {i["old_id"]: i for i in r["items"]}


def test_report_shows_which_cases_and_tests_each_change_affects(env):
    r, by = report(env["c"])
    assert r["summary"] == {"unchanged": 6, "repair": 0, "ambiguous": 1, "removed": 1, "new": 3}
    assert by["el_4"]["used_by_cases"] == ["TC-1", "TC-3"] and by["el_4"]["used_by_tests"] == ["TC-1", "TC-3"]
    assert by["el_5"]["used_by_cases"] == ["TC-2"] and by["el_5"]["used_by_tests"] == ["TC-2"]
    assert env["c"].get("/api/inspections/v1-contact/maintenance").json()["available"] is False


def test_g4_moves_everything_to_the_new_scan_and_execution_must_be_approved_again(env):
    c = env["c"]
    r, _ = report(c)
    out = c.post("/api/inspections/v2-contact/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_4": "el_5", "el_5": None}, "delete_cases": ["TC-2"]}).json()
    assert out["applied"] and out["log"]["case_numbers"] == {"TC-1": "TC-1", "TC-3": "TC-2"}
    assert out["log"]["affected_tests"] == ["TC-1", "TC-2"] and out["log"]["plan_approval_carried"]
    po_diff = out["diffs"]["pages/contact_page.py"]["diff"]
    assert "+        self.submit_btn = page.locator('[id=\"send-msg\"]')" in po_diff and "-    def click_reset_btn" in po_diff
    plan = c.get("/api/inspections/v2-contact/plan").json()
    assert plan["plan_inspection_id"] == "v2-contact" and plan["approval"]["via"].startswith("maintenance G4")
    assert [x["element_ids"] for x in plan["plan"]["cases"]] == [["el_5"], ["el_1", "el_2", "el_3", "el_5"]]
    assert [x["expected"] for x in plan["plan"]["cases"]] == [CASES[0]["expected"], CASES[2]["expected"]]   # texts kept
    code = c.get("/api/inspections/v2-contact/code").json()
    assert code["issues"] == [] and code["can_approve"] and code["approval"] is None          # G3 again
    tests = code["files"][1]["content"]
    assert "def test_tc_2_valid" in tests and "reset" not in tests
    assert c.post("/api/inspections/v2-contact/runs").status_code == 400          # nothing runs before G3


def test_g4_carries_the_goal_and_elements_to_the_new_scan(env):
    c = env["c"]
    storage.save_selection("v1-contact", "Test submit and reset.", ["el_1", "el_4", "el_5"])
    r, _ = report(c)
    c.post("/api/inspections/v2-contact/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_4": "el_5", "el_5": None}, "delete_cases": ["TC-2"]})
    sel = storage.load_selection("v2-contact")
    assert sel["goal"] == "Test submit and reset." and sel["element_ids"] == ["el_1", "el_5"]   # Submit moved, Reset gone


def test_rerun_candidates_include_tests_that_use_a_repaired_locator(env, monkeypatch):
    c = env["c"]
    monkeypatch.setattr(run_api, "run_tests", lambda run_dir, timeout: (
        {"exit_code": 0, "execution_time_s": 1, "tests": [], "collection_errors": [], "blocked_requests": [],
         "summary": {}}, ""))
    assert c.post("/api/inspections/v1-contact/runs").status_code == 200          # a run on v1 first
    r, _ = report(c)
    c.post("/api/inspections/v2-contact/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_4": "el_5", "el_5": None}, "delete_cases": ["TC-2"]})
    code = c.get("/api/inspections/v2-contact/code").json()
    c.post("/api/inspections/v2-contact/code/approve", json={"versions": {f["name"]: f["version"] for f in code["files"]}})
    assert c.get("/api/inspections/v2-contact/rerun-candidates").json()["cases"] == ["TC-1", "TC-2"]


def test_keeping_a_case_that_needs_a_removed_element_saves_it_as_a_visible_problem(env):
    c = env["c"]
    r, _ = report(c)
    out = c.post("/api/inspections/v2-contact/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_4": "el_6", "el_5": None}}).json()
    assert out["log"]["kept_cases_needing_a_fix"] == ["TC-2"] and not out["log"]["plan_approval_carried"]
    code = c.get("/api/inspections/v2-contact/code").json()
    assert not code["can_approve"] and any("TC-2" in i["message"] for i in code["issues"] if i["severity"] == "error")


def test_g4_refuses_missing_decisions_wrong_choices_stale_reports_and_unrelated_deletions(env):
    c = env["c"]
    r, _ = report(c)
    url = "/api/inspections/v2-contact/maintenance/apply"
    assert c.post(url, json={"report_id": r["report_id"], "decisions": {"el_4": "el_5"}}).status_code == 400
    assert c.post(url, json={"report_id": r["report_id"], "decisions": {"el_4": "el_1", "el_5": None}}).status_code == 400
    assert c.post(url, json={"report_id": "old", "decisions": {"el_4": "el_5", "el_5": None}}).status_code == 409
    assert c.post(url, json={"report_id": r["report_id"], "decisions": {"el_4": "el_5", "el_5": None},
                             "delete_cases": ["TC-3"]}).status_code == 400
    assert c.get("/api/inspections/v1-contact/plan").json()["version"] == 1            # nothing was saved


def test_the_models_opinion_is_only_advice_and_must_name_a_candidate(env):
    c = env["c"]
    env["replies"] += ['{"choice": "el_1", "reason": "x"}',
                       '{"choice": "el_5", "reason": "Send message is the main submit button, like Submit."}']
    out = c.post("/api/inspections/v2-contact/maintenance/opinion", json={"old_id": "el_4"}).json()
    assert out["choice"] == "el_5" and out["best_attempt"] == 2 and out["totals"]["calls"] == 2
    assert c.post("/api/inspections/v2-contact/maintenance/opinion", json={"old_id": "el_1"}).status_code == 400
    r, _ = report(c)
    assert r["summary"]["ambiguous"] == 1          # still the tester's decision: nothing was applied


def test_g4_plan_diff_shows_only_real_changes(env):
    c = env["c"]
    r, _ = report(c)
    c.post("/api/inspections/v2-contact/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_4": "el_5", "el_5": None}, "delete_cases": ["TC-2"]})
    suite = versions.suite_id_for_url(storage.load_inspection("v2-contact")["page"]["url"])
    text = versions.get_version(suite, "test_plan.json")["content"]
    cases = json.loads(text)["cases"]
    assert all(list(x)[0] == "id" for x in cases)          # the same field order as every other plan save


def test_g4_moves_the_plan_even_when_no_element_id_changed(env):
    """Login page v1 -> v2: only the ids of Password and Login changed, so every element keeps its number and the
    moved plan text is identical to the current one. It must still move to the new scan (it once failed with
    "The plan changed while applying", because identical content was not saved again)."""
    c = env["c"]
    for v in ("v1", "v2"):
        (storage.INSPECTIONS_DIR / f"{v}-login.json").write_bytes((FIX / f"scan_{v}_index.json").read_bytes())
    case = {"title": "Valid login", "type": "positive", "element_ids": ["el_1", "el_2", "el_3"], "basis": "requirement",
            "steps": ["Type demo in Username", "Type secret in Password", "Click Login"],
            "expected": ["The browser goes to welcome.html"]}
    s = c.put("/api/inspections/v1-login/plan", json={"cases": [case]}).json()
    assert c.post("/api/inspections/v1-login/plan/approve", json={"version": s["version"]}).status_code == 200
    r = c.get("/api/inspections/v2-login/maintenance").json()
    assert r["summary"]["repair"] == 2, r["summary"]
    out = c.post("/api/inspections/v2-login/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_2": "el_2", "el_3": "el_3"}, "delete_cases": []})
    assert out.status_code == 200, out.json()
    plan = c.get("/api/inspections/v2-login/plan").json()
    assert plan["plan_inspection_id"] == "v2-login" and plan["version"] == s["version"] + 1
    assert plan["approval"] and plan["approval"]["plan_version"] == plan["version"]          # approval carried
    assert c.get("/api/inspections/v2-login/maintenance").json()["available"] is False    # nothing left to maintain
