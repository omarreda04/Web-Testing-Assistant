import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

RUNNER_SCRIPT = Path(__file__).resolve().parent.parent / "runner" / "inspector.py"


def validate_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")


def run_inspector(url, timeout=120):
    """Run the inspector in a separate process. Returns the new inspection_id."""
    validate_url(url)

    proc = subprocess.run(
        [sys.executable, str(RUNNER_SCRIPT), url],  # a fixed command, the URL is only an argument
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-1500:] or "Inspector failed")

    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])["inspection_id"]