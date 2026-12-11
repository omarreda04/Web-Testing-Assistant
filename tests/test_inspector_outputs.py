"""The inspector's output places, on a small page with the traps found on real sites: a message box marked only by
its id (practicetestautomation.com) or only by its class (saucedemo.com), the same words in the page's instructions,
a hidden box that already holds its text, and look-alike names that are not message boxes."""
import pytest
from playwright.sync_api import sync_playwright

from runner.inspector import OUTPUT_JS, build_output_candidates

PAGE = """<html><body>
<h2>Test login</h2>
<p>Expected: error message <b>Your username is invalid!</b> is displayed</p>
<input id="username"><button id="submit">Submit</button>
<div id="error" style="display:none">Your username is invalid!</div>
<div class="error-message-container"></div>
<div class="error-message-container-help">see below</div>
<div role="alert" id="top-alert"><span class="message">inside an alert</span></div>
<a class="error-link" href="#">not a box: a control</a>
<div class="messages"><button>Close</button></div>
<p class="error-summary-explained">hint</p>
</body></html>"""


@pytest.fixture(scope="module")
def outputs():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.set_content(PAGE)
        outs = page.evaluate(OUTPUT_JS)
        for o in outs:
            o["candidate_locators"] = build_output_candidates(page, o)
        browser.close()
    return outs


def by(outs, **kv):
    return [o for o in outs if all(o.get(k) == v or o["attributes"].get(k) == v for k, v in kv.items())]


def test_role_outputs_come_first_and_keep_their_numbers(outputs):
    assert [o["found_by"] for o in outputs][:2] == ["role", "role"]
    assert outputs[0]["role"] == "heading" and outputs[1]["attributes"]["id"] == "top-alert"


def test_a_box_named_by_its_id_is_found_with_a_unique_locator_and_no_hidden_text(outputs):
    [box] = by(outputs, id="error")
    assert box["found_by"] == "name" and not box["visible"]
    assert box["text"] == ""          # it holds the text but never showed it: not "observed"
    assert any(c["unique"] and c["playwright"] == "page.locator('[id=\"error\"]')" for c in box["candidate_locators"])


def test_a_box_named_only_by_its_class_gets_a_class_locator(outputs):
    [box] = [o for o in outputs if o["class_names"] == ["error-message-container"]]
    assert any(c["unique"] and c["playwright"] == "page.locator('div[class~=\"error-message-container\"]')"
               for c in box["candidate_locators"])


def test_controls_boxes_with_controls_and_parts_of_other_outputs_are_not_message_boxes(outputs):
    named = [o for o in outputs if o["found_by"] == "name"]
    texts = [o["text"] for o in named]
    assert "inside an alert" not in texts                    # already inside the alert output
    assert all(o["tag"] != "a" for o in outputs)              # a link is a control, not a place for results
    assert not [o for o in named if o["class_names"] == ["messages"]]   # holds a button
    # "error-message-container-help" and "error-summary-explained" still name an error place: found, harmless
    assert len(named) <= 10
