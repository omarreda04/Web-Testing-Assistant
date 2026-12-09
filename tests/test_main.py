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
