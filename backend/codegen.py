"""Test code generation (Phase 2, step 2c).

Who writes what:
  - Python writes the page object (backend/pom.py): every locator is a verified one from the scan.
  - The model writes ONLY the test functions (+ optional helper methods). Python adds the imports
    and the header, so the model spends no tokens on boilerplate and cannot add imports.
  - Python checks the answer (no tokens). Problems go back to the model in a short repair prompt,
    up to MAX_ATTEMPTS times, and the best attempt is kept (backend/self_correct.py).
"""
import ast
import json
import re
import textwrap

from backend import pom
from backend.self_correct import best_of, errors_of
from backend.storage import STORAGE_DIR

CACHE_DIR = STORAGE_DIR / "code_cache"
MAX_ATTEMPTS = 3
CODE_MAX_TOKENS = 3000

PAGE_ALLOWED = {"get_by_text", "wait_for_url", "go_back", "reload"}   # page.<x> calls a test may use
RE_ALLOWED = {"compile", "escape"}
SAFE_BUILTINS = {"str", "len", "range"}
FORBIDDEN_NAMES = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "getattr",
                   "setattr", "delattr", "input", "breakpoint", "os", "sys", "subprocess", "shutil", "pathlib",
                   "Path", "socket", "requests", "httpx", "urllib", "importlib", "builtins", "pytest"}
# Statements that could hide a real failure or skip a check: the brief forbids weakening tests.
FORBIDDEN_STATEMENTS = {ast.Try: "try/except could hide a real failure",
                        ast.If: "an if could skip an expected result; every expected result must always be checked",
                        ast.IfExp: "a conditional expression could skip a check",
                        ast.With: "with-blocks are not needed in a test",
                        ast.Global: "global is not allowed", ast.Nonlocal: "nonlocal is not allowed",
                        ast.Delete: "del is not allowed", ast.Raise: "raise is not allowed"}

SYSTEM_CODE = """You write Python pytest tests with Playwright's sync API, using a given page object.

Rules:
- Use ONLY the page object members listed. They hold locators verified on the real page.
  Never write page.locator(...) or page.get_by_role(...) yourself.
- Write exactly one test per test case: def test_tc_<case number>_<short_snake_name>(page: Page):
- In each test: create the page object from `page`, call .open(), then follow the case's steps in order.
- Check every expected result with expect(...): on output members (e.g. expect(p.status).to_have_text("...")),
  on element members (to_have_value, to_be_checked, to_be_visible, ...), or
  expect(page).to_have_url(re.compile(...)). Use page.get_by_text("exact text") only if no member fits.
- Copy exact texts from the case into assertions. Never weaken, skip or wrap an expected result in try/if.
- Do not write imports: re, Page, expect and the page object class are already imported.
- Optional: helper methods for the page object when the same steps repeat (e.g. login(self, username, password)).
  A helper may only call the listed methods through self. Only add helpers that the tests use.
- Reply with exactly two ```python code blocks and nothing else:
  first the helper methods (or the single line # none), then the test functions."""

TEST_HEADER = '''# Tests for {title}
# Written by the model from approved test plan v{plan_version} (inspection {inspection_id})
# and checked by Python before review.
import re

from playwright.sync_api import Page, expect

from {module} import {class_name}
'''

FENCE = re.compile(r"```[ \t]*(?:python|py)?[ \t]*\n(.*?)```", re.S | re.I)


def _err(msg):
    return {"severity": "error", "message": msg}


def _warn(msg):
    return {"severity": "warning", "message": msg}


def _norm(text):
    return re.sub(r"\s+", " ", str(text).replace("“", '"').replace("”", '"')).strip().lower()


# ------------------------------------------------------------------ prompt
def members_text(members):
    """One short line per page-object member: what the model may use. Small prompt = fewer tokens."""
    lines = []
    for m in members:
        if m["kind"] == "element":
            calls = ", ".join(f"{x['name']}{x['signature']}" for x in m["methods"])
            lines.append(f'{m["attr"]} ({m["id"]} "{m["name"]}"): {calls}')
        elif m["kind"] == "output":
            seen = f'text when scanned "{pom._safe_comment(m["text_when_scanned"], 40)}"' \
                if m["text_when_scanned"] else "empty when scanned"
            lines.append(f'{m["attr"]} ({m["id"]} {m["role"]}, {seen}): output, use it in expect()')
    return "\n".join(lines)


