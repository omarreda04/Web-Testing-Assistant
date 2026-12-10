"""Version history, text differences, restore, and model usage per page (Phase 2, step 6).

  GET  /inspections/{id}/history                every version of the plan, page object and tests; restore points;
                                                every model call for this page with the page-level average
  GET  /inspections/{id}/history/diff           text difference between two versions of one file
  POST /inspections/{id}/history/restore        one file back to an earlier version (same scan only)
  POST /inspections/{id}/history/restore-point  plan + page object + tests back to a state the tester approved

Rules:
  - A restore never deletes anything: the old content is saved again as a NEW version (source "restore").
  - Approvals are never restored. A restored version has a new number, so the plan approval (G2) and the
    execution approval (G3) must be given again, after review, like after any other change.
  - One file can only go back to a version made on the same scan as the current one: element ids and locators
    of another scan can mean different elements (el_4 is Submit in v1 but a checkbox in v2). To go back across
    scans (e.g. undo a maintenance), restore a point: all files move back together, pinned to their scan.
"""
import json
import threading

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend import codegen, versions
from backend.code_api import APPROVAL as CODE_APPROVAL, META, _code_state, translate_errors
from backend.plan_api import APPROVAL as PLAN_APPROVAL, PLAN, _state as plan_state, _suite_of
from backend.storage import list_inspections, list_model_calls, load_inspection


def _body(text):
    """Content without the generated header comments (they name a plan version or a scan), for comparing states."""
    return "\n".join(l for l in (text or "").splitlines() if not l.startswith("#")).strip()


def _content(suite, name, version):
    try:
        return versions.get_version(suite, name, version)["content"]
    except (FileNotFoundError, ValueError):
        return None

router = APIRouter(prefix="/api")
restore_lock = threading.Lock()


class RestoreRequest(BaseModel):
    name: str = Field(max_length=120)
    version: int = Field(ge=1)


class PointRequest(BaseModel):
    kind: str = Field(pattern=r"^(execution|plan)$")
    approval_version: int = Field(ge=1)       # the version of the approval record that defines the point


def _all(suite, name):
    try:
        return versions.list_versions(suite, name)
    except (FileNotFoundError, ValueError):
        return []


def _records(suite, name):
    """Every saved approval record (newest first), with the version number of the record itself."""
    out = []
    for v in _all(suite, name):
        out.append({**json.loads(versions.get_version(suite, name, v["version"])["content"]),
                    "record_version": v["version"], "saved_at": v["created_at"]})
    return out


def _files(suite):
    """The code file names: from the latest code meta (they depend only on the page)."""
    try:
        meta = json.loads(versions.get_version(suite, META)["content"])
        return meta["page_object"], meta["tests"]
    except FileNotFoundError:
        return None, None


def reheader(tests_code, scan, plan_version):
    """The tests file's header names the plan version and scan it belongs to (codegen checks it). A restored copy gets
    the header of the plan it belongs to now; the tests themselves and their spacing are kept exactly."""
    end = tests_code.find("\ndef test_")
    if end < 0:
        return tests_code
    prefix = tests_code[:end]
    gap = len(prefix) - len(prefix.rstrip("\n"))
    return codegen.tests_header(scan, plan_version).rstrip("\n") + "\n" * gap + tests_code[end:]


