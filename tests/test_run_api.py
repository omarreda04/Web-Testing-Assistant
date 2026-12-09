"""Guards of the run API: only approved code runs, and media can only be read from a run's artifacts."""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import run_api, storage, versions
from backend.run_api import router

SCAN = {"inspection_id": "scan-1", "page": {"url": "http://127.0.0.1:8001/index.html", "title": "Login"},
        "elements": [], "outputs": [], "element_count": 0}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(storage, "INSPECTIONS_DIR", tmp_path / "inspections")
    monkeypatch.setattr(run_api, "RUNS_DIR", tmp_path / "runs")
    storage.INSPECTIONS_DIR.mkdir()
    (storage.INSPECTIONS_DIR / "scan-1.json").write_text(json.dumps(SCAN), encoding="utf-8")
    run = tmp_path / "runs" / "r20261209-120000"
    (run / "artifacts" / "t1").mkdir(parents=True)
    (run / "run.json").write_text(json.dumps({"run_id": run.name, "suite_id": "x"}), encoding="utf-8")
    (run / "artifacts" / "t1" / "video.webm").write_bytes(b"webm")
    (run / "run_config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "secret.png").write_bytes(b"secret")
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_nothing_runs_without_approved_code(client):
    r = client.post("/api/inspections/scan-1/runs")
    assert r.status_code == 400 and "Approve execution first" in r.json()["detail"]


def test_media_inside_artifacts_is_served(client):
    r = client.get("/api/runs/r20261209-120000/media/artifacts/t1/video.webm")
    assert r.status_code == 200 and r.headers["content-type"] == "video/webm"


@pytest.mark.parametrize("path", ["run_config.json", "artifacts/../run.json", "artifacts/../../../secret.png",
                                  "artifacts/t1/../../run_config.json"])
def test_media_outside_artifacts_or_wrong_type_is_refused(client, path):
    assert client.get(f"/api/runs/r20261209-120000/media/{path}").status_code in (400, 404)   # refused either way


def test_invalid_run_id_is_refused(client):
    assert client.get("/api/runs/..%2F..%2Fsecret").status_code in (400, 404)
    assert client.get("/api/runs/not-a-run").status_code == 400
