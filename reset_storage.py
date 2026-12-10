"""Start from an empty assistant: delete everything it has saved (scans, plans, code, versions, runs, logs).

Usage (from the repo root, best with the assistant stopped: Ctrl+C in its terminal):
    python reset_storage.py             # shows what will go, asks you to type "yes", then deletes it
    python reset_storage.py --yes       # deletes without asking
    python reset_storage.py --backup    # moves everything to storage_backup_<date-time>/ instead of deleting

Only the storage/ folder is touched. storage/inspections/.gitkeep stays, because git needs it.
"""
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STORAGE = ROOT / "storage"
KEEP = {STORAGE / "inspections" / ".gitkeep"}


def describe(item):
    if item.is_dir():
        files = [f for f in item.rglob("*") if f.is_file() and f not in KEEP]
        return f"{item.name}/  ({len(files)} files)"
    return f"{item.name}  ({item.stat().st_size // 1024} KB)"


def remove(item):
    """Delete one top-level item of storage/, but keep the files git needs."""
    if item.is_dir():
        for child in item.iterdir():
            if child in KEEP:
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()
        if not any(item.iterdir()):
            item.rmdir()
    else:
        item.unlink()


def main(args):
    backup, ask = "--backup" in args, "--yes" not in args
    items = [i for i in sorted(STORAGE.iterdir()) if i not in KEEP] if STORAGE.exists() else []
    items = [i for i in items if not (i.is_dir() and all(f in KEEP for f in i.rglob("*") if f.is_file()))]
    if not items:
        print("storage/ is already empty. Nothing to do.")
        return 0

    print("This is everything the assistant has saved:")
    for i in items:
        print("  -", describe(i))
    action = "MOVED to a backup folder" if backup else "DELETED for good (it is not in git, so it cannot be undone)"
    print(f"\nIt will be {action}.")
    if ask and input('Type "yes" to continue: ').strip().lower() != "yes":
        print("Cancelled. Nothing was changed.")
        return 1

    try:
        if backup:
            target = ROOT / f"storage_backup_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}"
            target.mkdir()
            for i in items:
                if i.name == "inspections":                 # keep .gitkeep in place, move the rest
                    (target / "inspections").mkdir()
                    for child in i.iterdir():
                        if child not in KEEP:
                            shutil.move(str(child), str(target / "inspections" / child.name))
                else:
                    shutil.move(str(i), str(target / i.name))
            print(f"Done. Everything is in {target.name}/ (git ignores it). Delete that folder when you no longer need it.")
        else:
            for i in items:
                remove(i)
            print("Done. storage/ is empty; the assistant recreates its folders and database by itself.")
    except PermissionError as e:
        print(f"\nA file is in use, so not everything could be removed: {e.filename}\n"
              "Stop the assistant (Ctrl+C in its terminal), close any open video or screenshot, and run this again.")
        return 2
    print("In the browser, press Ctrl+F5 so the page forgets what it was showing.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