def _code_follows(suite, plan_saved, note):
    """After the plan is restored: if the code was made from a plan with exactly the same cases, it simply belongs to
    the restored plan version now (only the tests' header line changes). Then the code is not "outdated" for nothing
    and maintenance stays possible. Returns a sentence for the tester, or None if the code does not match."""
    try:
        meta = json.loads(versions.get_version(suite, META)["content"])
    except FileNotFoundError:
        return None
    if meta["plan_version"] == plan_saved["version"] or meta["inspection_id"] != plan_saved["inspection_id"]:
        return None
    old = json.loads(versions.get_version(suite, PLAN, meta["plan_version"])["content"])["cases"]
    new = json.loads(versions.get_version(suite, PLAN, plan_saved["version"])["content"])["cases"]
    if old != new:
        return None
    scan = load_inspection(meta["inspection_id"])
    tests = versions.get_version(suite, meta["tests"])
    versions.save_version(suite, meta["tests"], reheader(tests["content"], scan, plan_saved["version"]), "restore",
                          note, meta["inspection_id"], restored_from=tests["version"])
    versions.save_version(suite, META, json.dumps({**meta, "plan_version": plan_saved["version"]}, indent=2),
                          "restore", note, meta["inspection_id"])
    return ("The code was made from exactly these cases, so it now belongs to this plan version (only the tests' "
            "header line changed).")


def point_is_current(suite, record, plan, plan_scan, code_scan, current):
    """An approved state is current when the plan (and for an execution point the code) has the same content now,
    on the same scan. Compared by content: a restore saves the old content under a NEW version number."""
    if record["inspection_id"] != plan_scan or not plan.get("version"):
        return False
    if _content(suite, PLAN, record["plan_version"]) != _content(suite, PLAN, plan["version"]):
        return False
    for name, v in (record.get("versions") or {}).items():
        if code_scan != record["inspection_id"] or current.get(name) is None:
            return False
        if _body(_content(suite, name, v)) != _body(_content(suite, name, current[name])):
            return False
    return True