def compact_cases(cases):
    return [{k: c.get(k) for k in ("id", "title", "element_ids", "steps", "expected")} for c in cases]


def build_code_messages(class_name, members, cases):
    user = f"""PAGE OBJECT: class {class_name}
MEMBERS (attribute (scan id "name"): methods):
{members_text(members)}

APPROVED TEST CASES:
{json.dumps(compact_cases(cases), ensure_ascii=False, separators=(",", ":"))}"""
    return [{"role": "system", "content": SYSTEM_CODE}, {"role": "user", "content": user}]


def build_repair_messages(class_name, members, cases, previous_answer, errors):
    problems = "\n".join(f"- {e['message']}" for e in errors)
    user = f"""Your previous answer has problems. Fix them and keep everything that was already correct.

PROBLEMS:
{problems}

PAGE OBJECT: class {class_name}
MEMBERS:
{members_text(members)}

APPROVED TEST CASES:
{json.dumps(compact_cases(cases), ensure_ascii=False, separators=(",", ":"))}

PREVIOUS ANSWER:
{previous_answer[:6000]}

Reply again with exactly two ```python blocks: the helpers (or # none), then ALL test functions."""
    return [{"role": "system", "content": SYSTEM_CODE}, {"role": "user", "content": user}]


# ------------------------------------------------------------------ parsing
def split_reply(text):
    """(helpers source, tests source) from the model's reply."""
    blocks = FENCE.findall(text or "")
    if len(blocks) >= 2:
        return blocks[0], blocks[1]
    if len(blocks) == 1:
        return "", blocks[0]
    return "", text or ""


# ------------------------------------------------------------------ checks (plain Python, no tokens)
HELPER_NODES = (ast.FunctionDef, ast.arguments, ast.arg, ast.Expr, ast.Call, ast.Attribute, ast.Name,
                ast.Constant, ast.keyword, ast.Load, ast.Pass)


def check_helpers(src, members):
    """Helpers may only be sequences of calls to existing page-object methods: no locators, no logic."""
    src = textwrap.dedent(src or "").strip()
    if not src or "def " not in src:
        return [], []
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [], [_err(f"The helper block is not valid Python (line {e.lineno}: {e.msg}).")]
    base_methods = {x["name"] for m in members for x in m["methods"]}
    taken = base_methods | {m["attr"] for m in members if m["attr"]} | pom.RESERVED
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    callable_ = base_methods | names
    helpers, issues = [], []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            issues.append(_err("The helper block may only contain methods (def ...)."))
            continue
        h, before = node.name, len(issues)
        if h in taken:
            issues.append(_err(f"Helper {h} has the same name as an existing page-object member."))
        args = node.args
        if not args.args or args.args[0].arg != "self":
            issues.append(_err(f"Helper {h} must take self as its first parameter."))
        if node.decorator_list or args.vararg or args.kwarg or args.kwonlyargs or args.defaults:
            issues.append(_err(f"Helper {h} must be a plain method (no decorators, *args, **kwargs or defaults)."))
        params = {a.arg for a in args.args}
        for sub in ast.walk(node):
            if not isinstance(sub, HELPER_NODES):
                issues.append(_err(f"Helper {h} uses {type(sub).__name__}; helpers may only call page-object methods."))
                break
            if isinstance(sub, ast.Name) and sub.id not in params:
                issues.append(_err(f"Helper {h} uses {sub.id!r}; it may only use self and its own parameters."))
                break
            if isinstance(sub, ast.Attribute) and not (isinstance(sub.value, ast.Name) and sub.value.id == "self"
                                                       and sub.attr in callable_):
                issues.append(_err(f"Helper {h} uses {ast.unparse(sub)[:40]}; it may only call existing methods "
                                   "through self (no locators)."))
                break
        if len(issues) == before:
            signature = "(" + ", ".join(ast.unparse(a) for a in args.args[1:]) + ")"
            helpers.append({"name": h, "signature": signature, "code": ast.get_source_segment(src, node)})
    return helpers, issues


