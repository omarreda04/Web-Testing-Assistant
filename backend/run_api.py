"""Execution (Phase 2, step 3): run the APPROVED code in the isolated runner and show the evidence.

Each run gets its own folder storage/runs/<run_id>/ containing exactly the approved file versions,
the runner's results, one video and one final screenshot per test. Runs are never overwritten.
"""
import json
import os
import re
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from backend import versions
from backend.code_api import _code_state, translate_errors
from backend.plan_api import _suite_of
from backend.runner_client import run_tests
from backend.storage import STORAGE_DIR

router = APIRouter(prefix="/api")

RUNS_DIR = STORAGE_DIR / "runs"
RUN_ID = re.compile(r"r\d{8}-\d{6}(-\d+)?")
MEDIA = {".webm": "video/webm", ".png": "image/png"}
SLOW_MO_MS = int(os.getenv("RUN_SLOW_MO_MS", "300"))      # pause between actions so a human can follow
run_lock = threading.Lock()                               # one visible browser run at a time


def _new_run_dir():
    stamp = datetime.now(timezone.utc).strftime("r%Y%m%d-%H%M%S")
    run_id, n = stamp, 1
    while (RUNS_DIR / run_id).exists():
        n += 1
        run_id = f"{stamp}-{n}"
    (RUNS_DIR / run_id).mkdir(parents=True)
    return run_id, RUNS_DIR / run_id


def _run_dir(run_id):
    if not RUN_ID.fullmatch(run_id):           # only our own ids, so a path can never leave storage/runs
        raise ValueError("Invalid run id")
    d = RUNS_DIR / run_id
    if not (d / "run.json").exists():
        raise FileNotFoundError(f"No run {run_id}")
    return d


@router.post("/inspections/{inspection_id}/runs")
def start_run(inspection_id: str):
    """Run exactly the versions the tester approved (gate G3)."""
    if not run_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another test run is in progress")
    try:
        with translate_errors():
            inspection, suite = _suite_of(inspection_id)
            state = _code_state(suite, inspection_id)
            if not state["exists"] or not state["approval"]:
                raise ValueError("Approve execution first (gate G3). Only approved code is run.")
            if state["stale"] or state["plan_outdated"] or not state["can_approve"]:
                raise ValueError("The approved code no longer passes its checks or belongs to another scan.")
            approved = state["approval"]["versions"]
            files = {name: versions.get_version(suite, name, v)["content"] for name, v in approved.items()}

            run_id, run_dir = _new_run_dir()
            for name, content in files.items():
                path = run_dir / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            (run_dir / "pages" / "__init__.py").touch()
            target = urlsplit(inspection["page"]["url"])
            (run_dir / "run_config.json").write_text(json.dumps({
                "allowed_origin": f"{target.scheme}://{target.netloc}".lower(),
                "slow_mo_ms": SLOW_MO_MS,
                "action_timeout_ms": 10_000,
                "browser_channel": os.getenv("BROWSER_CHANNEL") or None,
                "viewport": inspection.get("environment", {}).get("viewport") or {"width": 1280, "height": 720},
            }, indent=2), encoding="utf-8")

            record = {"run_id": run_id, "suite_id": suite, "inspection_id": inspection_id,
                      "page_url": inspection["page"]["url"], "versions": approved,
                      "plan_version": state["approval"]["plan_version"],
                      "started_at": datetime.now(timezone.utc).isoformat(), "slow_mo_ms": SLOW_MO_MS}
            case_count = len(re.findall(r"^def test_", files[state["meta"]["tests"]], re.M))
            try:
                results, log = run_tests(run_dir, timeout=120 + 30 * case_count)
                record.update(status="finished", **results, log=log)
            except subprocess.TimeoutExpired:
                record.update(status="timeout", tests=[], summary={}, message="The run took too long and was stopped.")
            except RuntimeError as e:
                record.update(status="runner_error", tests=[], summary={}, message=str(e))
            record["finished_at"] = datetime.now(timezone.utc).isoformat()
            (run_dir / "run.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
            return record
    finally:
        run_lock.release()


@router.get("/inspections/{inspection_id}/runs")
def list_runs(inspection_id: str):
    """All runs of this page's suite, newest first (short form)."""
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        out = []
        for d in sorted(RUNS_DIR.glob("r*"), reverse=True) if RUNS_DIR.exists() else []:
            try:
                r = json.loads((d / "run.json").read_text(encoding="utf-8"))
            except (FileNotFoundError, json.JSONDecodeError):
                continue
            if r.get("suite_id") == suite:
                out.append({k: r.get(k) for k in ("run_id", "started_at", "status", "summary", "versions",
                                                  "inspection_id", "execution_time_s")})
        return out


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    with translate_errors():
        return json.loads((_run_dir(run_id) / "run.json").read_text(encoding="utf-8"))


@router.get("/runs/{run_id}/media/{path:path}")
def get_media(run_id: str, path: str):
    """A video or screenshot of a run. Only .webm/.png files inside that run's artifacts folder."""
    with translate_errors():
        base = (_run_dir(run_id) / "artifacts").resolve()
        target = (_run_dir(run_id) / path).resolve()
        if base not in target.parents or target.suffix not in MEDIA or not target.is_file():
            raise FileNotFoundError("No such media file")
        return FileResponse(target, media_type=MEDIA[target.suffix])
