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


# ------------------------------------------------------------------ checking a (possibly edited) page object
PLAYWRIGHT_ACTIONS = {"fill", "click", "check", "uncheck", "select_option", "set_input_files", "press",
                      "press_sequentially", "hover", "clear", "dblclick", "focus", "blur"}
METHOD_NODES = (ast.FunctionDef, ast.arguments, ast.arg, ast.Expr, ast.Call, ast.Attribute, ast.Name,
                ast.Constant, ast.keyword, ast.Load, ast.Pass)


def _err(msg):
    return {"severity": "error", "message": msg}


def check_method(node, callable_, attrs, where):
    """A page-object method may only call other methods (self.m(...)) or perform a Playwright
    action on a verified member (self.email.fill(value)). No locators, no logic, no other names."""
    issues, args = [], node.args
    if not args.args or args.args[0].arg != "self":
        issues.append(_err(f"{where} {node.name} must take self as its first parameter."))
    if node.decorator_list or args.vararg or args.kwarg or args.kwonlyargs or args.defaults:
        issues.append(_err(f"{where} {node.name} must be a plain method (no decorators, *args, **kwargs or defaults)."))
    params = {a.arg for a in args.args}
    for sub in ast.walk(node):
        if isinstance(sub, ast.arg) and sub.annotation is not None:
            continue
        if not isinstance(sub, METHOD_NODES):
            issues.append(_err(f"{where} {node.name} uses {type(sub).__name__}; it may only call page-object methods."))
            break
        if isinstance(sub, ast.Name) and sub.id not in params and sub.id != "str":
            issues.append(_err(f"{where} {node.name} uses {sub.id!r}; it may only use self and its own parameters."))
            break
        if isinstance(sub, ast.Attribute):
            on_self = isinstance(sub.value, ast.Name) and sub.value.id == "self"
            action = (isinstance(sub.value, ast.Attribute) and isinstance(sub.value.value, ast.Name)
                      and sub.value.value.id == "self" and sub.value.attr in attrs and sub.attr in PLAYWRIGHT_ACTIONS)
            if not ((on_self and (sub.attr in callable_ or sub.attr in attrs)) or action):
                issues.append(_err(f"{where} {node.name} uses {ast.unparse(sub)[:40]}; it may only call existing "
                                   "methods or act on verified members (no new locators)."))
                break
    return issues


def verified_locators(inspection):
    """Every locator that matched exactly one element in this scan, in a quote-independent form."""
    out = set()
    for item in list(inspection["elements"]) + list(inspection.get("outputs", [])):
        for c in item.get("candidate_locators", []):
            if c.get("unique") and is_safe_locator_code(c["playwright"]):
                out.add(ast.dump(ast.parse(c["playwright"], mode="eval").body))
    return out


def _warn(msg):
    return {"severity": "warning", "message": msg}


def _who(item):
    return f'{item.get("element_id") or item.get("output_id")} "{_safe_comment(item.get("display_name") or item.get("text") or "", 30)}"'


def moved_members(inspection, assigned):
    """assigned: {attr: locator AST dump} from an edited page object. A member Python generated for one element
    that now finds ANOTHER element of the scan is legal (the locator is verified) but probably a mistake: e.g.
    submit_btn with the Reset button's locator. Returns warnings that name both elements."""
    owner = {}
    for item in list(inspection["elements"]) + list(inspection.get("outputs", [])):
        for c in item.get("candidate_locators", []):
            if c.get("unique") and is_safe_locator_code(c["playwright"]):
                owner.setdefault(ast.dump(ast.parse(c["playwright"], mode="eval").body), item)
    generated = {m["attr"]: m for m in build_page_object(inspection)["members"] if m.get("locator")}
    issues = []
    for attr, dump in assigned.items():
        m = generated.get(attr)
        now = owner.get(dump)
        if not m or not now:
            continue
        was = next((i for i in list(inspection["elements"]) + list(inspection.get("outputs", []))
                    if (i.get("element_id") or i.get("output_id")) == m["id"]), None)
        if was is not None and now is not was:
            issues.append(_warn(f"self.{attr} now finds {_who(now)}, but Python generated it for {_who(was)}. "
                                "Every test that uses it now acts on the other element. Check that this is intended."))
    return issues


