"""Shared test setup.

The kept self-correction trails are written next to the real storage. Every test gets its own temporary
folders for them, so a test run can never put a fake trail into the tester's storage.
"""
import pytest

from backend import code_api, plan_api, storage


@pytest.fixture(autouse=True)
def _private_trail_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_api, "TRAILS_DIR", tmp_path / "plan_trails")
    monkeypatch.setattr(code_api, "CODE_TRAILS_DIR", tmp_path / "code_trails")
    monkeypatch.setattr(storage, "SELECTIONS_DIR", tmp_path / "selections")      # maintenance carries selections over
