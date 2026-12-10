"""Maintenance (step 5): comparing scans, the corner cases, and applying decisions.

The v1/v2 scans in tests/fixtures/ were made by the real inspector on practice_site/v1 and v2."""
import ast
import copy
import json
from pathlib import Path

import pytest

from backend import codegen, maintenance, pom

FIX = Path(__file__).resolve().parent / "fixtures"


def real(name):
    return json.loads((FIX / f"scan_{name}.json").read_text(encoding="utf-8"))


def statuses(report):
    return {i["old_id"]: i["status"] for i in report["items"]}


# ---------------------------------------------------------------- the real practice site, v1 -> v2
def test_login_page_password_and_login_button_are_clean_repairs_with_evidence():
    r = maintenance.compare(real("v1_index"), real("v2_index"))
    assert r["summary"] == {"unchanged": 4, "repair": 2, "ambiguous": 0, "removed": 0, "new": 0}
    by = {i["old_id"]: i for i in r["items"]}
    pw = by["el_2"]["candidates"][0]["evidence"]["rows"]
    assert {x["field"]: x["result"] for x in pw}["name"] == "same"
    assert {x["field"]: x["result"] for x in pw}["id"] == "different"
    assert by["el_2"]["candidates"][0]["new"]["locator"] == "page.locator('[id=\"pwd\"]')"
    assert by["el_3"]["candidates"][0]["new"]["locator"] == "page.locator('[id=\"signin-btn\"]')"


def test_contact_page_submit_is_ambiguous_reset_is_removed_and_new_elements_are_listed():
    r = maintenance.compare(real("v1_contact"), real("v2_contact"))
    st = statuses(r)
    assert st["el_4"] == "ambiguous" and st["el_5"] == "removed"
    submit = next(i for i in r["items"] if i["old_id"] == "el_4")
    assert [c["new"]["name"] for c in submit["candidates"]] == ["Send message", "Send copy to me"]
    assert {n["name"] for n in r["new_elements"]} == {"Subscribe to the newsletter", "Send message", "Send copy to me"}


# ---------------------------------------------------------------- nothing is ignored, nothing is guessed
def every_element_accounted_for(old, new, report):
    old_ids = [maintenance._id(i) for i in maintenance._items(old)]
    assert [i["old_id"] for i in report["items"]] == old_ids                  # every old element, once
    assert all(i["status"] in ("unchanged", "repair", "ambiguous", "removed") for i in report["items"])
    matched = [i["new_id"] for i in report["items"] if i["status"] in ("unchanged", "repair")]
    assert len(matched) == len(set(matched))                                  # one new element per old one
    listed = set(matched) | {n["id"] for n in report["new_elements"]}
    assert listed == {maintenance._id(i) for i in maintenance._items(new)}    # every new element: matched or new


@pytest.mark.parametrize("old, new", [("v1_index", "v2_index"), ("v1_contact", "v2_contact"),
                                      ("v1_index", "v1_index"), ("v2_contact", "v1_contact"),
                                      ("v1_index", "v2_contact"), ("v1_contact", "v2_index")])
def test_every_element_gets_exactly_one_status_in_every_direction(old, new):
    o, n = real(old), real(new)
    every_element_accounted_for(o, n, maintenance.compare(o, n))


def test_an_unchanged_page_has_only_unchanged_elements():
    r = maintenance.compare(real("v1_contact"), real("v1_contact"))
    assert r["summary"] == {"unchanged": 8, "repair": 0, "ambiguous": 0, "removed": 0, "new": 0}


def test_a_completely_different_page_never_gets_an_automatic_repair():
    r = maintenance.compare(real("v1_index"), real("v2_contact"))
    assert r["summary"]["repair"] == 0 and r["summary"]["unchanged"] == 0


