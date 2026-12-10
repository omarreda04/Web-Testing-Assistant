"""A test plan is pinned to the scan it was built on.

Element ids are positions (el_4 = 5th element). On the practice site, el_4 is the Submit button in v1
but the new Subscribe checkbox in v2, so a v1 plan must never be checked against, edited on, or
approved on the v2 scan. Moving it to v2 is the job of maintenance (gate G4).
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import storage, test_plan, versions
from backend.plan_api import router

URL = "http://127.0.0.1:8001/contact.html"


def el(i, name, tag="input", type_="text"):
    loc = {"strategy": "id", "value": name, "playwright": f"page.locator('[id=\"{name}\"]')",
           "match_count": 1, "unique": True}
    return {"element_id": f"el_{i}", "display_name": name, "tag": tag, "type": type_, "visible": True,
            "enabled": True, "attributes": {"id": name}, "constraints": {}, "candidate_locators": [loc]}


V1 = [el(0, "nav-home", "a"), el(1, "first-name"), el(2, "email"), el(3, "message", "textarea"),
      el(4, "submit-btn", "button", "submit"), el(5, "reset-btn", "button", "reset")]
V2 = [el(0, "nav-home", "a"), el(1, "first-name"), el(2, "email"), el(3, "message", "textarea"),
      el(4, "subscribe", "input", "checkbox"), el(5, "send-msg", "button", "submit"),
      el(6, "send-copy", "button", "submit")]

CASE = {"title": "Empty form shows an error", "type": "negative", "element_ids": ["el_4"],
        "steps": ["Leave every field empty", "Click Submit (el_4)"],
        "expected": ['The status line shows "All fields are required."'], "basis": "requirement"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    storage.INSPECTIONS_DIR.mkdir()
    for scan_id, els in (("scan-v1", V1), ("scan-v2", V2)):
        data = {"inspection_id": scan_id, "page": {"url": URL, "title": "Contact"}, "elements": els,
                "element_count": len(els)}
        (storage.INSPECTIONS_DIR / f"{scan_id}.json").write_text(json.dumps(data), encoding="utf-8")
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.put("/api/inspections/scan-v1/plan", json={"cases": [CASE]})   # plan built on the v1 scan
    assert r.status_code == 200, r.text
    return c


def test_plan_on_its_own_scan_is_valid_and_named(client):
    s = client.get("/api/inspections/scan-v1/plan").json()
    assert s["stale"] is False and s["can_approve"] is True
    assert s["plan_inspection_id"] == "scan-v1"
    assert s["elements"]["el_4"]["name"] == "submit-btn"          # el_4 described from the v1 scan


def test_plan_seen_from_newer_scan_is_stale_and_still_checked_against_v1(client):
    s = client.get("/api/inspections/scan-v2/plan").json()
    assert s["stale"] is True and s["can_approve"] is False
    assert s["elements"]["el_4"]["name"] == "submit-btn"          # NOT the v2 checkbox


def test_edit_and_approve_on_newer_scan_are_refused(client):
    assert client.put("/api/inspections/scan-v2/plan", json={"cases": [CASE]}).status_code == 409
    v = client.get("/api/inspections/scan-v1/plan").json()["version"]
    r = client.post("/api/inspections/scan-v2/plan/approve", json={"version": v})
    assert r.status_code == 409 and "maintenance" in r.json()["detail"]


def test_approve_on_own_scan_records_the_scan(client):
    v = client.get("/api/inspections/scan-v1/plan").json()["version"]
    s = client.post("/api/inspections/scan-v1/plan/approve", json={"version": v}).json()
    assert s["approval"]["inspection_id"] == "scan-v1"


def test_missing_scan_blocks_approval(client):
    (storage.INSPECTIONS_DIR / "scan-v1.json").unlink()
    s = client.get("/api/inspections/scan-v2/plan").json()
    assert s["can_approve"] is False and "missing" in test_plan.errors_of(s["issues"])[0]["message"]


# ---------------------------------------------------------------- problem 6: unquoted message = warning
def _issues(expected):
    case = {**test_plan.normalize_case(CASE), "expected": [expected]}
    return test_plan.validate_plan({"cases": [case], "questions": []}, {"el_4"})


def test_message_without_quoted_text_is_a_warning_not_an_error():
    issues = _issues("Prevent login and show error message indicating fields are required")
    assert test_plan.errors_of(issues) == []
    assert any("does not quote" in i["message"] for i in issues)


def test_quoted_message_has_no_warning():
    assert not any("does not quote" in i["message"]
                   for i in _issues('The status line shows "All fields are required."'))


# ---------------------------------------------------------------- guessing words: a warning with a suggestion
def _guess_warnings(expected):
    return [i for i in _issues(expected) if "examples or alternatives" in i["message"]]


@pytest.mark.parametrize("expected", [
    # the real TC-1 of the practice-site plan
    "User is logged in successfully (e.g., redirected to the dashboard or a welcome message appears)",
    'The status shows "Thank you!" or "Message sent"',
    "Shows an error message, for example a red text",
    "Something like a confirmation is shown",
])
def test_examples_or_alternatives_are_only_a_warning_with_a_suggestion(expected):
    issues = _issues(expected)
    assert test_plan.errors_of(issues) == []              # never blocks approval, never costs a repair call
    warning = _guess_warnings(expected)
    assert len(warning) == 1 and "Suggestion:" in warning[0]["message"]


@pytest.mark.parametrize("expected", [
    'The alert shows "Invalid username or password."',    # "or" inside the exact text is not a guess
    'The browser goes to welcome.html and the heading shows "Welcome, demo!"',
    "The Remember me checkbox is checked",                 # "or" inside a word does not count
])
def test_exact_results_get_no_guessing_warning(expected):
    assert _guess_warnings(expected) == []


# ---------------------------------------------------------------- scans from the older inspector
def test_a_scan_without_message_areas_is_flagged_and_a_new_one_is_not(client, tmp_path):
    assert client.get("/api/inspections/scan-v1/plan").json()["old_scan"] is True     # no "outputs" key
    new = {"inspection_id": "scan-v3", "page": {"url": URL.replace("contact", "other"), "title": "Other"}, "elements": V1,
           "element_count": len(V1), "outputs": []}
    (storage.INSPECTIONS_DIR / "scan-v3.json").write_text(json.dumps(new), encoding="utf-8")
    assert client.put("/api/inspections/scan-v3/plan", json={"cases": [CASE]}).status_code == 200
    assert client.get("/api/inspections/scan-v3/plan").json()["old_scan"] is False
