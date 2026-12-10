"""HTTP endpoints for the test plan: generate, read, edit (save) and approve."""
import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import test_plan, versions
from backend.model_client import ModelError
from backend.prompts import locator_code
from backend.storage import STORAGE_DIR, load_inspection, load_selection

router = APIRouter(prefix="/api")

PLAN = "test_plan.json"
APPROVAL = "plan_approval.json"
generate_lock = threading.Lock()   # one model generation at a time (free tiers are rate limited)
TRAILS_DIR = STORAGE_DIR / "plan_trails"   # the self-correction trail of the last generation, per page
TRAIL_KEYS = ("passed", "best_attempt", "attempts", "totals", "reused", "model", "scope", "left_out", "dropped")


def _save_trail(suite, generation, version):
    """Keep the trail of the last generation, so it is still shown after a reload or a reuse."""
    TRAILS_DIR.mkdir(parents=True, exist_ok=True)
    data = {**generation, "plan_version": version, "at": datetime.now(timezone.utc).isoformat()}
    (TRAILS_DIR / f"{suite}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _load_trail(suite):
    try:
        return json.loads((TRAILS_DIR / f"{suite}.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


class GenerateRequest(BaseModel):
    requirements: str = Field(default="", max_length=2000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=test_plan.MAX_ANSWERS)
    force: bool = False            # True = "Regenerate": skip the cache and ask the model again
    keep_cases: bool = False       # True = "Regenerate with my answers": the model keeps the current cases


class PlanBody(BaseModel):
    requirements: str = Field(default="", max_length=2000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=test_plan.MAX_ANSWERS)
    questions: list[str] = Field(default_factory=list, max_length=20)
    cases: list[dict] = Field(default_factory=list, max_length=100)


class ApproveRequest(BaseModel):
    version: int = Field(ge=1)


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


def _clean_answers(answers):
    """An empty answer is no answer: it is dropped, so a tester can take an answer back by clearing it."""
    return {q.strip()[:300]: a.strip()[:500] for q, a in answers.items() if q.strip() and a.strip()}


def _suite_of(inspection_id):
    inspection = load_inspection(inspection_id)
    return inspection, versions.suite_id_for_url(inspection["page"]["url"])


CASE_ORDER = ("id", "title", "type", "element_ids", "steps", "expected", "basis")


def _content(plan, requirements, answers):
    """The plan as stored text. Every case is written in ONE fixed field order, whoever made it (model or tester):
    the version store skips identical text, so the same plan must always give the same text."""
    cases = [{**{k: c[k] for k in CASE_ORDER if k in c}, **{k: v for k, v in c.items() if k not in CASE_ORDER}}
             for c in plan["cases"]]
    # An answered question lives in "answers" only, never also in the open "questions": generation stores it that
    # way, and the page sends answered questions back with the open ones (it shows both).
    answered = {q.strip().lower() for q, a in answers.items() if a.strip()}
    questions = [q for q in plan["questions"] if q.strip().lower() not in answered]
    return json.dumps({"requirements": requirements, "answers": answers,
                       "questions": questions, "cases": cases}, indent=2, ensure_ascii=False)


def _describe(el):
    """A short, readable description of an element, looked up in the scan (never copied into the plan)."""
    best = next((c for c in el["candidate_locators"] if c["unique"]), None)
    return {"name": el.get("display_name") or el["tag"], "tag": el["tag"], "type": el.get("type", ""),
            "locator": locator_code(best) if best else None}


def _pinned_scan(v):
    """The inspection this plan version was built on. element_ids like el_4 only mean something there."""
    try:
        return load_inspection(v["inspection_id"]) if v["inspection_id"] else None
    except (FileNotFoundError, ValueError):
        return None


def _state(suite, current_inspection_id):
    """Latest saved plan, checked against the scan it was built on, + whether that exact version is approved."""
    try:
        v = versions.get_version(suite, PLAN)
    except FileNotFoundError:
        return {"suite_id": suite, "exists": False}
    data = json.loads(v["content"])
    pinned = _pinned_scan(v)
    if pinned:
        by_id = {e["element_id"]: e for e in pinned["elements"]}
        issues = test_plan.validate_plan(
            {"cases": [test_plan.normalize_case(c) for c in data.get("cases", [])],
             "questions": data.get("questions", [])}, set(by_id), (), test_plan.no_locator_ids(pinned),
            test_plan.observed_corpus(pinned), test_plan.output_texts(pinned))
        used = {i for c in data.get("cases", []) for i in test_plan.normalize_case(c)["element_ids"]}
        elements = {i: _describe(by_id[i]) for i in sorted(used) if i in by_id}
    else:
        issues = [{"severity": "error", "message": f"The scan this plan was built on ({v['inspection_id']}) "
                                                   "is missing, so its element ids cannot be checked."}]
        elements = {}
    stale = v["inspection_id"] != current_inspection_id    # the tester is looking at a different scan
    old_scan = bool(pinned) and "outputs" not in pinned    # made before the inspector recorded message areas
    approval = None
    try:
        a = json.loads(versions.get_version(suite, APPROVAL)["content"])
        approval = a if a.get("plan_version") == v["version"] else None   # an edit after approval cancels it
    except FileNotFoundError:
        pass
    return {"suite_id": suite, "exists": True, "version": v["version"], "source": v["source"], "note": v["note"],
            "created_at": v["created_at"], "plan": data, "issues": issues, "elements": elements,
            "plan_inspection_id": v["inspection_id"], "stale": stale, "old_scan": old_scan,
            "can_approve": not stale and not test_plan.errors_of(issues), "approval": approval,
            "trail": _load_trail(suite)}


def _require_same_scan(state):
    """Edits and approval only on the scan the plan was built on. Moving to a new scan = maintenance (gate G4)."""
    if state["exists"] and state["stale"]:
        raise HTTPException(status_code=409, detail=(
            f"This plan was built on scan {state['plan_inspection_id']}. Open that scan to edit or approve it, "
            "or run maintenance to move the plan to the new scan."))


@router.get("/inspections/{inspection_id}/plan")
def get_plan(inspection_id: str):
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        return _state(suite, inspection_id)


@router.post("/inspections/{inspection_id}/plan/generate")
def generate(inspection_id: str, req: GenerateRequest):
    if not generate_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A plan is already being generated")
    try:
        with translate_errors():
            inspection, suite = _suite_of(inspection_id)     # a new plan is pinned to THIS scan
            selection = load_selection(inspection_id)
            requirements, answers = req.requirements.strip(), _clean_answers(req.answers)
            if not requirements and not selection["goal"]:
                raise ValueError("Write some requirements (or a testing goal) first.")
            previous = []
            if req.keep_cases:          # only the plan of THIS scan: element ids mean nothing on another one
                current = _state(suite, inspection_id)
                if current["exists"] and not current["stale"]:
                    previous = current["plan"]["cases"]
            result = test_plan.generate_plan(inspection, selection, requirements, answers, req.force, previous)
            # a reused result is the answer of an earlier generation: its calls, attempt and problems are those
            # of that generation, so they are kept in the note instead of being replaced by "reused"
            note = (f"Self-correction: {result['totals']['calls']} call(s), "
                    f"best attempt #{result['best_attempt']}, "
                    f"{len(test_plan.errors_of(result['issues']))} problem(s) left")
            if result["reused"]:
                note = "Reused an identical earlier result (0 tokens this time). " + note
            saved = versions.save_version(suite, PLAN, _content(result["plan"], requirements, answers),
                                          "model", note, inspection_id)
            generation = {k: result.get(k) for k in TRAIL_KEYS}
            _save_trail(suite, generation, saved["version"])
            return {**_state(suite, inspection_id), "generation": generation,
                    "saved_new_version": saved["created"]}
    finally:
        generate_lock.release()


@router.put("/inspections/{inspection_id}/plan")
def save_plan(inspection_id: str, body: PlanBody):
    """The tester's own edits (add / change / delete cases) become a new version."""
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        _require_same_scan(_state(suite, inspection_id))
        cases = []
        for n, c in enumerate(body.cases, 1):
            nc = test_plan.normalize_case(c)
            nc["id"] = f"TC-{n}"
            cases.append(nc)
        plan = {"cases": cases, "questions": test_plan.normalize_questions(body.questions)}
        versions.save_version(suite, PLAN, _content(plan, body.requirements.strip(), _clean_answers(body.answers)),
                              "user", "Edited by the tester", inspection_id)
        return _state(suite, inspection_id)


def already_approved(suite, name, record):
    """True if the latest approval record approves exactly the same thing (the time aside): no second record."""
    try:
        last = json.loads(versions.get_version(suite, name)["content"])
    except FileNotFoundError:
        return False
    keep = lambda r: {k: v for k, v in r.items() if k not in ("approved_at", "via")}
    return keep(last) == keep(record)


@router.post("/inspections/{inspection_id}/plan/approve")
def approve_plan(inspection_id: str, req: ApproveRequest):
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        state = _state(suite, inspection_id)
        if not state["exists"]:
            raise ValueError("There is no plan to approve.")
        _require_same_scan(state)
        if req.version != state["version"]:
            raise ValueError(f"You approved v{req.version} but the latest plan is v{state['version']}. Reload and review it.")
        blocking = [i["message"] for i in test_plan.errors_of(state["issues"])]
        if blocking:
            raise ValueError("Fix these problems before approving: " + " | ".join(blocking[:5]))
        record = {"plan_version": state["version"], "inspection_id": inspection_id,
                  "case_count": len(state["plan"]["cases"]),
                  "approved_at": datetime.now(timezone.utc).isoformat()}
        if not already_approved(suite, APPROVAL, record):
            versions.save_version(suite, APPROVAL, json.dumps(record, indent=2), "user",
                                  f"Approved test plan v{state['version']}", inspection_id)
        return _state(suite, inspection_id)