def check_page_object(code, inspection):
    """Check page-object code (generated or edited by the tester) against a scan.

    Returns (class_name, members, issues). members has the same shape build_page_object returns,
    so the test checker can use it.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return None, [], [_err(f"The page object is not valid Python (line {e.lineno}: {e.msg}).")]
    issues, classes = [], []
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module == "playwright.sync_api" \
                and [a.name for a in node.names] == ["Page"]:
            continue
        if isinstance(node, ast.ClassDef):
            classes.append(node)
            continue
        issues.append(_err(f"The page object file may only contain the class and "
                           f"'from playwright.sync_api import Page' (found: {ast.unparse(node)[:40]})."))
    if len(classes) != 1:
        return None, [], issues + [_err("The page object file must contain exactly one class.")]
    cls = classes[0]
    if cls.bases or cls.decorator_list or cls.keywords:
        issues.append(_err(f"Class {cls.name} must be a plain class."))

    verified = verified_locators(inspection)
    attrs, methods, url_ok, assigned = [], [], False, {}
    funcs = [n for n in cls.body if isinstance(n, ast.FunctionDef)]
    for node in cls.body:
        if isinstance(node, ast.Assign) and [ast.unparse(t) for t in node.targets] == ["URL"]:
            url_ok = isinstance(node.value, ast.Constant) and node.value.value == inspection["page"]["url"]
            if not url_ok:
                issues.append(_err(f"URL must be the inspected page {inspection['page']['url']} "
                                   "(tests may only run against the approved target)."))
        elif isinstance(node, ast.FunctionDef):
            continue
        elif not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)):
            issues.append(_err(f"Class {cls.name} may only contain URL and methods (found: {ast.unparse(node)[:40]})."))
    if not any(isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == ["URL"] for n in cls.body):
        issues.append(_err(f"Class {cls.name} has no URL."))

    init = next((f for f in funcs if f.name == "__init__"), None)
    if init is None:
        issues.append(_err(f"Class {cls.name} has no __init__."))
    else:
        for st in init.body:
            if isinstance(st, ast.Pass) or ast.unparse(st) == "self.page = page":
                continue
            ok = (isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Attribute)
                  and isinstance(st.targets[0].value, ast.Name) and st.targets[0].value.id == "self")
            if not ok:
                issues.append(_err(f"__init__ may only define locators (found: {ast.unparse(st)[:50]})."))
                continue
            attr, expr = st.targets[0].attr, ast.unparse(st.value)
            if not is_safe_locator_code(expr) or ast.dump(st.value) not in verified:
                issues.append(_err(f"Locator self.{attr} = {expr[:70]} did not match exactly one element in scan "
                                   f"{inspection['inspection_id']}. Use a locator from the scan."))
            attrs.append(attr)
            assigned[attr] = ast.dump(st.value)
    issues += moved_members(inspection, assigned)
    opener = next((f for f in funcs if f.name == "open"), None)
    if opener is None or [ast.unparse(s) for s in opener.body] != ["self.page.goto(self.URL)"]:
        issues.append(_err("open() must be exactly: self.page.goto(self.URL)."))

    names = [f.name for f in funcs if f.name not in ("__init__", "open")]
    for f in funcs:
        if f.name in ("__init__", "open"):
            continue
        issues += check_method(f, set(names), set(attrs), "Method")
        methods.append({"name": f.name, "signature": "(" + ", ".join(ast.unparse(a) for a in f.args.args[1:]) + ")",
                        "does": "method"})
    members = [{"kind": "element", "id": None, "attr": a, "methods": []} for a in attrs]
    members.append({"kind": "methods", "id": None, "attr": None, "methods": methods})
    return cls.name, members, issues


# ------------------------------------------------------------------ one member (also used by maintenance)
def _describe(item, kind_text):
    return f'{item.get("element_id") or item.get("output_id")} "{_safe_comment(item.get("display_name") or item.get("text") or "")}" {kind_text}'


def element_member(el, used):
    """The page-object lines for one interactive element: its locator line and its action methods.
    used: names already taken in the class (updated). Returns {"skipped": ...} if it has no safe unique locator."""
    loc = best_locator(el)
    if not loc or not is_safe_locator_code(loc["playwright"]):
        return {"skipped": {"id": el["element_id"], "name": el.get("display_name", ""),
                            "reason": "no unique locator" if not loc else "unsafe locator code"}}
    a = el["attributes"]
    base = _snake(a.get("id") or a.get("name") or a.get("data-test") or a.get("data-testid")
                  or el.get("display_name")) or _snake(el["element_id"])
    attr = _unique_name(base, used)
    kind = action_kind(el)
    hidden = "" if el.get("visible", True) else ", hidden when scanned"
    init_line = (f"        self.{attr} = {loc['playwright']}  # "
                 f"{_describe(el, _safe_comment(el['tag'] + (('[' + el['type'] + ']') if el.get('type') else '')))}{hidden}")
    methods, method_lines = [], []
    for pattern, sig, body, what in METHODS[kind]:
        name = _unique_name(pattern.format(n=attr), used)
        method_lines += [f"    def {name}{sig}:", f"        {body.format(n=attr)}", ""]
        methods.append({"name": name, "signature": sig.replace("self, ", "").replace("self", ""), "does": what})
    return {"init_line": init_line, "method_lines": method_lines,
            "member": {"kind": "element", "id": el["element_id"], "attr": attr,
                       "name": _safe_comment(el.get("display_name")), "locator": loc["playwright"], "methods": methods}}


def output_member(out, used):
    """The page-object line for one output element (status line, alert, heading): used in assertions."""
    loc = best_locator(out)
    if not loc or not is_safe_locator_code(loc["playwright"]):
        return {"skipped": {"id": out["output_id"], "name": out.get("text", "")[:40],
                            "reason": "no unique locator" if not loc else "unsafe locator code"}}
    base = _snake(out["attributes"].get("id") or out["attributes"].get("data-test")
                  or out["attributes"].get("data-testid") or (out.get("class_names") or [""])[0]
                  or (out["role"] + "_" + out["text"][:20]))
    attr = _unique_name(base or _snake(out["output_id"]), used)
    when = f'text when scanned: "{_safe_comment(out["text"], 40)}"' if out["text"] else "empty when scanned"
    kind = out["role"] or ("message box" if out.get("found_by") == "name" else out["tag"])
    return {"init_line": f"        self.{attr} = {loc['playwright']}  # {out['output_id']} {kind}, {when}",
            "member": {"kind": "output", "id": out["output_id"], "attr": attr, "role": kind,
                       "text_when_scanned": out["text"], "locator": loc["playwright"], "methods": []}}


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

    for el in inspection["elements"]:
        m = element_member(el, used)
        if "skipped" in m:
            skipped.append(m["skipped"])
            continue
        init_lines.append(m["init_line"])
        method_lines += m["method_lines"]
        members.append(m["member"])

    out_lines = []
    for out in inspection.get("outputs", []):
        m = output_member(out, used)
        if "skipped" in m:
            skipped.append(m["skipped"])
            continue
        out_lines.append(m["init_line"])
        members.append(m["member"])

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