def check_tests(src, class_name, members, helpers, cases):
    """Returns (tests source or None if unusable, issues)."""
    src = textwrap.dedent(src or "").strip()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return None, [_err(f"The test block is not valid Python (line {e.lineno}: {e.msg}).")]

    member_names = ({m["attr"] for m in members if m["attr"]} | {x["name"] for m in members for x in m["methods"]}
                    | {h["name"] for h in helpers} | {"open", "URL"})
    by_number = {int(c["id"].split("-")[1]): c for c in cases}
    issues, seen, used_helpers = [], set(), set()

    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            issues.append(_err("Do not write imports; they are added automatically."))
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue   # a docstring
        if not isinstance(node, ast.FunctionDef):
            issues.append(_err(f"Only test functions are allowed at the top level (found: {ast.unparse(node)[:40]})."))
            continue
        m = re.fullmatch(r"test_tc_(\d+)(?:_\w*)?", node.name)
        if not m:
            issues.append(_err(f"Function {node.name} must be named test_tc_<case number>_<name>; "
                               "helpers belong in the first code block."))
            continue
        n = int(m.group(1))
        ref = f"Test for TC-{n} ({node.name})"
        if n not in by_number:
            issues.append(_err(f"{node.name}: there is no approved case TC-{n}."))
            continue
        if n in seen:
            issues.append(_err(f"There are two tests for TC-{n}; write exactly one."))
        seen.add(n)
        if [a.arg for a in node.args.args] != ["page"] or node.decorator_list:
            issues.append(_err(f"{ref}: it must take exactly one parameter, page, and have no decorators."))

        po_vars = {t.id for s in ast.walk(node) if isinstance(s, ast.Assign)
                   and isinstance(s.value, ast.Call) and isinstance(s.value.func, ast.Name)
                   and s.value.func.id == class_name for t in s.targets if isinstance(t, ast.Name)}
        expects = 0
        case_text = _norm(" ".join([by_number[n]["title"], *by_number[n]["steps"], *by_number[n]["expected"]]))
        for sub in ast.walk(node):
            for bad, why in FORBIDDEN_STATEMENTS.items():
                if isinstance(sub, bad):
                    issues.append(_err(f"{ref}: {why}."))
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                issues.append(_err(f"{ref}: do not import inside a test."))
            if isinstance(sub, ast.Name) and sub.id in FORBIDDEN_NAMES:
                issues.append(_err(f"{ref}: {sub.id} is not allowed in a test."))
            if isinstance(sub, ast.Attribute):
                if sub.attr.startswith("_"):
                    issues.append(_err(f"{ref}: private attributes like {sub.attr} are not allowed."))
                if isinstance(sub.value, ast.Name) and sub.value.id in po_vars:
                    if sub.attr == "page":     # p.page.locator(...) would be an unverified locator
                        issues.append(_err(f"{ref}: do not use {sub.value.id}.page. Use the page object's members; "
                                           "they hold the verified locators."))
                    elif sub.attr not in member_names:
                        issues.append(_err(f"{ref}: {class_name} has no member {sub.attr!r}. "
                                           "Use only the listed members."))
                    if sub.attr in {h["name"] for h in helpers}:
                        used_helpers.add(sub.attr)
            if not isinstance(sub, ast.Call):
                continue
            f = sub.func
            if isinstance(f, ast.Name):
                if f.id == "expect":
                    expects += 1
                elif f.id == class_name:
                    if not (len(sub.args) == 1 and isinstance(sub.args[0], ast.Name) and sub.args[0].id == "page"):
                        issues.append(_err(f"{ref}: create the page object as {class_name}(page)."))
                elif f.id not in SAFE_BUILTINS:
                    issues.append(_err(f"{ref}: calling {f.id}() is not allowed."))
            elif isinstance(f, ast.Attribute):
                base = f.value
                if isinstance(base, ast.Name) and base.id == "page":
                    if f.attr not in PAGE_ALLOWED:
                        issues.append(_err(f"{ref}: page.{f.attr}() is not allowed. Use the page object's members; "
                                           "they hold the verified locators."))
                    elif f.attr == "get_by_text":
                        arg = sub.args[0] if sub.args else None
                        if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                            issues.append(_err(f"{ref}: page.get_by_text() needs a literal text."))
                        elif _norm(arg.value) not in case_text:
                            issues.append(_warn(f"{ref}: looks for text \"{arg.value[:50]}\" that is not in the "
                                                "approved case. Please check it."))
                elif isinstance(base, ast.Name) and base.id == "re":
                    if f.attr not in RE_ALLOWED:
                        issues.append(_err(f"{ref}: re.{f.attr}() is not allowed."))
                elif isinstance(base, ast.Name) and base.id in po_vars:
                    pass   # existence was checked on the Attribute node above
                elif isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id == "expect":
                    if not (f.attr.startswith("to_") or f.attr.startswith("not_to_")):
                        issues.append(_err(f"{ref}: expect(...).{f.attr} is not an assertion."))
                    elif f.attr in ("to_have_text", "to_contain_text") and sub.args \
                            and isinstance(sub.args[0], ast.Constant) and isinstance(sub.args[0].value, str) \
                            and _norm(sub.args[0].value) not in case_text:
                        issues.append(_warn(f"{ref}: asserts the text \"{sub.args[0].value[:50]}\", which is not "
                                            "in the approved case. Please check it."))
                elif isinstance(base, ast.Attribute) and isinstance(base.value, ast.Name) and base.value.id in po_vars:
                    pass   # a Playwright action on a verified member, e.g. p.email.press("Enter")
                else:
                    issues.append(_err(f"{ref}: the call {ast.unparse(f)[:50]}() is not allowed."))
        if expects == 0:
            issues.append(_err(f"{ref}: it has no expect(...) assertion, so it cannot check the expected result."))

    for n in sorted(set(by_number) - seen):
        issues.append(_err(f"There is no test for TC-{n} ({by_number[n]['title'][:50]})."))
    for h in helpers:
        if h["name"] not in used_helpers:
            issues.append(_warn(f"Helper {h['name']} is not used by any test."))
    return src, issues


