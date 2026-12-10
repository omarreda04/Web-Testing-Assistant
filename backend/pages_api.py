"""The home screen: one entry per page (all scans of one URL), with where its workflow stands.

  GET /api/pages   newest page first: title, url, scans, the latest scan, and the status of plan (G2),
                   code (G3), the last run and recorded bugs. Read only; no model call.
"""
import json

from fastapi import APIRouter

from backend import versions
from backend.code_api import _code_state
from backend.plan_api import _state as plan_state
from backend.run_api import RUNS_DIR, recorded_bugs
from backend.storage import list_inspections, load_selection

router = APIRouter(prefix="/api")


def _runs_by_suite():
    """The newest run of every suite (one pass over the run folders)."""
    out = {}
    for d in sorted(RUNS_DIR.glob("r*"), reverse=True) if RUNS_DIR.exists() else []:
        try:
            r = json.loads((d / "run.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        out.setdefault(r.get("suite_id"), {k: r.get(k) for k in ("run_id", "started_at", "status", "summary", "selected_cases")})
    return out


def _status(suite, scan_id):
    """Where the page's workflow stands, seen from its newest scan."""
    try:
        plan = plan_state(suite, scan_id)
    except (FileNotFoundError, ValueError):
        plan = {"exists": False}
    try:
        code = _code_state(suite, scan_id)
    except (FileNotFoundError, ValueError):
        code = {"exists": False}
    try:
        bugs = len(recorded_bugs(suite))
    except (FileNotFoundError, ValueError):
        bugs = 0
    try:
        sel = load_selection(scan_id)
        inspected = bool((sel.get("goal") or "").strip() and sel.get("element_ids"))
    except (FileNotFoundError, ValueError, json.JSONDecodeError):
        inspected = False
    return {
        "inspect": {"done": inspected},          # a goal and at least one element are saved for the newest scan
        "plan": {"exists": plan.get("exists", False), "version": plan.get("version"),
                 "approved": bool(plan.get("approval")), "on_older_scan": bool(plan.get("stale"))},
        "code": {"exists": code.get("exists", False), "approved": bool(code.get("approval")),
                 "on_older_scan": bool(code.get("stale"))},
        "bugs": bugs,
    }


@router.get("/pages")
def pages():
    groups = {}
    for s in list_inspections():                 # newest scan first
        suite = versions.suite_id_for_url(s["url"])
        g = groups.setdefault(suite, {"suite_id": suite, "url": s["url"], "title": s["title"], "scans": 0,
                                      "latest_scan": s["inspection_id"], "latest_at": s["inspected_at"],
                                      "element_count": s["element_count"]})
        g["scans"] += 1
    runs = _runs_by_suite()
    out = []
    for suite, g in groups.items():
        out.append({**g, **_status(suite, g["latest_scan"]), "last_run": runs.get(suite)})
    out.sort(key=lambda p: max(p["latest_at"] or "", (p["last_run"] or {}).get("started_at") or ""), reverse=True)
    return out
