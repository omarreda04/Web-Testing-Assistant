"""Version store for everything the tester and the assistant create (test plans, page objects, tests).

Every change is a new numbered version; nothing is overwritten. Versions live in SQLite
(storage/assistant.db), grouped into a "suite" (one per page) and an artifact name
such as "test_plan.json" or "pages/contact_page.py".
"""
import difflib
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

DB_PATH = Path(__file__).resolve().parent.parent / "storage" / "assistant.db"

SUITE_RE = re.compile(r"[a-z0-9\-]{1,80}")
NAME_RE = re.compile(r"[A-Za-z0-9_\-]+(/[A-Za-z0-9_\-]+)*\.(py|json|md|txt)")
MAX_CONTENT_CHARS = 200_000
SOURCES = {"model", "python", "user", "repair", "restore"}   # python = written by our code, not the model

SCHEMA = """
CREATE TABLE IF NOT EXISTS versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    suite_id      TEXT NOT NULL,
    name          TEXT NOT NULL,
    version       INTEGER NOT NULL,
    content       TEXT NOT NULL,
    source        TEXT NOT NULL,
    note          TEXT NOT NULL DEFAULT '',
    inspection_id TEXT,
    restored_from INTEGER,
    created_at    TEXT NOT NULL,
    UNIQUE (suite_id, name, version)
)
"""


@contextmanager
def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)  # autocommit; transactions are explicit
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def _write():
    with _connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # one writer at a time, so version numbers can never collide
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def _check(suite_id, name=None):
    if not SUITE_RE.fullmatch(suite_id):
        raise ValueError("Invalid suite id")
    if name is not None and not NAME_RE.fullmatch(name):
        raise ValueError("Invalid artifact name (use letters, digits, _ - and / with a .py, .json, .md or .txt ending)")


def _public(row, with_content=False):
    out = {
        "suite_id": row["suite_id"], "name": row["name"], "version": row["version"],
        "source": row["source"], "note": row["note"], "inspection_id": row["inspection_id"],
        "restored_from": row["restored_from"], "created_at": row["created_at"],
        "chars": len(row["content"]),
    }
    if with_content:
        out["content"] = row["content"]
    return out


def suite_id_for_url(url):
    """One suite per page: the same URL always gives the same suite, so a rescan finds the same tests."""
    p = urlparse(url)
    slug = re.sub(r"[^a-z0-9]+", "-", f"{p.netloc}{p.path}".lower()).strip("-")[:80].strip("-")
    return slug or "page"


def _latest(conn, suite_id, name):
    return conn.execute(
        "SELECT * FROM versions WHERE suite_id=? AND name=? ORDER BY version DESC LIMIT 1",
        (suite_id, name)).fetchone()


def save_version(suite_id, name, content, source, note="", inspection_id=None, restored_from=None, even_if_same=False):
    """Save content as the next version. Identical content is not saved again (created=False), unless even_if_same:
    maintenance must record that a plan moved to a new scan even when no element id changed (the text is the same)."""
    _check(suite_id, name)
    if source not in SOURCES:
        raise ValueError(f"source must be one of {sorted(SOURCES)}")
    content = content.replace("\r\n", "\n")  # Windows and browser line endings must not look like changes
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError("Content is too large")
    with _write() as conn:
        latest = _latest(conn, suite_id, name)
        if latest and latest["content"] == content and not even_if_same:
            return {**_public(latest), "created": False}
        version = latest["version"] + 1 if latest else 1
        conn.execute(
            "INSERT INTO versions (suite_id, name, version, content, source, note, inspection_id, restored_from, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (suite_id, name, version, content, source, note, inspection_id, restored_from,
             datetime.now(timezone.utc).isoformat()))
        return {**_public(_latest(conn, suite_id, name)), "created": True}


def list_artifacts(suite_id):
    _check(suite_id)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT name, MAX(version) AS latest_version, COUNT(*) AS version_count, MAX(created_at) AS updated_at"
            " FROM versions WHERE suite_id=? GROUP BY name ORDER BY name", (suite_id,)).fetchall()
    return [dict(r) for r in rows]


def list_versions(suite_id, name):
    _check(suite_id, name)
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM versions WHERE suite_id=? AND name=? ORDER BY version DESC", (suite_id, name)).fetchall()
    return [_public(r) for r in rows]


def get_version(suite_id, name, version=None):
    """One version with its content (the latest if version is None)."""
    _check(suite_id, name)
    with _connect() as conn:
        if version is None:
            row = _latest(conn, suite_id, name)
        else:
            row = conn.execute("SELECT * FROM versions WHERE suite_id=? AND name=? AND version=?",
                               (suite_id, name, version)).fetchone()
    if row is None:
        raise FileNotFoundError(f"No version {version if version is not None else '(any)'} of {name}")
    return _public(row, with_content=True)


def diff_versions(suite_id, name, a, b):
    """Unified text diff from version a to version b."""
    old = get_version(suite_id, name, a)["content"].splitlines()
    new = get_version(suite_id, name, b)["content"].splitlines()
    lines = list(difflib.unified_diff(old, new, fromfile=f"{name} v{a}", tofile=f"{name} v{b}", lineterm=""))
    added = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
    removed = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
    return {"name": name, "from": a, "to": b, "identical": not lines, "added": added, "removed": removed,
            "diff": "\n".join(lines)}


def restore_version(suite_id, name, version):
    """Make an old version current again by saving it as a NEW version, so history is never lost."""
    old = get_version(suite_id, name, version)
    return save_version(suite_id, name, old["content"], "restore", note=f"Restored from v{version}",
                        inspection_id=old["inspection_id"], restored_from=version)