@router.get("/inspections/{inspection_id}/history")
def history(inspection_id: str):
    with translate_errors():
        inspection, suite = _suite_of(inspection_id)
        plan = plan_state(suite, inspection_id)
        code = _code_state(suite, inspection_id)
        po, tests = _files(suite)
        plan_ok = {r["plan_version"] for r in _records(suite, PLAN_APPROVAL)}
        exec_records = _records(suite, CODE_APPROVAL)
        run_ok = {(n, v) for r in exec_records for n, v in r["versions"].items()}
        current = {PLAN: plan.get("version"), **({f["name"]: f["version"] for f in code["files"]} if code["exists"] else {})}
        pinned = {PLAN: plan.get("plan_inspection_id"), po: (code.get("meta") or {}).get("inspection_id"),
                  tests: (code.get("meta") or {}).get("inspection_id")}
        files = []
        for name, label in ((PLAN, "Test plan (cases)"), (po, "Page object"), (tests, "Tests")):
            if not name:
                continue
            rows = []
            for v in _all(suite, name):
                reason = None
                if v["version"] == current.get(name):
                    reason = "This is the current version."
                elif pinned.get(name) and v["inspection_id"] != pinned[name] and v["inspection_id"] == inspection_id:
                    reason = (f"Made on this scan, but the {label.lower()} moved to scan {pinned[name]} "
                              "(after maintenance). One file alone cannot go back to another scan: restore a point "
                              "below, which brings the plan, page object and tests back together.")
                elif pinned.get(name) and v["inspection_id"] != pinned[name]:
                    reason = (f"Made on another scan ({v['inspection_id']}). Its element ids and locators may mean "
                              "different elements on the current scan; restore a point instead.")
                rows.append({**v, "current": v["version"] == current.get(name),
                             "approved": (v["version"] in plan_ok) if name == PLAN else ((name, v["version"]) in run_ok),
                             "same_scan_as_current": v["inspection_id"] == pinned.get(name),
                             "can_restore": reason is None and (not code["exists"] or name == PLAN or not code["stale"])
                                            and not (name == PLAN and plan.get("stale")),
                             "why_not": reason or ("Open the scan this belongs to first." if
                                                   (name == PLAN and plan.get("stale")) or (name != PLAN and code.get("stale"))
                                                   else None)})
            files.append({"name": name, "label": label, "versions": rows,
                          "pinned_scan": pinned.get(name)})

        points, seen = [], set()
        for r in exec_records:
            key = ("execution", r["inspection_id"], r["plan_version"], tuple(sorted(r["versions"].items())))
            if key in seen:            # the same versions approved twice: one restore point
                continue
            seen.add(key)
            points.append({"kind": "execution", "approval_version": r["record_version"], "approved_at": r.get("approved_at") or r["saved_at"],
                           "inspection_id": r["inspection_id"], "plan_version": r["plan_version"], "files": r["versions"],
                           "current": point_is_current(suite, r, plan, pinned.get(PLAN), pinned.get(po), current)})
        for r in _records(suite, PLAN_APPROVAL):
            key = ("plan", r["inspection_id"], r["plan_version"])
            if key in seen:
                continue
            seen.add(key)
            points.append({"kind": "plan", "approval_version": r["record_version"], "approved_at": r.get("approved_at") or r["saved_at"],
                           "inspection_id": r["inspection_id"], "plan_version": r["plan_version"], "files": {},
                           "via": r.get("via"), "current": point_is_current(suite, r, plan, pinned.get(PLAN), None, current)})
        points.sort(key=lambda p: p["approved_at"], reverse=True)
        for p in points:
            try:
                load_inspection(p["inspection_id"])
                p["scan_exists"] = True
            except (FileNotFoundError, ValueError):
                p["scan_exists"] = False

        # every model call for this page (all its scans): per-call usage + the page-level average
        calls = []
        for s in list_inspections():
            if versions.suite_id_for_url(s["url"]) != suite:     # the same page, however its address was typed
                continue
            for c in list_model_calls(s["inspection_id"]):
                calls.append({k: c.get(k) for k in ("called_at", "purpose", "model", "prompt_tokens", "completion_tokens",
                                                     "response_time_ms", "token_source", "reused", "attempt",
                                                     "failed", "error")}
                             | {"inspection_id": s["inspection_id"]})
        calls.sort(key=lambda c: c["called_at"] or "", reverse=True)
        fresh = [c for c in calls if not c["reused"] and not c["failed"]]
        failed = [c for c in calls if c["failed"]]
        usage = {"calls": calls, "fresh_calls": len(fresh),
                 "reused_results": sum(1 for c in calls if c["reused"]), "failed_calls": len(failed),
                 "failed_time_ms": sum(c["response_time_ms"] or 0 for c in failed),
                 "average_response_ms": round(sum(c["response_time_ms"] for c in fresh) / len(fresh)) if fresh else None,
                 "prompt_tokens": sum(c["prompt_tokens"] or 0 for c in fresh),
                 "completion_tokens": sum(c["completion_tokens"] or 0 for c in fresh)}
        return {"suite_id": suite, "files": files, "points": points, "usage": usage}


@router.get("/inspections/{inspection_id}/history/diff")
def diff(inspection_id: str, name: str = Query(..., max_length=120), a: int = Query(..., ge=1), b: int = Query(..., ge=1)):
    with translate_errors():
        _, suite = _suite_of(inspection_id)
        po, tests = _files(suite)
        if name not in (PLAN, po, tests):
            raise ValueError("Only the plan, the page object and the tests have a history here.")
        return versions.diff_versions(suite, name, a, b)


