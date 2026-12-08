import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import versions
from backend.versions_api import router

S = "practice-shop"
N = "test_plan.json"


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Every test gets its own empty database."""
    monkeypatch.setattr(versions, "DB_PATH", tmp_path / "test.db")


# ---------------------------------------------------------------- store
def test_first_save_is_version_1():
    r = versions.save_version(S, N, "a", "model", "first draft")
    assert r["version"] == 1 and r["created"] is True and r["source"] == "model"


def test_identical_content_is_not_a_new_version():
    versions.save_version(S, N, "a\n", "model")
    r = versions.save_version(S, N, "a\n", "user")
    assert r["created"] is False and r["version"] == 1
    assert len(versions.list_versions(S, N)) == 1


def test_changed_content_is_the_next_version():
    versions.save_version(S, N, "a", "model")
    assert versions.save_version(S, N, "b", "user")["version"] == 2


def test_windows_and_unix_line_endings_are_the_same_content():
    versions.save_version(S, N, "a\r\nb", "model")
    assert versions.save_version(S, N, "a\nb", "user")["created"] is False


def test_diff_shows_added_and_removed_lines():
    versions.save_version(S, N, "line1\nline2\n", "model")
    versions.save_version(S, N, "line1\nline2 changed\nline3\n", "user")
    d = versions.diff_versions(S, N, 1, 2)
    assert (d["added"], d["removed"]) == (2, 1)
    assert "-line2" in d["diff"] and "+line2 changed" in d["diff"]


def test_diff_of_a_version_with_itself_is_identical():
    versions.save_version(S, N, "x", "model")
    assert versions.diff_versions(S, N, 1, 1)["identical"] is True


def test_restore_creates_a_new_version_and_keeps_history():
    versions.save_version(S, N, "original\n", "model")
    versions.save_version(S, N, "edited\n", "user")
    r = versions.restore_version(S, N, 1)
    assert (r["version"], r["source"], r["restored_from"]) == (3, "restore", 1)
    assert versions.get_version(S, N)["content"] == "original\n"
    assert len(versions.list_versions(S, N)) == 3


def test_restoring_the_current_version_changes_nothing():
    versions.save_version(S, N, "a", "model")
    assert versions.restore_version(S, N, 1)["created"] is False


def test_unknown_version_is_reported():
    versions.save_version(S, N, "a", "model")
    with pytest.raises(FileNotFoundError):
        versions.get_version(S, N, 5)


@pytest.mark.parametrize("suite,name", [("Bad Suite", N), (S, "../evil.py"), (S, "/abs.py"),
                                        (S, "no_extension"), (S, "run.exe")])
def test_unsafe_names_are_rejected(suite, name):
    with pytest.raises(ValueError):
        versions.save_version(suite, name, "x", "user")


def test_unknown_source_is_rejected():
    with pytest.raises(ValueError):
        versions.save_version(S, N, "x", "robot")


def test_artifacts_are_listed_with_their_latest_version():
    versions.save_version(S, N, "a", "model")
    versions.save_version(S, N, "b", "user")
    versions.save_version(S, "pages/contact_page.py", "class ContactPage: pass", "model")
    listing = {a["name"]: a for a in versions.list_artifacts(S)}
    assert listing[N]["latest_version"] == 2 and listing[N]["version_count"] == 2
    assert listing["pages/contact_page.py"]["latest_version"] == 1


def test_suites_do_not_mix():
    versions.save_version(S, N, "a", "model")
    assert versions.list_artifacts("another-page") == []


def test_same_url_gives_same_suite():
    assert versions.suite_id_for_url("http://127.0.0.1:8001/contact.html") == "127-0-0-1-8001-contact-html"


# ---------------------------------------------------------------- API
@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_api_save_list_diff_restore_flow(client):
    base = f"/api/suites/{S}"
    r = client.post(f"{base}/save", json={"name": N, "content": "one\n", "note": "draft"})
    assert r.status_code == 200 and r.json()["version"] == 1 and r.json()["source"] == "user"
    client.post(f"{base}/save", json={"name": N, "content": "two\n"})

    assert [v["version"] for v in client.get(f"{base}/versions", params={"name": N}).json()] == [2, 1]
    d = client.get(f"{base}/diff", params={"name": N, "a": 1, "b": 2}).json()
    assert d["added"] == 1 and d["removed"] == 1

    r = client.post(f"{base}/restore", json={"name": N, "version": 1})
    assert r.json()["version"] == 3
    assert client.get(f"{base}/version", params={"name": N}).json()["content"] == "one\n"


def test_api_errors_are_clear(client):
    assert client.post(f"/api/suites/{S}/save", json={"name": "../x.py", "content": "x"}).status_code == 400
    assert client.get(f"/api/suites/{S}/version", params={"name": N, "version": 9}).status_code == 404
    assert client.get("/api/inspections/does-not-exist/suite").status_code == 404
    assert client.get("/api/inspections/bad id!/suite").status_code in (400, 404)


def test_api_suite_for_an_inspection(client, monkeypatch):
    fake_inspection = {"page": {"url": "http://127.0.0.1:8001/contact.html"}}
    monkeypatch.setattr("backend.versions_api.load_inspection", lambda inspection_id: fake_inspection)
    r = client.get("/api/inspections/any-inspection-id/suite")
    assert r.status_code == 200
    assert r.json() == {"suite_id": "127-0-0-1-8001-contact-html"}
