from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend import versions
from backend.storage import load_inspection

router = APIRouter(prefix="/api")


class SaveRequest(BaseModel):
    name: str = Field(max_length=120)
    content: str
    note: str = Field(default="", max_length=200)
    inspection_id: str | None = Field(default=None, max_length=200)


class RestoreRequest(BaseModel):
    name: str = Field(max_length=120)
    version: int = Field(ge=1)


@contextmanager
def translate_errors():
    try:
        yield
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/inspections/{inspection_id}/suite")
def get_suite(inspection_id: str):
    """Which suite (set of tests) belongs to the page of this inspection."""
    with translate_errors():
        page_url = load_inspection(inspection_id)["page"]["url"]
        return {"suite_id": versions.suite_id_for_url(page_url)}


@router.get("/suites/{suite_id}/artifacts")
def list_artifacts(suite_id: str):
    with translate_errors():
        return versions.list_artifacts(suite_id)


@router.get("/suites/{suite_id}/versions")
def list_versions(suite_id: str, name: str = Query(...)):
    with translate_errors():
        return versions.list_versions(suite_id, name)


@router.get("/suites/{suite_id}/version")
def get_version(suite_id: str, name: str = Query(...), version: int | None = Query(default=None, ge=1)):
    with translate_errors():
        return versions.get_version(suite_id, name, version)


@router.get("/suites/{suite_id}/diff")
def get_diff(suite_id: str, name: str = Query(...), a: int = Query(..., ge=1), b: int = Query(..., ge=1)):
    with translate_errors():
        return versions.diff_versions(suite_id, name, a, b)


@router.post("/suites/{suite_id}/save")
def save(suite_id: str, req: SaveRequest):
    """The tester's own edit becomes a new version."""
    with translate_errors():
        return versions.save_version(suite_id, req.name, req.content, "user", req.note, req.inspection_id)


@router.post("/suites/{suite_id}/restore")
def restore(suite_id: str, req: RestoreRequest):
    with translate_errors():
        return versions.restore_version(suite_id, req.name, req.version)
