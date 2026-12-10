from datetime import datetime, timezone
from pathlib import Path
from fastapi.staticfiles import StaticFiles

import subprocess
import threading
import time

from backend.versions_api import router as versions_router
from backend.plan_api import router as plan_router
from backend.code_api import router as code_router
from backend.run_api import router as run_router
from backend.maintenance_api import router as maintenance_router
from backend.history_api import router as history_router
from backend.pages_api import router as pages_router

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.prompts import build_messages
from backend.self_correct import log_failed_call
from backend.model_client import ModelError, call_model
from backend.runner_client import run_inspector
from backend.storage import list_inspections, load_inspection, screenshot_path, load_selection, save_selection, append_model_call, list_model_calls

app = FastAPI(title="Human-in-the-Loop Web Testing Assistant")


@app.middleware("http")
async def always_fresh_frontend(request, call_next):
    """Without this header a browser may keep showing an old copy of index.html / *.js after an update
    (it happened during development). no-cache = always ask the server; unchanged files cost a 304 only."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

# Only one browser inspection at a time, so the tester never gets two Chrome windows fighting
inspect_lock = threading.Lock()


class InspectRequest(BaseModel):
    url: str


@app.post("/api/inspect")
def inspect(req: InspectRequest):
    """Run the inspector (separate process) on a URL and return the saved inspection."""
    if not inspect_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Another inspection is already running")
    try:
        inspection_id = run_inspector(req.url.strip())
        return load_inspection(inspection_id)
    except ValueError as e:                       # bad URL
        raise HTTPException(status_code=400, detail=str(e))
    except subprocess.TimeoutExpired:             # page too slow, runner was killed
        raise HTTPException(status_code=504, detail="it took longer than 120 s and was stopped")
    except RuntimeError as e:                     # runner failed (404 page, browser error...)
        raise HTTPException(status_code=502, detail=str(e))
    finally:
        inspect_lock.release()


@app.get("/api/inspections")
def get_inspections():
    return list_inspections()


@app.get("/api/inspections/{inspection_id}")
def get_inspection(inspection_id: str):
    try:
        return load_inspection(inspection_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid inspection id")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Inspection not found")


@app.get("/api/inspections/{inspection_id}/screenshot")
def get_screenshot(inspection_id: str):
    try:
        return FileResponse(screenshot_path(inspection_id), media_type="image/png")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid inspection id")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Screenshot not found")

class SelectionRequest(BaseModel):
    goal: str = Field(default="", max_length=1000)
    element_ids: list[str] = Field(default_factory=list, max_length=200)


@app.get("/api/inspections/{inspection_id}/selection")
def get_selection(inspection_id: str):
    try:
        return load_selection(inspection_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid inspection id")


@app.put("/api/inspections/{inspection_id}/selection")
def put_selection(inspection_id: str, req: SelectionRequest):
    try:
        return save_selection(inspection_id, req.goal.strip(), req.element_ids)
    except ValueError as e:                # bad id or unknown element ids
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Inspection not found")

@app.post("/api/inspections/{inspection_id}/analyze")
def analyze(inspection_id: str):
    """Send the tester's goal + selected elements to the model and log the call."""
    try:
        inspection = load_inspection(inspection_id)
        selection = load_selection(inspection_id)
        messages = build_messages(inspection, selection)
        started = time.perf_counter()
        result = call_model(messages)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Inspection not found")
    except ModelError as e:
        log_failed_call(inspection_id, "summarize_selection", e, started)
        raise HTTPException(status_code=e.status, detail=str(e))

    record = {
        "called_at": datetime.now(timezone.utc).isoformat(),
        "purpose": "summarize_selection",
        "element_ids": selection["element_ids"],
        "prompt_chars": sum(len(m["content"]) for m in messages),
        "prompt": messages,
        **result,
    }
    append_model_call(inspection_id, record)
    return record


@app.get("/api/inspections/{inspection_id}/model-calls")
def get_model_calls(inspection_id: str):
    try:
        calls = list_model_calls(inspection_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid inspection id")
    slim = [{k: v for k, v in c.items() if k not in ("prompt", "answer")} for c in calls]
    # reused results cost no model time; failed calls brought no answer: both stay out of the average
    times = [c["response_time_ms"] for c in calls if not c.get("reused") and not c.get("failed")]
    avg = round(sum(times) / len(times)) if times else None
    return {"calls": slim, "average_response_ms": avg, "fresh_calls": len(times),
            "reused_results": sum(1 for c in calls if c.get("reused")),
            "failed_calls": sum(1 for c in calls if c.get("failed"))}

app.include_router(versions_router)
app.include_router(plan_router)
app.include_router(code_router)
app.include_router(run_router)
app.include_router(maintenance_router)
app.include_router(history_router)
app.include_router(pages_router)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

