"""Step 4 through the API: approved plan -> approved code -> run (fake runner) -> feedback -> revision
(saved only if it passes the checks; it cancels the execution approval) -> approve -> rerun only the revised test.
Also: marking a real application bug, and moving the code to a changed plan."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import codegen, revise, run_api, self_correct, storage, versions
from backend.code_api import router as code_router
from backend.plan_api import router as plan_router
from backend.run_api import router as run_router
from test_revise import CHEAT, FIXED, SCAN, TC1, TC2, TEXT_MISMATCH

CASES = [
    {"title": "Wrong password", "type": "negative", "element_ids": ["el_0", "el_1", "el_2"], "basis": "requirement",
     "steps": ["Type demo in Username", "Type wrong in Password", "Click Login"],
     "expected": ['The error shows "Invalid username or password."']},
    {"title": "Empty form", "type": "negative", "element_ids": ["el_2"], "basis": "requirement",
     "steps": ["Click Login"], "expected": ['The error shows "Username and password are required."']},
]
GENERATED = "```python\n# none\n```\n```python\n" + TC1 + "\n\n\n" + TC2 + "\n```"
BASE = "/api/inspections/scan-1"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    monkeypatch.setattr(run_api, "RUNS_DIR", tmp_path / "runs")
    for mod in (codegen, revise):
        monkeypatch.setattr(mod, "CACHE_DIR", tmp_path / f"cache_{mod.__name__}")
    monkeypatch.setattr(self_correct, "append_model_call", lambda *a, **k: None)
    replies = []

    def fake_model(messages, max_tokens=None, temperature=None):
        return {"answer": replies.pop(0), "model": "fake", "requested_model": "fake", "response_time_ms": 10,
                "prompt_tokens": 400, "completion_tokens": 150, "total_tokens": 550, "token_source": "provider"}
    monkeypatch.setattr(self_correct, "call_model", fake_model)
    runs = []

    def fake_runner(run_dir, timeout):          # what the isolated runner would report
        config = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
        runs.append(config)
        tests = [{"nodeid": "tests/test_home_page.py::test_tc_1_wrong_password[chromium]", "case_id": "TC-1",
                  "outcome": "failed", "duration_s": 1.0, "message": TEXT_MISMATCH.replace(
                      "'Wrong credentials.'", "'Invalid username or password.'").replace(
                      "Actual value: Invalid username or password.", "Actual value: Username and password are required."),
                  "details": "", "video": None, "screenshot": None},
                 {"nodeid": "tests/test_home_page.py::test_tc_2_empty_form[chromium]", "case_id": "TC-2",
                  "outcome": "passed", "duration_s": 1.0, "message": None, "details": None}]
        if config["select"]:
            tests = [t for t in tests if t["nodeid"].split("[")[0] in config["select"]]
        return {"exit_code": 1, "execution_time_s": 2.0, "tests": tests, "collection_errors": [],
                "blocked_requests": [], "summary": {"passed": 1, "failed": 1, "error": 0, "skipped": 0}}, ""
    monkeypatch.setattr(run_api, "run_tests", fake_runner)
    storage.INSPECTIONS_DIR.mkdir()
    (storage.INSPECTIONS_DIR / "scan-1.json").write_text(json.dumps({**SCAN, "element_count": 3}), encoding="utf-8")
    app = FastAPI()
    for r in (plan_router, code_router, run_router):
        app.include_router(r)
    client = TestClient(app)

    def approve_plan(cases):
        s = client.put(f"{BASE}/plan", json={"cases": cases}).json()
        assert client.post(f"{BASE}/plan/approve", json={"version": s["version"]}).status_code == 200

    def approve_code():
        s = client.get(f"{BASE}/code").json()
        r = client.post(f"{BASE}/code/approve", json={"versions": {f["name"]: f["version"] for f in s["files"]}})
        assert r.status_code == 200, r.text
    approve_plan(CASES)
    replies.append(GENERATED)
    assert client.post(f"{BASE}/code/generate", json={}).status_code == 200
    approve_code()
    return {"client": client, "replies": replies, "runs": runs, "approve_code": approve_code,
            "approve_plan": approve_plan}


def first_run(env):
    r = env["client"].post(f"{BASE}/runs")
    assert r.status_code == 200, r.text
    return r.json()


def test_each_result_carries_pythons_reading_of_it(env):
    run = first_run(env)
    tc1, tc2 = run["tests"]
    assert tc1["diagnosis"]["kind"] == "different_result" and tc1["diagnosis"]["possible_bug"]
    assert tc2["diagnosis"]["kind"] == "passed"
    assert env["client"].get(f"/api/runs/{run['run_id']}").json()["tests"][0]["diagnosis"]["kind"] == "different_result"


def test_feedback_revision_is_saved_cancels_approval_and_only_the_revised_test_is_rerun(env):
    c, run = env["client"], first_run(env)
    env["replies"].append(FIXED)
    r = c.post(f"/api/runs/{run['run_id']}/revise", json={"case_id": "TC-1", "feedback": "It never types the password"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["revision"]["passed"] and out["saved"]["version"] == 2
    assert '+    p.fill_password("wrong")' in out["diff"]["diff"] and out["diff"]["removed"] == 0
    code = c.get(f"{BASE}/code").json()
    assert code["approval"] is None                                  # the new version must be reviewed again (G3)
    assert c.post(f"{BASE}/runs").status_code == 400                 # nothing runs before that
    env["approve_code"]()
    assert c.get(f"{BASE}/rerun-candidates").json() == {"cases": ["TC-1"], "since_run": run["run_id"]}
    rerun = c.post(f"{BASE}/runs", json={"cases": ["TC-1"]}).json()
    assert env["runs"][-1]["select"] == ["tests/test_home_page.py::test_tc_1_wrong_password"]
    assert rerun["selected_cases"] == ["TC-1"] and [t["case_id"] for t in rerun["tests"]] == ["TC-1"]
    fb = c.get(f"/api/runs/{run['run_id']}").json()["feedback"]
    assert fb[0]["action"] == "revise" and fb[0]["saved_version"] == 2 and fb[0]["diagnosis"] == "different_result"


def test_a_revision_that_breaks_the_rules_is_shown_but_never_saved(env):
    c, run = env["client"], first_run(env)
    env["replies"] += [CHEAT, CHEAT, CHEAT]
    out = c.post(f"/api/runs/{run['run_id']}/revise", json={"case_id": "TC-1", "feedback": "make it pass"}).json()
    assert not out["revision"]["passed"] and out["saved"] is None
    assert c.get(f"{BASE}/code").json()["files"][1]["version"] == 1   # the approved test is untouched
    assert c.get(f"{BASE}/code").json()["approval"] is not None


def test_marking_an_application_bug_records_evidence_and_changes_no_code(env):
    c, run = env["client"], first_run(env)
    r = c.post(f"/api/runs/{run['run_id']}/verdict", json={"case_id": "TC-1", "note": "Wrong message on the page"})
    fb = r.json()["feedback"][0]
    assert fb["action"] == "app_bug" and fb["expected"] == "Invalid username or password."
    assert fb["actual"] == "Username and password are required."
    assert c.get(f"{BASE}/code").json()["files"][1]["version"] == 1
    assert c.post(f"/api/runs/{run['run_id']}/verdict", json={"case_id": "TC-2"}).status_code == 400   # it passed


def test_rerun_of_unknown_cases_and_passed_tests_without_feedback_are_refused(env):
    c, run = env["client"], first_run(env)
    assert c.post(f"{BASE}/runs", json={"cases": ["TC-9"]}).status_code == 400
    assert c.post(f"/api/runs/{run['run_id']}/revise", json={"case_id": "TC-2"}).status_code == 400
    assert c.post(f"/api/runs/{run['run_id']}/revise", json={"case_id": "TC-1; rm"}).status_code == 422


def test_after_a_plan_change_only_the_changed_case_is_rewritten(env):
    c = env["client"]
    changed = [CASES[0], {**CASES[1], "title": "Empty form shows the required message"}]
    env["approve_plan"](changed)
    code = c.get(f"{BASE}/code").json()
    assert code["plan_outdated"] and not code["can_approve"]
    assert c.post(f"/api/runs/r20261209-000000/revise", json={"case_id": "TC-1"}).status_code == 404
    env["replies"].append("```python\n" + TC2.replace("test_tc_2_empty_form", "test_tc_2_empty_form_message") + "\n```")
    out = c.post(f"{BASE}/code/update", json={}).json()
    assert out["updated"] and out["update"]["summary"]["kept"] == ["TC-1"]
    assert out["update"]["summary"]["rewritten"] == ["TC-2"]
    assert out["meta"]["plan_version"] == 2 and not out["plan_outdated"] and out["issues"] == []
    assert c.post(f"{BASE}/code/update", json={}).status_code == 400   # already up to date


def test_a_revision_identical_to_the_current_test_is_reported_as_no_change(env):
    c, run = env["client"], first_run(env)
    env["replies"].append("```python\n" + TC1 + "\n```")          # the model gives the test back unchanged
    out = c.post(f"/api/runs/{run['run_id']}/revise", json={"case_id": "TC-1", "feedback": "make it pass"}).json()
    assert out["revision"]["passed"] and out["saved"] is None and out["diff"] is None
    assert c.get(f"{BASE}/code").json()["approval"] is not None        # nothing changed, the approval stands
    fb = c.get(f"/api/runs/{run['run_id']}").json()["feedback"][0]
    assert fb["unchanged"] and fb["saved_version"] is None


def test_a_cheat_that_is_refused_and_then_dropped_is_reported_as_refused(env):
    c, run = env["client"], first_run(env)
    env["replies"] += [CHEAT, "```python\n" + TC1 + "\n```"]       # cheats, is caught, then gives the test back
    out = c.post(f"/api/runs/{run['run_id']}/revise", json={"case_id": "TC-1", "feedback": "make it pass"}).json()
    assert out["revision"]["passed"] and out["saved"] is None and out["refused"]
    fb = c.get(f"/api/runs/{run['run_id']}").json()["feedback"][0]
    assert fb["refused"] and fb["unchanged"]


def test_recorded_bugs_are_listed_and_a_later_identical_failure_says_so(env):
    c, run = env["client"], first_run(env)
    c.post(f"/api/runs/{run['run_id']}/verdict", json={"case_id": "TC-1", "note": "Wrong message"})
    bugs = c.get(f"{BASE}/bugs").json()
    assert [(b["case_id"], b["run_id"], b["note"]) for b in bugs] == [("TC-1", run["run_id"], "Wrong message")]
    assert run["tests"][0].get("known_bug") is None                   # the first time, nothing was recorded yet
    later = c.post(f"{BASE}/runs").json()
    assert later["tests"][0]["known_bug"]["run_id"] == run["run_id"]  # same case, same expected and actual
    assert later["tests"][1].get("known_bug") is None                 # TC-2 passed
