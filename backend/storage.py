import json
import re
from datetime import datetime, timezone
from pathlib import Path

STORAGE_DIR = Path(__file__).resolve().parent.parent / "storage"
INSPECTIONS_DIR = STORAGE_DIR / "inspections"
SCREENSHOTS_DIR = STORAGE_DIR / "screenshots"
SELECTIONS_DIR = STORAGE_DIR / "selections"
MODEL_CALLS_DIR = STORAGE_DIR / "model_calls"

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

def save_selection(inspection_id, goal, element_ids):
    """Save the tester's goal and chosen elements for one inspection."""
    inspection = load_inspection(inspection_id)  # raises if the id is invalid or missing
    known = {el["element_id"] for el in inspection["elements"]}
    unknown = [i for i in element_ids if i not in known]
    if unknown:
        raise ValueError(f"Unknown element ids: {unknown}")

    data = {
        "inspection_id": inspection_id,
        "goal": goal,
        "element_ids": list(dict.fromkeys(element_ids)),  # remove duplicates, keep order
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }
    SELECTIONS_DIR.mkdir(parents=True, exist_ok=True)
    path = SELECTIONS_DIR / f"{inspection_id}.json"
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return data


def load_selection(inspection_id):
    """Load the saved selection, or an empty one if the tester hasn't saved any yet."""
    _check_id(inspection_id)
    path = SELECTIONS_DIR / f"{inspection_id}.json"
    if not path.exists():
        return {"inspection_id": inspection_id, "goal": "", "element_ids": [], "saved_at": None}
    return json.loads(path.read_text(encoding="utf-8"))

def append_model_call(inspection_id, record):
    """Add one model call to this inspection's log (one JSON object per line)."""
    _check_id(inspection_id)
    MODEL_CALLS_DIR.mkdir(parents=True, exist_ok=True)
    with open(MODEL_CALLS_DIR / f"{inspection_id}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def list_model_calls(inspection_id):
    _check_id(inspection_id)
    path = MODEL_CALLS_DIR / f"{inspection_id}.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]