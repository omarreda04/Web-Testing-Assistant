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
