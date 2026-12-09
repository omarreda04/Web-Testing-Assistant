import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "runner"))
from test_runner import readable_traceback  # noqa: E402

REAL = r"""tests\test_contact_page.py:14: in test_tc_1_empty_form
    p.click_submit_btn()
pages\contact_page.py:39: in click_submit_btn
    self.submit_btn.click()
..\venv\Lib\site-packages\playwright\sync_api\_generated.py:11045: in click
    self._sync(
..\venv\Lib\site-packages\playwright\_impl\_locator.py:222: in click
    return await self._frame.click(
           ^^^^^^^^^^^^
E   playwright._impl._errors.TimeoutError: Locator.click: Timeout 10000ms exceeded.
E   Call log:
E     - waiting for locator("[id=\"submit-btn\"]")"""


def test_library_frames_are_hidden_and_our_frames_and_the_error_are_kept():
    out = readable_traceback(REAL)
    assert "site-packages" not in out and "self._sync(" not in out and "^^^" not in out
    assert "p.click_submit_btn()" in out and "self.submit_btn.click()" in out
    assert 'waiting for locator("[id=\\"submit-btn\\"]")' in out


def test_each_test_gets_exactly_its_own_artifact_folder(tmp_path):
    from test_runner import artifact_folder_name, attach_artifacts
    ids = ["tests/test_contact_page.py::test_tc_1[chromium]",
           "tests/test_contact_page.py::test_tc_12_email_check[chromium]"]
    for nodeid in reversed(ids):                     # folder order must not matter
        d = tmp_path / "artifacts" / artifact_folder_name(nodeid)
        d.mkdir(parents=True)
        (d / "video.webm").write_bytes(b"x")
    tests = [{"nodeid": i} for i in ids] + [{"nodeid": "tests/test_contact_page.py::test_tc_2[chromium]"}]
    attach_artifacts(tmp_path, tests)
    assert tests[0]["video"] == "artifacts/tests-test-contact-page-py-test-tc-1-chromium/video.webm"
    assert tests[1]["video"] == "artifacts/tests-test-contact-page-py-test-tc-12-email-check-chromium/video.webm"
    assert "video" not in tests[2]                   # no folder of its own: no video, never someone else's


def test_folder_names_are_exactly_what_pytest_playwright_writes():
    from slugify import slugify
    from pytest_playwright.pytest_playwright import _truncate_file_name   # its own naming, to compare against
    from test_runner import artifact_folder_name
    for nodeid in ("tests/test_home_page.py::test_tc_3_login[chromium]",
                   "tests/test_x.py::test_tc_1_" + "a" * 300 + "[chromium]"):     # short, and long enough to be cut
        assert artifact_folder_name(nodeid) == _truncate_file_name(slugify(nodeid))
