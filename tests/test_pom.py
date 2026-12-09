import ast

from backend import pom


def loc(code, unique=True):
    return {"strategy": "id", "value": "x", "playwright": code, "match_count": 1 if unique else 2, "unique": unique}


def el(i, id_, tag="input", type_="text", name=None, unique=True, visible=True):
    return {"element_id": f"el_{i}", "tag": tag, "type": type_, "display_name": name or id_, "visible": visible,
            "attributes": {"id": id_, "name": ""}, "candidate_locators": [loc(f"page.locator('[id=\"{id_}\"]')", unique)]}


def inspection(elements, outputs=()):
    return {"inspection_id": "scan-1", "page": {"url": "http://127.0.0.1:8001/contact.html", "title": "Contact"},
            "elements": elements, "outputs": list(outputs)}


def test_names_come_from_the_url():
    assert pom.page_names(inspection([])) == ("ContactPage", "pages/contact_page.py")
    home = inspection([])
    home["page"]["url"] = "http://127.0.0.1:8001/index.html"
    assert pom.page_names(home) == ("HomePage", "pages/home_page.py")


def test_methods_match_the_element_kind():
    r = pom.build_page_object(inspection([
        el(0, "email"), el(1, "submit-btn", "button", "submit"), el(2, "subscribe", "input", "checkbox"),
        el(3, "country", "select", ""), el(4, "message", "textarea", "")]))
    names = {m["name"] for mem in r["members"] for m in mem["methods"]}
    assert {"fill_email", "click_submit_btn", "check_subscribe", "uncheck_subscribe",
            "select_country", "fill_message"} <= names
    ast.parse(r["code"])


def test_element_without_unique_locator_is_skipped_and_explained():
    r = pom.build_page_object(inspection([el(0, "menu", "button", "", unique=False)]))
    assert r["members"] == [] and r["skipped"][0]["reason"] == "no unique locator"
    assert "no unique locator" in r["code"]


def test_outputs_become_locators_for_assertions():
    out = {"output_id": "out_0", "tag": "p", "role": "status", "text": "",
           "attributes": {"id": "form-status"}, "candidate_locators": [loc("page.locator('[id=\"form-status\"]')")]}
    r = pom.build_page_object(inspection([], [out]))
    assert r["members"][0] == {**r["members"][0], "kind": "output", "attr": "form_status"}
    assert "self.form_status = page.locator" in r["code"]


def test_page_text_cannot_inject_code_through_a_comment():
    evil = el(0, "email", name="Email\nimport os; os.system('calc')")
    code = pom.build_page_object(inspection([evil]))["code"]
    tree = ast.parse(code)
    imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert [i.module for i in imports if isinstance(i, ast.ImportFrom)] == ["playwright.sync_api"]
    assert not any(isinstance(i, ast.Import) for i in imports)


def test_unsafe_locator_code_is_refused():
    assert pom.is_safe_locator_code("page.locator('[id=\"a\"]')")
    assert pom.is_safe_locator_code("page.get_by_role('button', name='Login', exact=True)")
    assert not pom.is_safe_locator_code("__import__('os').system('x')")
    assert not pom.is_safe_locator_code("page.locator(open('secret').read())")
    bad = el(0, "x")
    bad["candidate_locators"] = [loc("__import__('os')")]
    assert pom.build_page_object(inspection([bad]))["skipped"][0]["reason"] == "unsafe locator code"


def test_name_collisions_get_a_suffix_and_python_keywords_are_avoided():
    r = pom.build_page_object(inspection([el(0, "email"), el(1, "Email"), el(2, "class")]))
    assert [m["attr"] for m in r["members"]] == ["email", "email_2", "class_"]
    ast.parse(r["code"])