# ---------------------------------------------------------------- made-up pages for the other corner cases
def el(i, tag="input", type_="text", text="", label="", **attrs):
    a = {k: "" for k in ("id", "name", "placeholder", "href", "value", "role", "aria-label", "data-test", "data-testid")}
    a.update({k.replace("_", "-"): v for k, v in attrs.items()})
    return {"element_id": f"el_{i}", "tag": tag, "type": type_, "visible_text": text, "label": label,
            "attributes": a, "display_name": label or text or a["placeholder"] or a["id"] or tag, "visible": True}


def scan(sid, *els):
    """Like the inspector: candidate locators, and whether each one matches exactly one element."""
    def cands(e):
        out, a = [], e["attributes"]
        if a["id"]:
            out.append((f'id={a["id"]}', f"page.locator('[id=\"{a['id']}\"]')"))
        if a["name"]:
            out.append((f'name={a["name"]}', f"page.locator('[name=\"{a['name']}\"]')"))
        if e["visible_text"] and e["tag"] in ("button", "a"):
            role = "button" if e["tag"] == "button" else "link"
            out.append((f'{role}={e["visible_text"]}', f"page.get_by_role('{role}', name={e['visible_text']!r}, exact=True)"))
        return out
    every = [k for e in els for k, _ in cands(e)]
    for e in els:
        e["candidate_locators"] = [{"strategy": k, "value": k, "playwright": code, "match_count": every.count(k),
                                    "unique": every.count(k) == 1} for k, code in cands(e)]
    return {"inspection_id": sid, "page": {"url": "http://t/p.html", "title": "P"}, "elements": list(els), "outputs": []}


def compare(old_els, new_els):
    old, new = scan("old", *old_els), scan("new", *new_els)
    r = maintenance.compare(old, new)
    every_element_accounted_for(old, new, r)
    return {i["old_id"]: i for i in r["items"]}, r


def test_an_id_now_used_by_a_different_kind_of_element_is_not_unchanged():
    items, _ = compare([el(0, "button", "submit", text="Login", id="go")],
                       [el(0, "input", "checkbox", label="Remember me", id="go"),
                        el(1, "button", "submit", text="Login", id="signin")])
    assert items["el_0"]["status"] == "repair" and items["el_0"]["new_id"] == "el_1"
    assert "different kind" in items["el_0"]["notes"][0]


def test_a_field_that_became_a_dropdown_is_removed_with_a_note_not_repaired():
    items, _ = compare([el(0, label="Country", id="country", name="country")],
                       [el(0, "select", "", label="Country", id="country", name="country")])
    assert items["el_0"]["status"] == "removed" and "different kind" in items["el_0"]["notes"][0]


def test_two_old_elements_claiming_the_same_new_one_are_both_ambiguous():
    items, _ = compare([el(0, "button", "submit", text="Save", id="save-top"),
                        el(1, "button", "submit", text="Save", id="save-bottom")],
                       [el(0, "button", "submit", text="Save", id="save")])
    assert items["el_0"]["status"] == items["el_1"]["status"] == "ambiguous"


def test_a_tie_between_two_strong_candidates_is_ambiguous():
    items, _ = compare([el(0, label="Email", id="email", name="email")],
                       [el(0, label="Email", id="email-1"), el(1, label="Email", id="email-2")])
    assert items["el_0"]["status"] == "ambiguous" and "equally well" in items["el_0"]["reason"]


def test_one_strong_signal_beats_a_similar_label():
    items, _ = compare([el(0, label="Email address", id="email", name="email")],
                       [el(0, label="Email", id="mail", name="email"), el(1, label="Email address book", id="book")])
    assert items["el_0"]["status"] == "repair" and items["el_0"]["new_id"] == "el_0"


def test_a_link_without_attributes_is_followed_by_its_target():
    items, _ = compare([el(0, "a", "", text="Help", href="/help")], [el(0, "a", "", text="Support", href="/help")])
    assert items["el_0"]["status"] == "repair"


