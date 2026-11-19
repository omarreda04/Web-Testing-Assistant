import json
import re
from pathlib import Path

STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage"
INSPECTIONS_DIR = STORAGE_DIR / "inspections"
SCREENSHOTS_DIR = STORAGE_DIR / "screenshots"

ID_PATTERN = re.compile(r"[A-Za-z0-9_\-]+")


def _check_id(inspection_id):
    # Only plain characters are allowed, so an id can never point outside storage/
    if not ID_PATTERN.fullmatch(inspection_id):
        raise ValueError("Invalid inspection id")


def load_inspection(inspection_id):
    """Load one saved inspection by id."""
    _check_id(inspection_id)
    path = INSPECTIONS_DIR / f"{inspection_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"No inspection named {inspection_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def screenshot_path(inspection_id):
    """Path of the screenshot PNG for an inspection."""
    _check_id(inspection_id)
    path = SCREENSHOTS_DIR / f"{inspection_id}.png"
    if not path.exists():
        raise FileNotFoundError(f"No screenshot for {inspection_id}")
    return path


def list_inspections():
    """Short summaries of all saved inspections, newest first."""
    INSPECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    summaries = []
    for path in sorted(INSPECTIONS_DIR.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            summaries.append({
                "inspection_id": data["inspection_id"],
                "url": data["page"]["url"],
                "title": data["page"]["title"],
                "inspected_at": data["page"]["inspected_at"],
                "element_count": data["element_count"],
            })
        except (KeyError, json.JSONDecodeError):
            continue  # skip files from older formats instead of crashing
    return summaries