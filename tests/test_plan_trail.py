"""The self-correction trail of a plan generation is kept.

A reused (cached) plan costs 0 tokens, but it was written by an earlier generation: the trail and the
note must keep that generation's calls, attempts and problems instead of being replaced by "reused".
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import plan_api, storage, test_plan, versions
from backend.plan_api import router

URL = "http://127.0.0.1:8001/contact.html"
LOC = {"strategy": "id", "value": "submit-btn", "playwright": "page.locator('[id=\"submit-btn\"]')",
       "match_count": 1, "unique": True}
ELEMENTS = [{"element_id": "el_0", "display_name": "Submit", "tag": "button", "type": "submit", "visible": True,
             "enabled": True, "attributes": {"id": "submit-btn"}, "constraints": {}, "candidate_locators": [LOC]}]
CASE = {"title": "Empty form shows an error", "type": "negative", "element_ids": ["el_0"],
        "steps": ["Click Submit (el_0)"], "expected": ['The status line shows "All fields are required."'],
        "basis": "requirement"}
ATTEMPTS = [{"attempt": 1, "error_count": 1, "issues": [{"severity": "error", "message": "Case 1 uses el_9"}],
             "response_time_ms": 3000, "prompt_tokens": 1400, "completion_tokens": 600, "token_source": "provider"},
            {"attempt": 2, "error_count": 0, "issues": [], "response_time_ms": 2000, "prompt_tokens": 1500,
             "completion_tokens": 500, "token_source": "provider"}]
TOTALS = {"calls": 2, "prompt_tokens": 2900, "completion_tokens": 1100, "response_time_ms": 5000}


def result(reused):
    """What test_plan.generate_plan returns: a reused result carries the trail of the generation it came from."""
    return {"plan": {"cases": [CASE], "questions": []}, "passed": True, "best_attempt": 2, "issues": [],
            "attempts": ATTEMPTS, "totals": TOTALS, "reused": reused, "model": "test-model", "scope": "selected",
            "left_out": [], "dropped": []}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    monkeypatch.setattr(storage, "SELECTIONS_DIR", tmp_path / "selections")
    monkeypatch.setattr(plan_api, "TRAILS_DIR", tmp_path / "trails")
    storage.INSPECTIONS_DIR.mkdir()
    data = {"inspection_id": "scan-1", "page": {"url": URL, "title": "Contact"}, "elements": ELEMENTS,
            "element_count": 1}
    (storage.INSPECTIONS_DIR / "scan-1.json").write_text(json.dumps(data), encoding="utf-8")
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def generate(client, monkeypatch, reused):
    monkeypatch.setattr(test_plan, "generate_plan", lambda *a, **k: result(reused))
    r = client.post("/api/inspections/scan-1/plan/generate", json={"requirements": "All fields are required."})
    assert r.status_code == 200, r.text
    return r.json()


def test_the_trail_is_kept_after_a_reload(client, monkeypatch):
    generate(client, monkeypatch, reused=False)
    s = client.get("/api/inspections/scan-1/plan").json()          # a reload: no generation in this answer
    assert [a["attempt"] for a in s["trail"]["attempts"]] == [1, 2]
    assert s["trail"]["plan_version"] == 1 and s["trail"]["reused"] is False


def test_a_reused_plan_keeps_the_original_calls_attempts_and_problems(client, monkeypatch):
    generate(client, monkeypatch, reused=False)
    client.put("/api/inspections/scan-1/plan", json={"cases": [{**CASE, "title": "Edited by the tester"}]})   # v2
    s = generate(client, monkeypatch, reused=True)                   # same input again: v3, 0 tokens
    assert s["version"] == 3
    assert s["note"].startswith("Reused an identical earlier result (0 tokens this time).")
    assert "Self-correction: 2 call(s), best attempt #2, 0 problem(s) left" in s["note"]
    trail = client.get("/api/inspections/scan-1/plan").json()["trail"]
    assert trail["reused"] is True and len(trail["attempts"]) == 2 and trail["totals"]["calls"] == 2