def test_the_only_candidate_with_only_weak_evidence_still_asks():
    items, _ = compare([el(0, "button", "submit", text="Submit", id="submit-btn")],
                       [el(0, "button", "submit", text="Send", id="send")])
    assert items["el_0"]["status"] == "ambiguous" and len(items["el_0"]["candidates"]) == 1


def test_a_clear_best_match_without_a_unique_locator_is_not_repaired():
    # el_0 is clearly the best (same name AND text), but no locator of it is unique on the new page
    items, _ = compare([el(0, "button", "submit", text="Buy", id="buy", name="buy")],
                       [el(0, "button", "submit", text="Buy", name="buy"), el(1, "button", "submit", text="Buy"),
                        el(2, "input", "hidden", name="buy")])
    assert items["el_0"]["status"] == "ambiguous" and "no unique locator" in items["el_0"]["reason"]


def test_changed_attributes_of_an_unchanged_element_are_listed():
    # same id and the same name: unchanged, but the changed attribute is listed
    old = el(0, "input", "text", id="mail", label="Email")
    old["attributes"]["placeholder"] = "you@site"
    new = el(0, "input", "text", id="mail", label="Email")
    new["attributes"]["placeholder"] = "name@example.com"
    items, _ = compare([old], [new])
    assert items["el_0"]["status"] == "unchanged"
    assert 'placeholder changed: "you@site" -> "name@example.com"' in items["el_0"]["notes"]


def test_the_same_locator_on_an_element_with_another_name_needs_the_testers_choice():
    # the old id now sits on a button with a completely different name: maybe another element. Never assume.
    items, _ = compare([el(0, "button", "submit", text="Submit", id="go")],
                       [el(0, "button", "submit", text="Send copy to me", id="go"),
                        el(1, "button", "submit", text="Send message", id="send")])
    it = items["el_0"]
    assert it["status"] == "ambiguous"
    assert 'its text changed from "Submit" to "Send copy to me"' in it["reason"]
    assert [c["new"]["id"] for c in it["candidates"]][0] == "el_0"      # the element the old locator finds, first


# ---------------------------------------------------------------- deciding and applying
def test_every_change_needs_a_decision_and_choices_must_be_candidates():
    r = maintenance.compare(real("v1_contact"), real("v2_contact"))
    with pytest.raises(ValueError, match="Decide every change"):
        maintenance.resolve(r, {"el_4": "el_5"})
    with pytest.raises(ValueError, match="not one of the proposed"):
        maintenance.resolve(r, {"el_4": "el_4", "el_5": None})
    m = maintenance.resolve(r, {"el_4": "el_5", "el_5": None})
    assert m["el_4"] == "el_5" and m["el_5"] is None and m["el_1"] == "el_1"


LOGIN_TESTS = '''def test_tc_1_wrong_password(page: Page):
    p = HomePage(page)
    p.open()
    p.login("demo", "wrong")
    expect(p.login_error).to_have_text("Invalid username or password.")


def test_tc_2_go_to_contact(page: Page):
    p = HomePage(page)
    p.open()
    p.click_nav_contact()
    expect(page).to_have_url(re.compile(r".*contact\\.html"))'''
HELPER = [{"name": "login", "signature": "(username, password)",
           "code": "def login(self, username, password):\n    self.fill_username(username)\n"
                   "    self.fill_password(password)\n    self.click_login_btn()"}]


def test_repairing_the_login_page_changes_only_two_locator_lines_and_keeps_the_helper():
    old, new = real("v1_index"), real("v2_index")
    po = pom.build_page_object(old, HELPER)["code"]
    mapping = maintenance.resolve(maintenance.compare(old, new), {"el_2": "el_2", "el_3": "el_3"})
    fixed, changes = maintenance.repair_page_object(po, old, new, mapping)
    assert changes["repaired"] == ["login_btn", "password"] and not changes["removed"] and not changes["added"]
    _, _, issues = pom.check_page_object(fixed, new)
    assert issues == []
    changed = [(a, b) for a, b in zip(po.splitlines(), fixed.splitlines()) if a != b]
    assert len(changed) == 3                                       # header comment + 2 locator lines
    assert "self.password = page.locator('[id=\"pwd\"]')" in fixed and "def login(self, username, password):" in fixed
    tests = codegen.tests_header(new, 2) + "\n\n" + LOGIN_TESTS + "\n"
    assert maintenance.affected_by_change(po, fixed, tests) == ["TC-1"]        # uses them through the helper


