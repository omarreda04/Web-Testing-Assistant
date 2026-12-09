"""Version history, diff and restore (step 6), on top of the real v1 -> v2 maintenance flow of test_maintenance_api."""
import json

import pytest

from backend import history_api, storage
from backend.history_api import router as history_router
from test_maintenance_api import env as maintenance_env  # noqa: F401  (pytest fixture)

PLAN, PO, TESTS = "test_plan.json", "pages/contact_page.py", "tests/test_contact_page.py"


@pytest.fixture()
def env(maintenance_env, monkeypatch, tmp_path):
    c = maintenance_env["c"]
    c.app.include_router(history_router)
    monkeypatch.setattr(storage, "MODEL_CALLS_DIR", tmp_path / "calls")
    return maintenance_env


def maintain(c):
    r = c.get("/api/inspections/v2-contact/maintenance").json()
    out = c.post("/api/inspections/v2-contact/maintenance/apply", json={
        "report_id": r["report_id"], "decisions": {"el_4": "el_5", "el_5": None}, "delete_cases": ["TC-2"]})
    assert out.status_code == 200


def hist(c, scan="v2-contact"):
    h = c.get(f"/api/inspections/{scan}/history").json()
    return h, {f["name"]: {v["version"]: v for v in f["versions"]} for f in h["files"]}


def test_history_lists_every_version_with_who_made_it_and_what_was_approved(env):
    c = env["c"]
    maintain(c)
    h, files = hist(c)
    assert [v["source"] for v in files[TESTS].values()] == ["repair", "model"]
    assert files[PLAN][1]["approved"] and files[TESTS][1]["approved"]          # v1 was approved and could run
    assert files[PLAN][2]["current"] and not files[TESTS][2]["approved"]       # after maintenance: G3 again
    kinds = [(p["kind"], p["inspection_id"]) for p in h["points"]]
    assert ("execution", "v1-contact") in kinds and ("plan", "v2-contact") in kinds


def test_one_file_cannot_go_back_to_another_scan(env):
    c = env["c"]
    maintain(c)
    _, files = hist(c)
    assert not files[PO][1]["can_restore"] and "another scan" in files[PO][1]["why_not"]
    r = c.post("/api/inspections/v2-contact/history/restore", json={"name": PO, "version": 1})
    assert r.status_code == 400 and "restore a point" in r.json()["detail"]
    for name in ("plan_approval.json", "code_approval.json", "code_meta.json"):       # approvals can never be written
        assert c.post("/api/inspections/v2-contact/history/restore", json={"name": name, "version": 1}).status_code == 400


def test_restoring_the_point_before_maintenance_brings_back_a_consistent_state_without_approvals(env):
    c = env["c"]
    maintain(c)
    h, _ = hist(c)
    point = next(p for p in h["points"] if p["kind"] == "execution" and p["inspection_id"] == "v1-contact")
    r = c.post("/api/inspections/v2-contact/history/restore-point",
               json={"kind": "execution", "approval_version": point["approval_version"]}).json()
    assert r["inspection_id"] == "v1-contact" and r["restored"] == {PLAN: 3, PO: 3, TESTS: 3}
    plan = c.get("/api/inspections/v1-contact/plan").json()
    code = c.get("/api/inspections/v1-contact/code").json()
    assert plan["plan_inspection_id"] == "v1-contact" and len(plan["plan"]["cases"]) == 3 and plan["approval"] is None
    assert code["issues"] == [] and code["approval"] is None and code["meta"]["plan_version"] == 3
    assert "click_reset_btn" in code["files"][0]["content"]                       # the v1 page object is back
    assert c.post("/api/inspections/v1-contact/runs").status_code == 400          # nothing runs without approval
    # approving again works, and maintenance to v2 is offered again
    assert c.post("/api/inspections/v1-contact/plan/approve", json={"version": 3}).status_code == 200
    code = c.get("/api/inspections/v1-contact/code").json()
    assert code["can_approve"], code["issues"]
    assert c.get("/api/inspections/v2-contact/maintenance").json()["summary"]["ambiguous"] == 1
    _, files = hist(c, "v1-contact")
    assert files[TESTS][3]["source"] == "restore" and files[TESTS][3]["restored_from"] == 1


def test_one_file_restore_on_the_same_scan_with_its_diff(env):
    c = env["c"]
    code = c.get("/api/inspections/v1-contact/code").json()
    tests = code["files"][1]["content"].replace('fill_first_name("Ana")\n    p.click_reset', 'fill_first_name("Bo")\n    p.click_reset')
    assert c.put("/api/inspections/v1-contact/code", json={"files": {TESTS: tests}}).status_code == 200
    r = c.post("/api/inspections/v1-contact/history/restore", json={"name": TESTS, "version": 1}).json()
    assert r["restored"]["version"] == 3 and r["diff"]["added"] == 1 and r["diff"]["removed"] == 1
    code = c.get("/api/inspections/v1-contact/code").json()
    assert code["files"][1]["version"] == 3 and code["approval"] is None          # approve execution again
    d = c.get("/api/inspections/v1-contact/history/diff", params={"name": TESTS, "a": 1, "b": 3}).json()
    assert d["identical"]
    r = c.post("/api/inspections/v1-contact/history/restore", json={"name": TESTS, "version": 3})
    assert r.status_code == 400 and "current" in r.json()["detail"]


def test_page_level_usage_counts_every_scan_and_keeps_reused_results_apart(env):
    c = env["c"]
    call = {"called_at": "2026-12-09T10:00:00", "purpose": "generate_tests", "model": "m", "prompt_tokens": 100,
            "completion_tokens": 20, "response_time_ms": 1000, "token_source": "provider"}
    storage.append_model_call("v1-contact", call)
    storage.append_model_call("v2-contact", {**call, "called_at": "2026-12-09T11:00:00", "response_time_ms": 3000})
    storage.append_model_call("v2-contact", {**call, "called_at": "2026-12-09T12:00:00", "reused": True, "response_time_ms": 0})
    u = c.get("/api/inspections/v2-contact/history").json()["usage"]
    assert (u["fresh_calls"], u["reused_results"], u["average_response_ms"]) == (2, 1, 2000)
    assert u["prompt_tokens"] == 200 and u["calls"][0]["reused"] and u["calls"][-1]["inspection_id"] == "v1-contact"


def test_after_a_point_restore_the_old_tests_version_can_be_restored_too_and_still_passes_the_checks(env):
    c = env["c"]
    maintain(c)
    h, _ = hist(c)
    point = next(p for p in h["points"] if p["kind"] == "execution" and p["inspection_id"] == "v1-contact")
    c.post("/api/inspections/v2-contact/history/restore-point", json={"kind": "execution", "approval_version": point["approval_version"]})
    v3 = c.get("/api/inspections/v1-contact/code").json()["files"][1]["content"]
    # only the header line differs from v1 (it names plan v3 now); the tests and their spacing are identical
    d = c.get("/api/inspections/v1-contact/history/diff", params={"name": TESTS, "a": 1, "b": 3}).json()
    assert (d["added"], d["removed"]) == (1, 1) and "approved test plan v3" in v3
    r = c.post("/api/inspections/v1-contact/history/restore", json={"name": TESTS, "version": 1}).json()
    assert r["restored"]["created"] is False                    # same content as now: nothing new to save
    assert c.get("/api/inspections/v1-contact/code").json()["issues"] == []
