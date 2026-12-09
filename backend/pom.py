"""Page Object generation: plain Python, no model, zero tokens.

A page object is the "dictionary" of one page: where each element is and how to use it. Every
locator here is copied from the inspection, where it matched exactly one element on the live page,
so generated tests can never use an invented locator. The model later writes the tests (and may
suggest helper methods) on top of this class.
"""
import ast
import keyword
import re
from urllib.parse import urlparse

TEXT_INPUT_TYPES = {"", "text", "email", "password", "search", "tel", "url", "number", "date", "time",
                    "datetime-local", "month", "week", "color", "range"}
RESERVED = {"page", "URL", "open"}


# ------------------------------------------------------------------ naming
def _snake(text):
    s = re.sub(r"[^0-9a-zA-Z]+", "_", str(text or "")).strip("_").lower()[:40].strip("_")
    if not s:
        return ""
    if s[0].isdigit():
        s = "n_" + s
    return s + "_" if keyword.iskeyword(s) else s


def _camel(text):
    return "".join(w.capitalize() for w in re.split(r"[^0-9a-zA-Z]+", text) if w)


def page_names(inspection):
    """ContactPage / pages/contact_page.py from the URL path (index pages are called Home)."""
    path = urlparse(inspection["page"]["url"]).path
    stem = re.sub(r"\.[a-z0-9]+$", "", path.rstrip("/").rsplit("/", 1)[-1], flags=re.I)
    if stem.lower() in ("", "index", "default", "home"):
        stem = "home"
    base = _camel(stem) or "Home"
    if base[0].isdigit():
        base = "P" + base
    return f"{base}Page", f"pages/{_snake(base)}_page.py"


def _safe_comment(text, limit=60):
    """Page text inside a code comment: one line, printable, short. A newline could otherwise inject code."""
    return re.sub(r"[^\x20-\x7e]+", " ", str(text or ""))[:limit].strip()


def _unique_name(base, used):
    name, n = base, 2
    while name in used:
        name, n = f"{base}_{n}", n + 1
    used.add(name)
    return name


# ------------------------------------------------------------------ locators
def best_locator(item):
    """The first unique candidate, in the inspector's priority order (test id, id, name, ...)."""
    return next((c for c in item.get("candidate_locators", []) if c.get("unique")), None)


def is_safe_locator_code(code):
    """Exactly one call like page.locator('...') or page.get_by_role(...) with literal arguments only."""
    try:
        tree = ast.parse(code, mode="eval").body
    except SyntaxError:
        return False
    if not (isinstance(tree, ast.Call) and isinstance(tree.func, ast.Attribute)
            and isinstance(tree.func.value, ast.Name) and tree.func.value.id == "page"
            and (tree.func.attr == "locator" or tree.func.attr.startswith("get_by_"))):
        return False
    args = list(tree.args) + [k.value for k in tree.keywords]
    return all(isinstance(a, ast.Constant) for a in args)


def action_kind(el):
    tag, typ = el["tag"], (el.get("type") or "").lower()
    if tag == "select":
        return "select"
    if tag == "textarea":
        return "fill"
    if tag == "input":
        if typ == "checkbox":
            return "checkbox"
        if typ == "radio":
            return "radio"
        if typ in ("submit", "reset", "button", "image"):
            return "click"
        if typ == "file":
            return "upload"
        if typ in TEXT_INPUT_TYPES:
            return "fill"
    return "click"


METHODS = {   # kind -> list of (method name pattern, signature, body, description for the model)
    "fill": [("fill_{n}", "(self, value: str)", "self.{n}.fill(value)", "type a text")],
    "click": [("click_{n}", "(self)", "self.{n}.click()", "click it")],
    "checkbox": [("check_{n}", "(self)", "self.{n}.check()", "tick it"),
                 ("uncheck_{n}", "(self)", "self.{n}.uncheck()", "untick it")],
    "radio": [("choose_{n}", "(self)", "self.{n}.check()", "choose it")],
    "select": [("select_{n}", "(self, option: str)", "self.{n}.select_option(option)", "choose an option")],
    "upload": [("upload_{n}", "(self, path: str)", "self.{n}.set_input_files(path)", "upload a file")],
}