def test_contact_page_repair_with_a_removed_button_and_new_elements():
    old, new = real("v1_contact"), real("v2_contact")
    po = pom.build_page_object(old)["code"]
    mapping = maintenance.resolve(maintenance.compare(old, new), {"el_4": "el_5", "el_5": None})
    fixed, changes = maintenance.repair_page_object(po, old, new, mapping)
    assert changes["repaired"] == ["submit_btn"] and changes["removed"] == ["reset_btn"]
    assert changes["removed_methods"] == ["click_reset_btn"] and changes["added"] == ["el_4", "el_6"]
    _, members, issues = pom.check_page_object(fixed, new)
    assert issues == []
    assert "self.submit_btn = page.locator('[id=\"send-msg\"]')" in fixed and "def check_subscribe(self):" in fixed


def test_tests_reached_only_through_a_helper_are_found():
    po = pom.build_page_object(real("v1_index"), HELPER)["code"]
    uses = maintenance.usage(po, codegen.tests_header(real("v1_index"), 1) + "\n\n" + LOGIN_TESTS + "\n")
    assert uses["TC-1"] == {"username", "password", "login_btn", "login_error"} and uses["TC-2"] == {"nav_contact"}


def test_moving_the_plan_maps_ids_deletes_cases_and_renumbers_tests_without_touching_bodies():
    cases = [{"id": "TC-1", "title": "a", "element_ids": ["el_5"], "steps": ["x"], "expected": ["y"]},
             {"id": "TC-2", "title": "b", "element_ids": ["el_4", "el_1"], "steps": ["x"], "expected": ["y"]}]
    new, numbers = maintenance.move_plan(cases, {"el_1": "el_1", "el_4": "el_5", "el_5": None}, {"TC-1"})
    assert new == [{**cases[1], "id": "TC-1", "element_ids": ["el_5", "el_1"]}] and numbers == {"TC-2": "TC-1"}
    tests = "# h\n\n\ndef test_tc_1_a(page: Page):\n    pass\n\n\ndef test_tc_2_b(page: Page):\n    p = 1\n"
    out = maintenance.move_tests(tests, "# new header\n", numbers)
    assert out == "# new header\n\n\ndef test_tc_1_b(page: Page):\n    p = 1\n"


def test_element_ids_inside_the_case_texts_move_with_the_plan():
    cases = [{"id": "TC-1", "title": "Submit el_4", "element_ids": ["el_1", "el_4"],
              "steps": ['Type "a" into el_1', "Click el_4"], "expected": ['The status line (out_1) shows "Sent"']},
             {"id": "TC-2", "title": "Reset", "element_ids": ["el_5"], "steps": ["Click el_5"], "expected": ["el_1 is empty"]}]
    mapping = {"el_1": "el_1", "el_4": "el_5", "el_5": None, "out_1": "out_2"}
    out, numbers = maintenance.move_plan(cases, mapping, set(), {"el_5": "Reset"})
    assert out[0]["element_ids"] == ["el_1", "el_5"] and out[0]["title"] == "Submit el_5"
    assert out[0]["steps"] == ['Type "a" into el_1', "Click el_5"]      # el_4 is the Subscribe box on the new page
    assert out[0]["expected"] == ['The status line (out_2) shows "Sent"']
    assert out[1]["steps"] == ["Click [removed: Reset]"] and out[1]["element_ids"] == []
