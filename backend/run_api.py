"""Execution (Phase 2, steps 3 and 4): run the APPROVED code in the isolated runner, show the evidence,
take the tester's feedback, revise one test, and rerun.

Each run gets its own folder storage/runs/<run_id>/ containing exactly the approved file versions,
the runner's results, one video and one final screenshot per test, and the tester's feedback
(feedback.json). Runs are never overwritten.
"""
import ast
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
from pydantic import BaseModel, Field

from backend import maintenance, revise, test_plan, versions
from backend.self_correct import errors_of
from backend.code_api import _code_state, translate_errors
from backend.plan_api import PLAN, _suite_of
from backend.runner_client import run_tests
from backend.storage import STORAGE_DIR

router = APIRouter(prefix="/api")

RUNS_DIR = STORAGE_DIR / "runs"
RUN_ID = re.compile(r"r\d{8}-\d{6}(-\d+)?")
MEDIA = {".webm": "video/webm", ".png": "image/png"}
SLOW_MO_MS = int(os.getenv("RUN_SLOW_MO_MS", "300"))      # pause between actions so a human can follow
run_lock = threading.Lock()                               # one visible browser run at a time
revise_lock = threading.Lock()                            # one model revision at a time (free tier)
CASE_ID = r"^TC-\d{1,3}$"


class RunRequest(BaseModel):
    cases: list[str] | None = Field(default=None, max_length=50)   # None = every approved test


class ReviseRequest(BaseModel):
    case_id: str = Field(pattern=CASE_ID)
    feedback: str = Field(default="", max_length=revise.FEEDBACK_LIMIT)
    force: bool = False


class VerdictRequest(BaseModel):
    case_id: str = Field(pattern=CASE_ID)
    note: str = Field(default="", max_length=1000)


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


def _cases_for(suite, plan_version):
    """The approved cases of one plan version, with their ids (TC-1, ...)."""
    content = json.loads(versions.get_version(suite, PLAN, plan_version)["content"])
    return [test_plan.normalize_case(c) for c in content.get("cases", [])]


def _feedback(run_dir):
    path = run_dir / "feedback.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _add_feedback(run_dir, entry):
    items = _feedback(run_dir)
    items.append({"at": datetime.now(timezone.utc).isoformat(), **entry})
    (run_dir / "feedback.json").write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def recorded_bugs(suite):
    """Every failure a tester marked as a real application bug, in any run of this page, newest first."""
    bugs = []
    for d in sorted(RUNS_DIR.glob("r*"), reverse=True) if RUNS_DIR.exists() else []:
        try:
            r = json.loads((d / "run.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        if r.get("suite_id") != suite:
            continue
        bugs += [{**f, "run_id": r["run_id"]} for f in _feedback(d) if f.get("action") == "app_bug"]
    return bugs


def _reviewed(record, run_dir):
    """The run plus what Python reads in each result (no tokens) and the tester's feedback so far.
    A failure that a tester already recorded as an application bug in an EARLIER run (same case, same expected
    and actual result) says so: the bug is still there, and the test rightly keeps failing."""
    try:
        by_id = {c["id"]: c for c in _cases_for(record["suite_id"], record["plan_version"])}
    except (FileNotFoundError, KeyError, ValueError):
        by_id = {}
    earlier = [b for b in recorded_bugs(record.get("suite_id")) if b["run_id"] != record.get("run_id")]
    for t in record.get("tests", []):
        t["diagnosis"] = revise.diagnose(t, by_id.get(t.get("case_id")))
        d = t["diagnosis"]
        if t.get("outcome") != "passed" and d.get("possible_bug"):
            t["known_bug"] = next(({k: b.get(k) for k in ("run_id", "at", "note")} for b in earlier
                                   if b.get("case_id") == t.get("case_id") and b.get("expected") == d.get("expected")
                                   and b.get("actual") == d.get("actual")), None)
    record["feedback"] = _feedback(run_dir)
    return record


def _tests_by_case(code):
    return {f"TC-{n}": f for n, f in revise.test_functions(code).items()}


@router.post("/inspections/{inspection_id}/runs")
def start_run(inspection_id: str, req: RunRequest | None = None):
    """Run exactly the versions the tester approved (gate G3): every test, or only the chosen cases."""
    if not run_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another test run is in progress")
    try:
        with translate_errors():
            inspection, suite = _suite_of(inspection_id)
            state = _code_state(suite, inspection_id)
            if state["exists"] and state["plan_unapproved"]:
                raise ValueError("The test plan is not approved, so no test is run. Fix and approve the plan (gate G2), "
                                 "update the code to it and approve execution (gate G3).")
            if state["exists"] and state["plan_outdated"]:
                raise ValueError("The approved test plan changed after this code was generated, so it is not run. "
                                 "Update the code to the new plan and approve execution again (gate G3).")
            if not state["exists"] or not state["approval"]:
                raise ValueError("Approve execution first (gate G3). Only approved code is run.")
            if state["stale"] or state["plan_outdated"] or not state["can_approve"]:
                raise ValueError("The approved code no longer passes its checks or belongs to another scan.")
            approved = state["approval"]["versions"]
            files = {name: versions.get_version(suite, name, v)["content"] for name, v in approved.items()}
            tests_name = state["meta"]["tests"]
            select = None
            if req and req.cases:
                funcs = _tests_by_case(files[tests_name])
                unknown = [c for c in req.cases if c not in funcs]
                if unknown:
                    raise ValueError(f"The approved code has no test for {', '.join(unknown)}.")
                select = [f"{tests_name}::{funcs[c]['name']}" for c in dict.fromkeys(req.cases)]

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
                "select": select,                                 # None = all tests
            }, indent=2), encoding="utf-8")

            record = {"run_id": run_id, "suite_id": suite, "inspection_id": inspection_id,
                      "page_url": inspection["page"]["url"], "versions": approved,
                      "plan_version": state["approval"]["plan_version"],
                      "started_at": datetime.now(timezone.utc).isoformat(), "slow_mo_ms": SLOW_MO_MS,
                      "selected_cases": list(dict.fromkeys(req.cases)) if select else None}
            case_count = len(select) if select else len(re.findall(r"^def test_", files[tests_name], re.M))
            try:
                results, log = run_tests(run_dir, timeout=120 + 30 * case_count)
                record.update(status="finished", **results, log=log)
            except subprocess.TimeoutExpired:
                record.update(status="timeout", tests=[], summary={}, message="The run took too long and was stopped.")
            except RuntimeError as e:
                record.update(status="runner_error", tests=[], summary={}, message=str(e))
            record["finished_at"] = datetime.now(timezone.utc).isoformat()
            (run_dir / "run.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
            return _reviewed(record, run_dir)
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
                                                  "inspection_id", "execution_time_s", "selected_cases")})
        return out