# ------------------------------------------------------------------ files on screen (generated or edited)
def tests_header(inspection, plan_version):
    class_name, module_path = pom.page_names(inspection)
    return TEST_HEADER.format(title=pom._safe_comment(inspection["page"].get("title"), 80),
                              plan_version=plan_version, inspection_id=inspection["inspection_id"],
                              module=module_path[:-3].replace("/", "."), class_name=class_name)


def file_names(inspection):
    _, module_path = pom.page_names(inspection)
    return module_path, "tests/test_" + module_path.split("/")[-1]


def check_files(inspection, cases, plan_version, page_object_code, tests_code):
    """Check both files exactly as they are now (the tester may have edited them). Python only, no tokens.

    The page object is verified against the scan (every locator must have matched exactly one element),
    and the tests against the page object and the approved cases.
    """
    class_name, members, issues = pom.check_page_object(page_object_code, inspection)
    header = tests_header(inspection, plan_version)
    tests_code = tests_code.replace("\r\n", "\n")
    if not tests_code.startswith(header):
        return issues + [_err("The header of the test file (comments and imports) must stay exactly as generated.")]
    if class_name is None:
        return issues
    _, t_issues = check_tests(tests_code[len(header):], class_name, members, [], cases)
    return issues + t_issues


# ------------------------------------------------------------------ the whole step
def generate_code(inspection, cases, plan_version, force=False):
    """Approved cases -> page object (Python) + tests (model, checked, self-corrected)."""
    if not cases:
        raise ValueError("The approved plan has no test cases.")
    base = pom.build_page_object(inspection)
    class_name, members = base["class_name"], base["members"]

    def check(answer):
        helpers_src, tests_src = split_reply(answer)
        helpers, h_issues = check_helpers(helpers_src, members)
        tests, t_issues = check_tests(tests_src, class_name, members, helpers, cases)
        if tests is None:
            return None, h_issues + t_issues
        return {"helpers": helpers, "tests_src": tests}, h_issues + t_issues

    def repair(value, answer, errors):
        return build_repair_messages(class_name, members, cases, answer, errors)

    result = best_of(build_code_messages(class_name, members, cases), check, repair,
                     purpose="generate_test_code", inspection_id=inspection["inspection_id"],
                     max_tokens=CODE_MAX_TOKENS, max_attempts=MAX_ATTEMPTS, cache_dir=CACHE_DIR, force=force)

    value = result["value"]
    page_object = pom.build_page_object(inspection, value["helpers"])
    tests_code = tests_header(inspection, plan_version) + "\n\n" + value["tests_src"] + "\n"
    ast.parse(tests_code)
    po_name, tests_name = file_names(inspection)
    return {**{k: v for k, v in result.items() if k != "value"},
            "files": {po_name: page_object["code"], tests_name: tests_code},
            "helpers": [h["name"] for h in value["helpers"]], "skipped": page_object["skipped"],
            "error_count": len(errors_of(result["issues"]))}
