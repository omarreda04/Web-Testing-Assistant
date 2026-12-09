"""Isolated test runner: executes the APPROVED generated tests of one run folder.

Started by the backend as a separate process:  python runner/test_runner.py <run_dir>
  - with a minimal environment (no API key), with the run folder as working directory,
  - with a visible browser, slow motion, one video and one final screenshot per test,
  - network limited to the approved target (run_conftest.py).
It never calls the model. It writes results.json into the run folder.
"""
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path

import pytest
from slugify import slugify    # the same function pytest-playwright uses to name each test's artifact folder

HERE = Path(__file__).resolve().parent


def readable_traceback(text):
    """Keep the frames from OUR files (tests/, pages/) and the error with Playwright's call log;
    drop library-internal frames (site-packages), which a tester does not need."""
    out, skip_next = [], False
    for line in text.splitlines():
        if skip_next:
            skip_next = False
            if line.startswith("    "):
                continue
        if "site-packages" in line:
            skip_next = True
            continue
        if line.strip() and set(line.strip()) <= set("^~"):     # position markers of hidden frames
            continue
        out.append(line)
    return "\n".join(out)


class Collector:
    """pytest plugin: one result per test with outcome, duration and failure details."""

    def __init__(self):
        self.tests, self.collection_errors = {}, []

    def pytest_runtest_logreport(self, report):
        r = self.tests.setdefault(report.nodeid, {"nodeid": report.nodeid, "outcome": "passed",
                                                  "duration_s": 0.0, "message": None, "details": None})
        r["duration_s"] = round(r["duration_s"] + report.duration, 3)
        if report.failed:
            r["outcome"] = "failed" if report.when == "call" else "error"
            crash = getattr(report.longrepr, "reprcrash", None)
            r["message"] = (crash.message if crash else str(report.longrepr))[:1500]
            r["details"] = readable_traceback(report.longreprtext)[-4000:]
        elif report.skipped and r["outcome"] == "passed":
            r["outcome"] = "skipped"

    def pytest_collectreport(self, report):
        if report.failed:
            self.collection_errors.append(report.longreprtext[-3000:])


def artifact_folder_name(nodeid):
    """The folder pytest-playwright (0.10) writes a test's video and screenshots to: slugify(nodeid),
    shortened the same way when it is 256 characters or longer. Computing the exact name means
    a test can never be shown another test's video."""
    name = slugify(nodeid)
    if len(name) < 256:
        return name
    return f"{name[:100]}-{hashlib.sha256(name.encode()).hexdigest()[:7]}-{name[-100:]}"


def attach_artifacts(run_dir, tests):
    """pytest-playwright saves one folder per test (video.webm, test-finished-1.png). Link them to the results.
    If the exact folder is missing, the test shows no video rather than a wrong one."""
    out = run_dir / "artifacts"
    for t in tests:
        match = out / artifact_folder_name(t["nodeid"])
        if not match.is_dir():
            continue
        video = next(iter(sorted(match.glob("*.webm"))), None)
        shot = next(iter(sorted(match.glob("*.png"))), None)
        t["video"] = video.relative_to(run_dir).as_posix() if video else None
        t["screenshot"] = shot.relative_to(run_dir).as_posix() if shot else None


def main(run_dir):
    run_dir = Path(run_dir).resolve()
    config = json.loads((run_dir / "run_config.json").read_text(encoding="utf-8"))
    shutil.copyfile(HERE / "run_conftest.py", run_dir / "conftest.py")       # our fixed setup, not the model's
    (run_dir / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")       # makes the run folder the root

    select = config.get("select") or ["tests"]                               # chosen tests, or all of them
    if not all(re.fullmatch(r"tests(/\w+\.py(::\w+)?)?", x) for x in select):
        sys.exit("run_config.json: invalid test selection")
    args = [*select, "-p", "no:cacheprovider", "-q", "--tb=short", "--headed",
            f"--slowmo={config['slow_mo_ms']}", "--video=on", "--screenshot=on", "--output=artifacts"]
    if config.get("browser_channel"):
        args.append(f"--browser-channel={config['browser_channel']}")
    collector = Collector()
    start = time.perf_counter()
    exit_code = pytest.main(args, plugins=[collector])
    elapsed = round(time.perf_counter() - start, 2)

    tests = list(collector.tests.values())
    for t in tests:
        m = re.search(r"::test_tc_(\d+)", t["nodeid"])
        t["case_id"] = f"TC-{m.group(1)}" if m else None
    attach_artifacts(run_dir, tests)
    blocked_file = run_dir / "blocked_requests.json"
    results = {
        "exit_code": int(exit_code), "execution_time_s": elapsed, "tests": tests,
        "collection_errors": collector.collection_errors,
        "blocked_requests": json.loads(blocked_file.read_text(encoding="utf-8")) if blocked_file.exists() else [],
        "summary": {o: sum(1 for t in tests if t["outcome"] == o) for o in ("passed", "failed", "error", "skipped")},
    }
    (run_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, "summary": results["summary"]}))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: test_runner.py <run_dir>")
    import os
    os.chdir(sys.argv[1])      # the tests only see their own run folder
    sys.path.insert(0, os.getcwd())
    main(sys.argv[1])
