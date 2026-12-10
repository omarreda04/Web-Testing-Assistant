"""HTTP endpoints for the generated code: generate, review (read), edit (save) and approve execution (gate G3).

Rules:
  - Code is generated only from an APPROVED test plan, on the scan that plan was built on.
  - Every save is a new version (page object and tests are versioned separately).
  - The checks run on the files exactly as they are on screen, so a tester's edit is checked too.
  - Approval is for the exact versions on screen. Any later edit cancels it, and so does a newer plan.
"""
import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import codegen, revise, test_plan, versions
from backend.model_client import ModelError
from backend.plan_api import PLAN, _state as plan_state, _suite_of, already_approved
from backend.storage import STORAGE_DIR, load_inspection

router = APIRouter(prefix="/api")

META = "code_meta.json"           # which plan version + scan the current code was generated from
APPROVAL = "code_approval.json"
generate_lock = threading.Lock()


class GenerateRequest(BaseModel):
    force: bool = False


class SaveRequest(BaseModel):
    files: dict[str, str] = Field(max_length=2)


class ApproveRequest(BaseModel):
    versions: dict[str, int] = Field(max_length=2)


@contextmanager
def translate_errors():
    try:
        yield
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ModelError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


def _latest_json(suite, name):
    try:
        return json.loads(versions.get_version(suite, name)["content"])
    except FileNotFoundError:
        return None


CODE_TRAILS_DIR = STORAGE_DIR / "code_trails"   # the self-correction trail of the last code generation, per page
TRAIL_KEYS = ("passed", "best_attempt", "attempts", "totals", "reused", "model", "helpers", "skipped")


