"""The isolated runner must never receive secrets from the backend's environment."""
from backend.runner_client import runner_env, validate_url

import pytest


def test_runner_env_drops_api_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-value")
    monkeypatch.setenv("SOME_OTHER_TOKEN", "also-secret")
    monkeypatch.setenv("BROWSER_CHANNEL", "chrome")
    env = runner_env()
    assert "GEMINI_API_KEY" not in env
    assert "SOME_OTHER_TOKEN" not in env
    assert "secret-value" not in env.values()
    assert env["BROWSER_CHANNEL"] == "chrome"        # what the browser needs is kept
    assert env["PYTHONIOENCODING"] == "utf-8"


@pytest.mark.parametrize("url", ["file:///C:/Windows/win.ini", "javascript:alert(1)", "ftp://x.com", "example.com"])
def test_validate_url_rejects_non_http(url):
    with pytest.raises(ValueError):
        validate_url(url)


# ---------------------------------------------------------------- failure messages shown to the tester
from backend.runner_client import inspector_failure
from runner.inspector import friendly_error


def test_inspector_failure_keeps_only_the_reason():
    stderr = "Launching browser (channel=chrome)\nInspection failed: the page returned HTTP 404\n"
    assert inspector_failure(stderr) == "the page returned HTTP 404"


def test_inspector_failure_without_reason_keeps_the_output():
    # an unexpected crash (a traceback) has no "Inspection failed:" line: show what there is
    assert "Traceback" in inspector_failure("Launching browser\nTraceback (most recent call last):\n  boom")
    assert inspector_failure("") == "the inspector stopped without a reason"


@pytest.mark.parametrize("message, expected", [
    ("Page.goto: net::ERR_NAME_NOT_RESOLVED at https://x.invalid/\nCall log:\n  - navigating",
     "the site could not be found. Check the address [ERR_NAME_NOT_RESOLVED]"),
    ("Page.goto: net::ERR_CONNECTION_REFUSED at http://127.0.0.1:8019/",
     "nothing is answering at this address. Is the server running? [ERR_CONNECTION_REFUSED]"),
    ("Page.goto: net::ERR_CERT_DATE_INVALID at https://expired.example/",
     "the site's security certificate is not valid [ERR_CERT_DATE_INVALID]"),
    ("Page.goto: Timeout 30000ms exceeded.\nCall log:", "the page did not finish loading within 30 s"),
    ("the page returned HTTP 404 Not Found", "the page returned HTTP 404 Not Found"),
])
def test_friendly_error(message, expected):
    assert friendly_error(RuntimeError(message)) == expected