# ------------------------------------------------------------------ generation
def build_page_object(inspection, helpers=()):
    """Return the page object source code plus a machine-readable list of its members.

    members feeds the model prompt (which methods exist) and the code validator (which calls are allowed).
    helpers: methods suggested by the model that already passed codegen.check_helpers; they are added
    in their own clearly labeled section.
    """
    class_name, module = page_names(inspection)
    used = set(RESERVED)
    members, skipped, init_lines, method_lines = [], [], [], []

    def describe(item, kind_text):
        return f'{item.get("element_id") or item.get("output_id")} "{_safe_comment(item.get("display_name") or item.get("text") or "")}" {kind_text}'

    for el in inspection["elements"]:
        loc = best_locator(el)
        if not loc or not is_safe_locator_code(loc["playwright"]):
            skipped.append({"id": el["element_id"], "name": el.get("display_name", ""),
                            "reason": "no unique locator" if not loc else "unsafe locator code"})
            continue
        a = el["attributes"]
        base = _snake(a.get("id") or a.get("name") or a.get("data-test") or a.get("data-testid")
                      or el.get("display_name")) or _snake(el["element_id"])
        attr = _unique_name(base, used)
        kind = action_kind(el)
        hidden = "" if el.get("visible", True) else ", hidden when scanned"
        init_lines.append(f"        self.{attr} = {loc['playwright']}  # "
                          f"{describe(el, _safe_comment(el['tag'] + (('[' + el['type'] + ']') if el.get('type') else '')))}{hidden}")
        methods = []
        for pattern, sig, body, what in METHODS[kind]:
            name = _unique_name(pattern.format(n=attr), used)
            method_lines += [f"    def {name}{sig}:", f"        {body.format(n=attr)}", ""]
            methods.append({"name": name, "signature": sig.replace("self, ", "").replace("self", ""), "does": what})
        members.append({"kind": "element", "id": el["element_id"], "attr": attr,
                        "name": _safe_comment(el.get("display_name")), "locator": loc["playwright"],
                        "methods": methods})

    out_lines = []
    for out in inspection.get("outputs", []):
        loc = best_locator(out)
        if not loc or not is_safe_locator_code(loc["playwright"]):
            skipped.append({"id": out["output_id"], "name": out.get("text", "")[:40],
                            "reason": "no unique locator" if not loc else "unsafe locator code"})
            continue
        base = _snake(out["attributes"].get("id") or out["attributes"].get("data-test")
                      or out["attributes"].get("data-testid") or (out["role"] + "_" + out["text"][:20]))
        attr = _unique_name(base or _snake(out["output_id"]), used)
        when = f'text when scanned: "{_safe_comment(out["text"], 40)}"' if out["text"] else "empty when scanned"
        out_lines.append(f"        self.{attr} = {loc['playwright']}  # {out['output_id']} {out['role'] or out['tag']}, {when}")
        members.append({"kind": "output", "id": out["output_id"], "attr": attr, "role": out["role"],
                        "text_when_scanned": out["text"], "locator": loc["playwright"], "methods": []})

    url = inspection["page"]["url"]
    lines = [
        f"# Page object for {_safe_comment(inspection['page'].get('title'), 80)}",
        f"# Generated by Python (not by the model) from inspection {_safe_comment(inspection['inspection_id'], 80)}.",
        "# Every locator below matched exactly one element when the page was scanned.",
        "from playwright.sync_api import Page",
        "",
        "",
        f"class {class_name}:",
        f"    URL = {url!r}",
        "",
        "    def __init__(self, page: Page):",
        "        self.page = page",
        "        # Interactive elements",
        *(init_lines or ["        pass"]),
    ]
    if out_lines:
        lines += ["        # Output elements: where the page shows results (use them in assertions)", *out_lines]
    lines += ["", "    def open(self):", "        self.page.goto(self.URL)", "", *method_lines]
    if helpers:
        lines.append("    # --- Helpers suggested by the model (checked: they only call the methods above) ---")
        for h in helpers:
            lines += ["    " + line if line.strip() else "" for line in h["code"].splitlines()] + [""]
            members.append({"kind": "helper", "id": None, "attr": None, "name": h["name"],
                            "methods": [{"name": h["name"], "signature": h["signature"], "does": "helper"}]})
    if skipped:
        lines.append("    # Not available (no unique locator when scanned):")
        lines += [f"    #   {s['id']} \"{_safe_comment(s['name'], 40)}\": {s['reason']}" for s in skipped]
    code = "\n".join(lines).rstrip() + "\n"
    ast.parse(code)   # the generator must always produce valid Python; fail loudly if it ever does not
    return {"class_name": class_name, "module": module, "code": code, "members": members, "skipped": skipped,
            "inspection_id": inspection["inspection_id"]}
