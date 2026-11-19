from pathlib import Path
from fastapi.staticfiles import StaticFiles

import subprocess
import threading

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field


from backend.runner_client import run_inspector
from backend.storage import list_inspections, load_inspection, screenshot_path, load_selection, save_selection

app = FastAPI(title="Human-in-the-Loop Web Testing Assistant")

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
        raise HTTPException(status_code=504, detail="Inspection timed out")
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

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")