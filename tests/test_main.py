from fastapi.testclient import TestClient

from backend.main import app


def test_frontend_files_are_never_served_stale():
    client = TestClient(app)
    for path in ("/", "/plan.js", "/code.js", "/runs.js"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path


def test_page_contains_every_workflow_card():
    html = TestClient(app).get("/").text
    for card in ("planCard", "codeCard", "runCard"):
        assert f'id="{card}"' in html


def test_average_counts_only_fresh_calls_and_says_how_many_were_reused(tmp_path, monkeypatch):
    from backend import storage
    monkeypatch.setattr(storage, "MODEL_CALLS_DIR", tmp_path)
    for ms, reused in ((1000, False), (3000, False), (0, True)):
        storage.append_model_call("x1", {"response_time_ms": ms, "reused": reused})
    data = TestClient(app).get("/api/inspections/x1/model-calls").json()
    assert data["average_response_ms"] == 2000                       # (1000 + 3000) / 2, the reused 0 is left out
    assert data["fresh_calls"] == 2 and data["reused_results"] == 1 and len(data["calls"]) == 3


def test_only_reused_results_give_no_average(tmp_path, monkeypatch):
    from backend import storage
    monkeypatch.setattr(storage, "MODEL_CALLS_DIR", tmp_path)
    storage.append_model_call("x1", {"response_time_ms": 0, "reused": True})
    data = TestClient(app).get("/api/inspections/x1/model-calls").json()
    assert data["average_response_ms"] is None and data["fresh_calls"] == 0 and data["reused_results"] == 1