@router.post("/inspections/{inspection_id}/history/restore")
def restore_file(inspection_id: str, req: RestoreRequest):
    if not restore_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A restore is already running")
    try:
        with translate_errors():
            _, suite = _suite_of(inspection_id)
            row = next((f for f in history(inspection_id)["files"] if f["name"] == req.name), None)
            if row is None:
                raise ValueError("Only the plan, the page object and the tests can be restored.")
            v = next((x for x in row["versions"] if x["version"] == req.version), None)
            if v is None:
                raise FileNotFoundError(f"There is no version {req.version} of {req.name}.")
            if not v["can_restore"]:
                raise ValueError(v["why_not"] or "This version cannot be restored here.")
            before = next(x["version"] for x in row["versions"] if x["current"])
            if req.name == _files(suite)[1]:          # tests: keep the header of the plan the code belongs to now
                meta = json.loads(versions.get_version(suite, META)["content"])
                content = reheader(versions.get_version(suite, req.name, req.version)["content"],
                                   load_inspection(meta["inspection_id"]), meta["plan_version"])
                saved = versions.save_version(suite, req.name, content, "restore", f"Restored from v{req.version}",
                                              meta["inspection_id"], restored_from=req.version)
            else:
                saved = versions.restore_version(suite, req.name, req.version)
            follows = _code_follows(suite, saved, f"Follows plan v{saved['version']} (restored)") \
                if req.name == PLAN and saved.get("created") else None
            if not saved.get("created"):
                return {"restored": saved, "diff": None, "unchanged": True,
                        "message": f"Nothing restored: v{req.version} has the same content as the current version "
                                   f"(v{saved['version']}). Nothing was saved."}
            return {"restored": saved, "diff": versions.diff_versions(suite, req.name, before, saved["version"]),
                    "message": f"{req.name} v{req.version} is current again as v{saved['version']}. Review it and approve "
                               f"again ({'test plan, G2' if req.name == PLAN else 'execution, G3'})."
                               + (f" {follows}" if follows else "")}
    finally:
        restore_lock.release()


@router.post("/inspections/{inspection_id}/history/restore-point")
def restore_point(inspection_id: str, req: PointRequest):
    """All files of an approved state go back together, pinned to the scan they were made on."""
    if not restore_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A restore is already running")
    try:
        with translate_errors():
            _, suite = _suite_of(inspection_id)
            name = CODE_APPROVAL if req.kind == "execution" else PLAN_APPROVAL
            point = json.loads(versions.get_version(suite, name, req.approval_version)["content"])
            now = history(inspection_id)
            match = next((p for p in now["points"] if p["kind"] == req.kind and p["approval_version"] == req.approval_version), None)
            if match and match["current"]:
                return {"inspection_id": point["inspection_id"], "restored": {}, "unchanged": True,
                        "message": "Nothing restored: this approved state is already the current one. Nothing was saved."}
            scan_id = point["inspection_id"]
            scan = load_inspection(scan_id)             # the scan must still exist (raises FileNotFoundError)
            old_plan = versions.get_version(suite, PLAN, point["plan_version"])
            note = f"Restored the point approved at {point.get('approved_at', '?')[:16].replace('T', ' ')} ({req.kind})"
            plan_saved = versions.save_version(suite, PLAN, old_plan["content"], "restore", note, scan_id,
                                               restored_from=point["plan_version"])
            restored = {PLAN: plan_saved}
            code_note = None
            if req.kind == "execution":
                po, tests = list(point["versions"])
                for fname, fv in point["versions"].items():
                    content = versions.get_version(suite, fname, fv)["content"]
                    if fname == tests:      # its header names the plan version: now the restored copy of that plan
                        content = reheader(content, scan, plan_saved["version"])
                    restored[fname] = versions.save_version(suite, fname, content, "restore", note, scan_id,
                                                            restored_from=fv)
                # the code now belongs to the restored plan (same content as the version it was made from)
                versions.save_version(suite, META, json.dumps({"plan_version": plan_saved["version"], "inspection_id": scan_id,
                                                               "page_object": po, "tests": tests}, indent=2),
                                      "restore", note, scan_id)
            else:
                meta_po, _ = _files(suite)
                if meta_po:
                    code_note = _code_follows(suite, plan_saved, note) if plan_saved.get("created") else None
                    code_note = code_note or ("The code was not changed by this restore. After approving the plan, "
                                              "update or generate the code for it.")
            return {"inspection_id": scan_id, "restored": {k: v["version"] for k, v in restored.items()},
                    "message": f"Restored: {', '.join(f'{k} v{v['version']}' for k, v in restored.items())}, on scan {scan_id}. "
                               "Approvals are not restored: review and approve again." + (f" {code_note}" if code_note else "")}
    finally:
        restore_lock.release()
