"""HTTP endpoints for the test plan: generate, read, edit (save) and approve."""
import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend import test_plan, versions
from backend.model_client import ModelError
from backend.storage import load_inspection, load_selection

router = APIRouter(prefix="/api")

PLAN = "test_plan.json"
APPROVAL = "plan_approval.json"
generate_lock = threading.Lock()   # one model generation at a time (free tiers are rate limited)


class GenerateRequest(BaseModel):
    requirements: str = Field(default="", max_length=2000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=10)
    force: bool = False            # True = "Regenerate": skip the cache and ask the model again


class PlanBody(BaseModel):
    requirements: str = Field(default="", max_length=2000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=10)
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
    return {q.strip()[:300]: a.strip()[:500] for q, a in answers.items() if q.strip()}


def _suite_and_ids(inspection_id):
    inspection = load_inspection(inspection_id)
    suite = versions.suite_id_for_url(inspection["page"]["url"])
    return inspection, suite, {e["element_id"] for e in inspection["elements"]}


def _content(plan, requirements, answers):
    return json.dumps({"requirements": requirements, "answers": answers,
                       "questions": plan["questions"], "cases": plan["cases"]}, indent=2, ensure_ascii=False)


def _state(suite, valid_ids):
    """Latest saved plan + whether that exact version is approved."""
    try:
        v = versions.get_version(suite, PLAN)
    except FileNotFoundError:
        return {"suite_id": suite, "exists": False}
    data = json.loads(v["content"])
    issues = test_plan.validate_plan(
        {"cases": [test_plan.normalize_case(c) for c in data.get("cases", [])],
         "questions": data.get("questions", [])}, valid_ids)
    approval = None
    try:
        a = json.loads(versions.get_version(suite, APPROVAL)["content"])
        approval = a if a.get("plan_version") == v["version"] else None   # an edit after approval cancels it
    except FileNotFoundError:
        pass
    return {"suite_id": suite, "exists": True, "version": v["version"], "source": v["source"], "note": v["note"],
            "created_at": v["created_at"], "plan": data, "issues": issues,
            "can_approve": not test_plan.errors_of(issues), "approval": approval}


@router.get("/inspections/{inspection_id}/plan")
def get_plan(inspection_id: str):
    with translate_errors():
        _, suite, ids = _suite_and_ids(inspection_id)
        return _state(suite, ids)


@router.post("/inspections/{inspection_id}/plan/generate")
def generate(inspection_id: str, req: GenerateRequest):
    if not generate_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A plan is already being generated")
    try:
        with translate_errors():
            inspection, suite, ids = _suite_and_ids(inspection_id)
            selection = load_selection(inspection_id)
            requirements, answers = req.requirements.strip(), _clean_answers(req.answers)
            if not requirements and not selection["goal"]:
                raise ValueError("Write some requirements (or a testing goal) first.")
            result = test_plan.generate_plan(inspection, selection, requirements, answers, req.force)
            if result["reused"]:     # same input as before: the saved version already holds this plan
                note = "Reused an identical earlier result"
            else:
                note = (f"Self-correction: {result['totals']['calls']} call(s), "
                        f"best attempt #{result['best_attempt']}, "
                        f"{len(test_plan.errors_of(result['issues']))} problem(s) left")
            saved = versions.save_version(suite, PLAN, _content(result["plan"], requirements, answers),
                                          "model", note, inspection_id)
            return {**_state(suite, ids), "generation": {k: result[k] for k in
                    ("passed", "best_attempt", "attempts", "totals", "reused", "model", "scope")},
                    "saved_new_version": saved["created"]}
    finally:
        generate_lock.release()


@router.put("/inspections/{inspection_id}/plan")
def save_plan(inspection_id: str, body: PlanBody):
    """The tester's own edits (add / change / delete cases) become a new version."""
    with translate_errors():
        _, suite, ids = _suite_and_ids(inspection_id)
        cases = []
        for n, c in enumerate(body.cases, 1):
            nc = test_plan.normalize_case(c)
            nc["id"] = f"TC-{n}"
            cases.append(nc)
        plan = {"cases": cases, "questions": test_plan.normalize_questions(body.questions)}
        versions.save_version(suite, PLAN, _content(plan, body.requirements.strip(), _clean_answers(body.answers)),
                              "user", "Edited by the tester", inspection_id)
        return _state(suite, ids)


@router.post("/inspections/{inspection_id}/plan/approve")
def approve_plan(inspection_id: str, req: ApproveRequest):
    with translate_errors():
        _, suite, ids = _suite_and_ids(inspection_id)
        state = _state(suite, ids)
        if not state["exists"]:
            raise ValueError("There is no plan to approve.")
        if req.version != state["version"]:
            raise ValueError(f"You approved v{req.version} but the latest plan is v{state['version']}. Reload and review it.")
        blocking = [i["message"] for i in test_plan.errors_of(state["issues"])]
        if blocking:
            raise ValueError("Fix these problems before approving: " + " | ".join(blocking[:5]))
        record = {"plan_version": state["version"], "case_count": len(state["plan"]["cases"]),
                  "approved_at": datetime.now(timezone.utc).isoformat()}
        versions.save_version(suite, APPROVAL, json.dumps(record, indent=2), "user",
                              f"Approved test plan v{state['version']}", inspection_id)
        return _state(suite, ids)