@router.get("/inspections/{inspection_id}/bugs")
def list_bugs(inspection_id: str):
    """The application bugs recorded for this page, with their evidence: real failures stay visible."""
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        return recorded_bugs(suite)


@router.get("/runs/{run_id}")
def get_run(run_id: str):
    with translate_errors():
        d = _run_dir(run_id)
        return _reviewed(json.loads((d / "run.json").read_text(encoding="utf-8")), d)


@router.get("/inspections/{inspection_id}/rerun-candidates")
def rerun_candidates(inspection_id: str):
    """Tests whose approved code differs from the code of the last run, or that use a page-object member whose
    code changed (a maintenance repair): what "Rerun changed tests" runs."""
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        state = _code_state(suite, inspection_id)
        if not state["exists"] or not state["approval"]:
            return {"cases": [], "since_run": None}
        tests_name = state["meta"]["tests"]
        last = next((r for r in list_runs(inspection_id) if (r.get("versions") or {}).get(tests_name)), None)
        if not last:
            return {"cases": [], "since_run": None}
        now_code = versions.get_version(suite, tests_name, state["approval"]["versions"][tests_name])["content"]
        before = _tests_by_case(versions.get_version(suite, tests_name, last["versions"][tests_name])["content"])
        now = _tests_by_case(now_code)
        same = lambda a, b: ast.dump(ast.parse(a["src"])) == ast.dump(ast.parse(b["src"]))   # ignores spacing
        changed = {c for c in now if c not in before or not same(now[c], before[c])}
        po_name = state["meta"]["page_object"]                  # a repaired locator affects every test that uses it
        if last["versions"].get(po_name) and last["versions"][po_name] != state["approval"]["versions"][po_name]:
            changed |= set(maintenance.affected_by_change(
                versions.get_version(suite, po_name, last["versions"][po_name])["content"],
                versions.get_version(suite, po_name, state["approval"]["versions"][po_name])["content"], now_code))
        return {"cases": sorted(changed, key=revise.case_number), "since_run": last["run_id"]}


