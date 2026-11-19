import sys

from backend.runner_client import run_inspector
from backend.storage import list_inspections, load_inspection

DEFAULT_URL = "https://webdriveruniversity.com/Login-Portal/index.html"

if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    inspection_id = run_inspector(url)
    print("Inspection saved:", inspection_id)

    data = load_inspection(inspection_id)
    print("Reloaded from disk, elements:", data["element_count"])

    print("\nAll saved inspections:")
    for s in list_inspections():
        print(f"  {s['inspection_id']}  ({s['element_count']} elements)")