def _save_trail(suite, generation, tests_version):
    CODE_TRAILS_DIR.mkdir(parents=True, exist_ok=True)
    data = {**generation, "tests_version": tests_version, "at": datetime.now(timezone.utc).isoformat()}
    (CODE_TRAILS_DIR / f"{suite}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _load_trail(suite):
    try:
        return json.loads((CODE_TRAILS_DIR / f"{suite}.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _code_state(suite, current_inspection_id):
    meta = _latest_json(suite, META)
    if not meta:
        return {"suite_id": suite, "exists": False}
    files = [versions.get_version(suite, name) for name in (meta["page_object"], meta["tests"])]
    plan = plan_state(suite, current_inspection_id)
    approved_plan = (plan.get("approval") or {}).get("plan_version")
    plan_outdated = approved_plan != meta["plan_version"]
    plan_unapproved = plan.get("exists", False) and not plan.get("approval")
    old_scan = False
    try:
        scan = load_inspection(meta["inspection_id"])
        old_scan = "outputs" not in scan      # made before the inspector recorded message areas
        cases = [test_plan.normalize_case(c) for c in      # the cases this code was generated from
                 json.loads(versions.get_version(suite, PLAN, meta["plan_version"])["content"])["cases"]]
        issues = codegen.check_files(scan, cases, meta["plan_version"], files[0]["content"], files[1]["content"])
    except FileNotFoundError:
        issues = [{"severity": "error", "message": f"The scan {meta['inspection_id']} or plan "
                                                   f"v{meta['plan_version']} this code was built from is missing."}]
    on_screen = {f["name"]: f["version"] for f in files}
    approval = _latest_json(suite, APPROVAL)
    if approval and (approval.get("versions") != on_screen or plan_outdated):
        approval = None                        # an edit after approval cancels it, and so does a newer approved plan
    stale = meta["inspection_id"] != current_inspection_id
    errors = test_plan.errors_of(issues)
    return {"suite_id": suite, "exists": True, "meta": meta, "files": files, "issues": issues,
            "stale": stale, "plan_outdated": plan_outdated, "plan_unapproved": plan_unapproved,
            "approval": approval, "old_scan": old_scan,
            "can_approve": not stale and not plan_outdated and not errors, "trail": _load_trail(suite)}


def _require_same_scan(state):
    if state["exists"] and state["stale"]:
        raise HTTPException(status_code=409, detail=(
            f"This code was built on scan {state['meta']['inspection_id']}. Open that scan to edit or approve it, "
            "or run maintenance to move it to the new scan."))


@router.get("/inspections/{inspection_id}/code")
def get_code(inspection_id: str):
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        return _code_state(suite, inspection_id)


@router.post("/inspections/{inspection_id}/code/generate")
def generate(inspection_id: str, req: GenerateRequest):
    if not generate_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Code is already being generated")
    try:
        with translate_errors():
            inspection, suite = _suite_of(inspection_id)
            plan = plan_state(suite, inspection_id)
            if not plan["exists"] or not plan["approval"]:
                raise ValueError("Approve the test plan first (gate G2). Code is only generated from an approved plan.")
            if plan["stale"]:
                raise ValueError("The approved plan belongs to another scan. Open that scan or run maintenance.")
            cases = plan["plan"]["cases"]
            result = codegen.generate_code(inspection, cases, plan["version"], req.force)
            po_name, tests_name = codegen.file_names(inspection)
            # a reused result keeps the numbers of the generation that really wrote it (as the plan does)
            note = (f"From plan v{plan['version']}: {result['totals']['calls']} call(s), best attempt "
                    f"#{result['best_attempt']}, {result['error_count']} problem(s) left")
            if result["reused"]:
                note = "Reused an identical earlier result (0 tokens this time). " + note
            # The page object is written by Python (helpers, if any, are labeled inside it); the tests by the model.
            versions.save_version(suite, po_name, result["files"][po_name], "python",
                                  note + (f"; model helpers: {', '.join(result['helpers'])}" if result["helpers"] else ""),
                                  inspection_id)
            saved_tests = versions.save_version(suite, tests_name, result["files"][tests_name], "model", note, inspection_id)
            versions.save_version(suite, META, json.dumps(
                {"plan_version": plan["version"], "inspection_id": inspection_id,
                 "page_object": po_name, "tests": tests_name}, indent=2), "model", note, inspection_id)
            generation = {k: result.get(k) for k in TRAIL_KEYS}
            _save_trail(suite, generation, saved_tests["version"])
            return {**_code_state(suite, inspection_id), "generation": generation}
    finally:
        generate_lock.release()


@router.post("/inspections/{inspection_id}/code/update")
def update_to_plan(inspection_id: str, req: GenerateRequest):
    """The tester changed and re-approved the plan: keep the tests of unchanged cases exactly as reviewed and
    let the model write only the changed or new ones. Saved only if every check passes."""
    if not generate_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Code is already being generated")
    try:
        with translate_errors():
            inspection, suite = _suite_of(inspection_id)
            state = _code_state(suite, inspection_id)
            if not state["exists"]:
                raise ValueError("There is no code yet. Generate it from the approved plan.")
            _require_same_scan(state)
            plan = plan_state(suite, inspection_id)
            if not plan["approval"] or plan["stale"]:
                raise ValueError("Approve the changed test plan first (gate G2).")
            if not state["plan_outdated"]:
                raise ValueError("The code already matches the approved plan.")
            meta, (po, tests) = state["meta"], state["files"]
            old_cases = [test_plan.normalize_case(c) for c in
                         json.loads(versions.get_version(suite, PLAN, meta["plan_version"])["content"])["cases"]]
            new_cases = [test_plan.normalize_case(c) for c in plan["plan"]["cases"]]
            result = revise.update_to_plan(inspection, old_cases, new_cases, plan["version"], po["content"],
                                           tests["content"], req.force)
            info = {k: result[k] for k in ("passed", "attempts", "totals", "reused", "summary", "model_used", "issues")}
            if not result["passed"]:
                return {**state, "update": info, "updated": False}
            sm = result["summary"]
            note = (f"Updated to plan v{plan['version']}: kept {', '.join(sm['kept']) or 'none'}; "
                    f"rewrote {', '.join(sm['rewritten']) or 'none'}"
                    + (f"; removed old {', '.join(sm['removed_old'])}" if sm["removed_old"] else ""))
            saved = versions.save_version(suite, meta["tests"], result["tests_code"],
                                          "model" if result["model_used"] else "python", note, inspection_id)
            versions.save_version(suite, META, json.dumps({**meta, "plan_version": plan["version"]}, indent=2),
                                  "model" if result["model_used"] else "python", note, inspection_id)
            diff = versions.diff_versions(suite, meta["tests"], tests["version"], saved["version"]) \
                if saved["created"] else None
            return {**_code_state(suite, inspection_id), "update": info, "updated": True, "diff": diff}
    finally:
        generate_lock.release()


@router.put("/inspections/{inspection_id}/code")
def save_code(inspection_id: str, req: SaveRequest):
    """The tester's edits become new versions. They are checked like generated code."""
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        state = _code_state(suite, inspection_id)
        if not state["exists"]:
            raise ValueError("There is no generated code yet.")
        _require_same_scan(state)
        allowed = {state["meta"]["page_object"], state["meta"]["tests"]}
        if set(req.files) - allowed:
            raise ValueError(f"Only these files can be edited: {sorted(allowed)}")
        for name, content in req.files.items():
            versions.save_version(suite, name, content, "user", "Edited by the tester", inspection_id)
        return _code_state(suite, inspection_id)


@router.post("/inspections/{inspection_id}/code/approve")
def approve(inspection_id: str, req: ApproveRequest):
    """Gate G3: the tester approves running exactly these versions."""
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        state = _code_state(suite, inspection_id)
        if not state["exists"]:
            raise ValueError("There is no code to approve.")
        _require_same_scan(state)
        on_screen = {f["name"]: f["version"] for f in state["files"]}
        if req.versions != on_screen:
            raise ValueError(f"You approved {req.versions} but the latest versions are {on_screen}. Reload and review.")
        if state["plan_unapproved"]:
            raise ValueError("The test plan is not approved (it was edited, or maintenance left a case that needs a "
                             "fix). Fix and approve the plan first (gate G2), then update the code to it.")
        if state["plan_outdated"]:
            raise ValueError("The approved test plan changed after this code was generated. Click \"Update code to the "
                             "new plan\" (tests of unchanged cases stay as you reviewed them), then approve again.")
        blocking = [i["message"] for i in test_plan.errors_of(state["issues"])]
        if blocking:
            raise ValueError("Fix these problems before approving: " + " | ".join(blocking[:5]))
        record = {"versions": on_screen, "plan_version": state["meta"]["plan_version"],
                  "inspection_id": inspection_id, "approved_at": datetime.now(timezone.utc).isoformat()}
        if not already_approved(suite, APPROVAL, record):
            versions.save_version(suite, APPROVAL, json.dumps(record, indent=2), "user",
                                  "Approved execution of " + ", ".join(f"{n} v{v}" for n, v in on_screen.items()),
                                  inspection_id)
        return _code_state(suite, inspection_id)