@router.post("/runs/{run_id}/revise")
def revise_test(run_id: str, req: ReviseRequest):
    """The tester's feedback on one test -> the model revises that test -> checked -> saved as a new version.
    The new version cancels the execution approval, so the tester reviews it before any rerun (gate G3)."""
    if not revise_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A test is already being revised")
    try:
        with translate_errors():
            run_dir = _run_dir(run_id)
            run = _reviewed(json.loads((run_dir / "run.json").read_text(encoding="utf-8")), run_dir)
            inspection, suite = _suite_of(run["inspection_id"])
            state = _code_state(suite, run["inspection_id"])
            if not state["exists"] or state["stale"]:
                raise ValueError("The current code belongs to another scan. Open that scan, or run maintenance.")
            if state["plan_outdated"]:
                raise ValueError("The approved plan changed. Update the code to the new plan first (code section).")
            test = next((t for t in run["tests"] if t.get("case_id") == req.case_id), None)
            if test is None:
                raise ValueError(f"{req.case_id} was not part of run {run_id}.")
            if not test["diagnosis"]["can_revise"]:
                raise ValueError(test["diagnosis"]["explain"])
            if test["outcome"] == "passed" and not req.feedback.strip():
                raise ValueError("This test passed. Write what should change in it.")
            meta, (po, tests) = state["meta"], state["files"]
            cases = _cases_for(suite, meta["plan_version"])
            result = revise.revise_test(inspection, cases, meta["plan_version"], po["content"], tests["content"],
                                        req.case_id, test.get("message"), req.feedback, req.force)
            saved, diff = None, None
            if result["passed"]:                 # only a revision that passes every check replaces the test
                note = (f"Revised {req.case_id} from tester feedback on run {run_id}"
                        + (f': "{req.feedback.strip()[:80]}"' if req.feedback.strip() else ""))
                saved = versions.save_version(suite, meta["tests"], result["tests_code"], "model", note,
                                              run["inspection_id"])
                if saved["created"]:
                    diff = versions.diff_versions(suite, meta["tests"], tests["version"], saved["version"])
                else:
                    saved = None             # the model kept the test exactly as it was: nothing new to review
            # the model's change broke the approved case, the checks refused it, and its final answer left the
            # test as it was: the tester asked for something the approved case does not allow
            refused = bool(result["passed"] and not saved and any(
                errors_of(a.get("issues", [])) for a in result["attempts"]))
            _add_feedback(run_dir, {"case_id": req.case_id, "action": "revise", "feedback": req.feedback.strip(),
                                    "refused": refused,
                                    "diagnosis": test["diagnosis"]["kind"], "passed_checks": result["passed"],
                                    "saved_version": saved["version"] if saved else None,
                                    "unchanged": bool(result["passed"] and not saved),
                                    "tokens": result["totals"], "reused": result["reused"]})
            return {"revision": {k: result[k] for k in ("passed", "best_attempt", "attempts", "totals", "reused",
                                                        "model", "issues", "case_id", "original", "function")},
                    "saved": saved, "diff": diff, "refused": refused}
    finally:
        revise_lock.release()


@router.post("/runs/{run_id}/verdict")
def mark_app_bug(run_id: str, req: VerdictRequest):
    """The tester decides a failure is a real application bug: it is recorded with its evidence, the test stays
    as it is (a real failure must stay visible), and no model call is made."""
    with translate_errors():
        run_dir = _run_dir(run_id)
        run = _reviewed(json.loads((run_dir / "run.json").read_text(encoding="utf-8")), run_dir)
        test = next((t for t in run["tests"] if t.get("case_id") == req.case_id), None)
        if test is None or test["outcome"] == "passed":
            raise ValueError(f"{req.case_id} did not fail in run {run_id}.")
        d = test["diagnosis"]
        _add_feedback(run_dir, {"case_id": req.case_id, "action": "app_bug", "note": req.note.strip(),
                                "expected": d.get("expected"), "actual": d.get("actual"),
                                "video": test.get("video"), "screenshot": test.get("screenshot")})
        return _reviewed(json.loads((run_dir / "run.json").read_text(encoding="utf-8")), run_dir)


@router.get("/runs/{run_id}/media/{path:path}")
def get_media(run_id: str, path: str):
    """A video or screenshot of a run. Only .webm/.png files inside that run's artifacts folder."""
    with translate_errors():
        base = (_run_dir(run_id) / "artifacts").resolve()
        target = (_run_dir(run_id) / path).resolve()
        if base not in target.parents or target.suffix not in MEDIA or not target.is_file():
            raise FileNotFoundError("No such media file")
        return FileResponse(target, media_type=MEDIA[target.suffix])
