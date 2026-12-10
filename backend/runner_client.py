import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

RUNNER_SCRIPT = Path(__file__).resolve().parent.parent / "runner" / "inspector.py"

# The runner gets ONLY these environment variables (what Windows, Python and Playwright need to
# start a browser). Everything else, above all GEMINI_API_KEY, stays in the backend process,
# so code running in the runner can never read the key.
RUNNER_ENV_ALLOWLIST = (
    "PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT",
    "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
    "PLAYWRIGHT_BROWSERS_PATH", "BROWSER_CHANNEL", "DISPLAY", "XDG_RUNTIME_DIR",
)


def runner_env():
    """A minimal environment for the isolated runner process."""
    env = {k: v for k, v in os.environ.items() if k.upper() in RUNNER_ENV_ALLOWLIST}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def validate_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")


FAIL_PREFIX = "Inspection failed: "


def inspector_failure(stderr):
    """Only the reason the inspector gave (its last "Inspection failed: ..." line), without progress lines
    like "Launching browser". An unexpected crash has no such line: then the end of the output is kept."""
    lines = (stderr or "").strip().splitlines()
    reasons = [line[len(FAIL_PREFIX):] for line in lines if line.startswith(FAIL_PREFIX)]
    if reasons:
        return reasons[-1]
    return "\n".join(lines)[-1500:] or "the inspector stopped without a reason"


def run_inspector(url, timeout=120):
    """Run the inspector in a separate process. Returns the new inspection_id."""
    validate_url(url)

    proc = subprocess.run(
        [sys.executable, str(RUNNER_SCRIPT), url],  # a fixed command, the URL is only an argument
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=runner_env(),          # no API key and no other secrets
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(inspector_failure(proc.stderr))

    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])["inspection_id"]


TEST_RUNNER_SCRIPT = Path(__file__).resolve().parent.parent / "runner" / "test_runner.py"


def run_tests(run_dir, timeout):
    """Run approved tests in a separate process, inside their own run folder, without secrets."""
    proc = subprocess.run(
        [sys.executable, str(TEST_RUNNER_SCRIPT), str(run_dir)],   # fixed command, no shell
        cwd=str(run_dir), capture_output=True, text=True, encoding="utf-8",
        env=runner_env(), timeout=timeout,
    )
    results = Path(run_dir) / "results.json"
    if not results.exists():
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-1500:] or "The test runner failed")
    return json.loads(results.read_text(encoding="utf-8")), proc.stdout[-6000:]