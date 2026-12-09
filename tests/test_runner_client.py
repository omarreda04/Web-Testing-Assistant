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
