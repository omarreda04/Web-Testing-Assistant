"""Assisted maintenance (Phase 2, step 5): compare the scan the tests were built on with a new scan of the
same page, propose evidence-backed locator repairs, and apply the ones the tester approves (gate G4).

Plain Python, no tokens. The rules are made so that nothing is ignored and nothing is guessed:
  - EVERY old element ends with exactly one status: unchanged, repair, ambiguous, removed.
    Every new element is either matched or listed as new. Attribute changes of unchanged elements are listed too.
  - "unchanged": the old locator still matches exactly one element in the new scan, of the same kind.
  - "repair": a single candidate of the same kind has STRONG evidence (same name, label, text, placeholder...),
    clearly more than any other, it has a unique locator, and no other old element claims it.
  - "ambiguous": anything less certain (a tie, only weak evidence, a conflict). The tester chooses.
  - "removed": no element of the same kind and type is left.
  - The repaired page object and tests are checked again (backend/pom.py, backend/codegen.py) before saving.

Repairs only change locator lines in the page object; the tests keep calling the same members
(p.fill_password(...)), so the intent of every test is preserved by construction.
"""
import ast
import hashlib
import json
import re

from backend import pom, revise

STRONG = ("id", "name", "data-test", "data-testid", "label", "text", "placeholder", "aria-label", "href", "value")
CASE_SENSITIVE = {"id", "name", "data-test", "data-testid", "href"}
MAX_CANDIDATES = 5
NAME_FIELDS = ("label", "text", "aria-label", "value")       # what a person reads as the element's name


# ------------------------------------------------------------------ what we know about an element
def facts(item):
    """The comparable facts of an element or output, as {field: value} (empty values left out)."""
    a = item.get("attributes", {})
    if "output_id" in item:
        f = {"id": a.get("id", ""), "data-test": a.get("data-test", ""), "data-testid": a.get("data-testid", ""),
             "role": item.get("role", ""), "tag": item.get("tag", "")}
        if item.get("role") == "heading":               # a heading's text is stable; a status line's is not
            f["text"] = item.get("text", "")
    else:
        f = {k: a.get(k, "") for k in ("id", "name", "data-test", "data-testid", "placeholder", "aria-label", "href")}
        f.update(label=item.get("label", ""), text=item.get("visible_text", ""), tag=item.get("tag", ""),
                 type=(item.get("type") or "").lower())
        if item.get("tag") == "input" and f["type"] in ("submit", "reset", "button"):
            f["value"] = a.get("value", "")             # an input button's label lives in its value
    return {k: re.sub(r"\s+", " ", str(v)).strip() for k, v in f.items() if str(v or "").strip()}


def kind(item):
    """What a test can do with it. Only elements of the same kind can replace each other."""
    if "output_id" in item:
        return "output:" + (item.get("role") or item.get("tag") or "")
    return pom.action_kind(item)


def _same(field, a, b):
    return a == b if field in CASE_SENSITIVE else a.casefold() == b.casefold()


def _words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def evidence(old, new):
    """Field by field: same / different / only on one side. Counts strong and medium evidence."""
    fo, fn = facts(old), facts(new)
    rows, strong, medium, contradictions = [], 0, 0, 0
    for field in sorted(set(fo) | set(fn), key=lambda f: (f not in STRONG, f)):
        a, b = fo.get(field, ""), fn.get(field, "")
        if a and b and _same(field, a, b):
            result = "same"
            strong += field in STRONG
        elif a and b:
            result = "different"
            contradictions += field in STRONG
            if field in ("label", "text", "placeholder", "aria-label"):
                wa, wb = _words(a), _words(b)
                if wa and wb and len(wa & wb) / len(wa | wb) >= 0.5:      # "Email address" vs "Email"
                    result, medium = "similar", medium + 1
        else:
            result = "only old" if a else "only new"
        rows.append({"field": field, "old": a, "new": b, "result": result})
    weak = int(fo.get("tag") == fn.get("tag") and fo.get("type", "") == fn.get("type", ""))
    return {"rows": rows, "strong": strong, "medium": medium, "weak": weak, "contradictions": contradictions}


def renamed(ev):
    """(field, before, now) if the element's visible name changed completely (no field the same, none similar):
    e.g. the id "submit-btn" now sits on a button called "Send copy to me". None otherwise."""
    rows = [r for r in ev["rows"] if r["field"] in NAME_FIELDS and r["old"] and r["new"]]
    if not rows or any(r["result"] in ("same", "similar") for r in rows):
        return None
    r = rows[0]
    return r["field"], r["old"], r["new"]


def _id(item):
    return item.get("element_id") or item.get("output_id")


def _items(scan):
    return list(scan.get("elements", [])) + list(scan.get("outputs", []))


def _unique_codes(item):
    return {ast.dump(ast.parse(c["playwright"], mode="eval").body) for c in item.get("candidate_locators", [])
            if c.get("unique") and pom.is_safe_locator_code(c.get("playwright", ""))}


def _brief(item):
    """A short description for the screen and the model: never instructions, only observed data."""
    loc = pom.best_locator(item)
    return {"id": _id(item), "kind": kind(item), "name": item.get("display_name") or item.get("text", "")[:60],
            "facts": facts(item), "locator": loc["playwright"] if loc else None, "box": item.get("box")}


# ------------------------------------------------------------------ comparing two scans
def compare(old_scan, new_scan):
    """The full maintenance report. Every old element gets exactly one status."""
    olds, news = _items(old_scan), _items(new_scan)
    by_new_code = {}
    for n in news:
        for code in _unique_codes(n):
            by_new_code[code] = n
    items, taken = {}, {}

    # 1. unchanged: the old best locator still finds exactly one element, of the same kind
    for o in olds:
        loc = pom.best_locator(o)
        n = by_new_code.get(ast.dump(ast.parse(loc["playwright"], mode="eval").body)) \
            if loc and pom.is_safe_locator_code(loc["playwright"]) else None
        if n is not None and kind(n) == kind(o) and _id(n) not in taken and renamed(evidence(o, n)):
            # same locator, but a different name: maybe the site gave the old id to another element. Never assume.
            field, before, now = renamed(evidence(o, n))
            items[_id(o)] = {"same_locator": _id(n), "renamed_note": (
                f'The old locator still finds an element, but its {field} changed from "{before}" to "{now}". '
                "Is it still the same element?")}
        elif n is not None and kind(n) == kind(o) and _id(n) not in taken:
            ev = evidence(o, n)
            changed = [r for r in ev["rows"] if r["result"] != "same" and r["field"] in STRONG]
            items[_id(o)] = {"old": _brief(o), "status": "unchanged", "new_id": _id(n), "evidence": ev,
                             "notes": [f'{r["field"]} changed: "{r["old"]}" -> "{r["new"]}"' for r in changed]}
            taken[_id(n)] = _id(o)
        elif n is not None and kind(n) != kind(o):
            items[_id(o)] = {"note_kind": f'The old locator now finds a different kind of element '
                                          f'({kind(n)} instead of {kind(o)}).'}

    # 2. everything else: score the same-kind candidates that are still free
    free = [n for n in news if _id(n) not in taken]
    for o in olds:
        if items.get(_id(o), {}).get("status"):
            continue
        extra = items.get(_id(o), {}).get("note_kind")
        same_locator = items.get(_id(o), {}).get("same_locator")
        renamed_note = items.get(_id(o), {}).get("renamed_note")
        scored = []
        for n in free:
            if kind(n) != kind(o):
                continue
            ev = evidence(o, n)
            scored.append({"new": _brief(n), "evidence": ev, "has_locator": pom.best_locator(n) is not None,
                           "score": [ev["strong"], ev["medium"], ev["weak"], -ev["contradictions"]]})
        scored.sort(key=lambda c: c["score"], reverse=True)
        if same_locator:          # the element the old locator finds comes first, whatever its score
            scored.sort(key=lambda c: c["new"]["id"] != same_locator)
            item = {"old": _brief(o), "notes": [extra] if extra else [], "status": "ambiguous",
                    "candidates": scored[:MAX_CANDIDATES], "reason": renamed_note}
            items[_id(o)] = item
            continue
        plausible = [c for c in scored if c["evidence"]["strong"] or c["evidence"]["medium"]]
        weak_only = [c for c in scored if not (c["evidence"]["strong"] or c["evidence"]["medium"]) and c["evidence"]["weak"]]
        item = {"old": _brief(o), "notes": [extra] if extra else []}
        if plausible:
            best = plausible[0]
            runner_up = plausible[1]["score"][:2] if len(plausible) > 1 else None
            clear = best["evidence"]["strong"] >= 1 and (runner_up is None or best["score"][:2] > runner_up)
            if clear and best["has_locator"]:
                item.update(status="repair", new_id=best["new"]["id"], candidates=[best])
            else:
                item.update(status="ambiguous", candidates=plausible[:MAX_CANDIDATES],
                            reason=("The best match has no unique locator in the new scan." if clear else
                                    "Several elements match equally well." if best["evidence"]["strong"]
                                    else "Only partly similar elements were found."))
        elif weak_only:
            item.update(status="ambiguous", candidates=weak_only[:MAX_CANDIDATES],
                        reason="Nothing with the same name, label or text is left; only elements of the same "
                               "kind and type. Which one (if any) is it?")
        else:
            item.update(status="removed", candidates=[],
                        reason="No element of the same kind and type is on the new page.")
        items[_id(o)] = item

    # 3. one new element can replace only one old element: a conflict makes both ambiguous
    claims = {}
    for oid, it in items.items():
        if it["status"] == "repair":
            claims.setdefault(it["new_id"], []).append(oid)
    for nid, oids in claims.items():
        if len(oids) > 1:
            for oid in oids:
                it = items[oid]
                it.update(status="ambiguous", reason=f"{len(oids)} old elements point to the same new element.")
                it.pop("new_id", None)

    matched = {it.get("new_id") for it in items.values()}
    new_only = [_brief(n) for n in news if _id(n) not in matched]
    report = {"old_scan": old_scan["inspection_id"], "new_scan": new_scan["inspection_id"],
              "items": [{"old_id": oid, **items[oid]} for oid in (_id(o) for o in olds)],
              "new_elements": new_only}
    report["summary"] = {s: sum(1 for i in report["items"] if i["status"] == s)
                         for s in ("unchanged", "repair", "ambiguous", "removed")}
    report["summary"]["new"] = len(new_only)
    report["report_id"] = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()[:16]
    return report


# ------------------------------------------------------------------ which tests use what
def page_object_parts(po_code):
    """{attr: locator code}, {method: (set of attrs, set of methods) it uses} from a page object."""
    cls = next(n for n in ast.parse(po_code).body if isinstance(n, ast.ClassDef))
    attrs, methods = {}, {}
    for f in (n for n in cls.body if isinstance(n, ast.FunctionDef)):
        if f.name == "__init__":
            for st in f.body:
                if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Attribute) \
                        and ast.unparse(st.targets[0].value) == "self" and st.targets[0].attr != "page":
                    attrs[st.targets[0].attr] = st
        else:
            used = {n.attr for n in ast.walk(f) if isinstance(n, ast.Attribute)
                    and isinstance(n.value, ast.Name) and n.value.id == "self"}
            methods[f.name] = (f, used)
    return cls, attrs, methods


def usage(po_code, tests_code):
    """{case_id: set of page-object attrs the test reaches}, through methods and helpers."""
    _, attrs, methods = page_object_parts(po_code)

    def reach(name, seen):
        if name in seen:
            return set()
        seen.add(name)
        if name in attrs:
            return {name}
        if name in methods:
            return set().union(*[reach(u, seen) for u in methods[name][1]] or [set()])
        return set()
    out = {}
    for n, f in revise.test_functions(tests_code).items():
        fn = ast.parse(f["src"]).body[0]
        names = {a.attr for a in ast.walk(fn) if isinstance(a, ast.Attribute) and isinstance(a.value, ast.Name)}
        out[f"TC-{n}"] = set().union(*[reach(x, set()) for x in names] or [set()])
    return out


def attr_owners(po_code, old_scan):
    """{attr: old element/output id} for the page object's locator lines, found by the locator itself."""
    _, attrs, _ = page_object_parts(po_code)
    by_code = {}
    for item in _items(old_scan):
        for code in _unique_codes(item):
            by_code[code] = _id(item)
    return {a: by_code.get(ast.dump(st.value)) for a, st in attrs.items()}


def changed_members(po_old, po_new):
    """Attrs and methods whose code differs between two page-object versions (for "rerun affected tests")."""
    _, a1, m1 = page_object_parts(po_old)
    _, a2, m2 = page_object_parts(po_new)
    attrs = {a for a in set(a1) | set(a2) if a not in a1 or a not in a2 or ast.dump(a1[a].value) != ast.dump(a2[a].value)}
    methods = {m for m in set(m1) | set(m2)
               if m not in m1 or m not in m2 or ast.dump(m1[m][0]) != ast.dump(m2[m][0])}
    return attrs | methods


def affected_by_change(po_old, po_new, tests_code):
    """Tests that use any page-object member whose code changed."""
    changed = changed_members(po_old, po_new)
    _, attrs, methods = page_object_parts(po_new)
    hit = set()
    for name in changed:                      # a changed method counts through the attrs it reaches
        if name in attrs:
            hit.add(name)
        elif name in methods:
            hit |= {u for u in methods[name][1] if u in attrs} or {name}
    uses = usage(po_new, tests_code)
    direct = {}
    for n, f in revise.test_functions(tests_code).items():
        fn = ast.parse(f["src"]).body[0]
        direct[f"TC-{n}"] = {a.attr for a in ast.walk(fn) if isinstance(a, ast.Attribute)}
    return sorted((c for c in uses if uses[c] & hit or direct[c] & changed), key=revise.case_number)


# ------------------------------------------------------------------ applying the tester's decisions (gate G4)
def resolve(report, decisions):
    """decisions: {old_id: new_id or None}. Every item that is not unchanged needs one.
    Returns {old_id: new_id or None} for every old element, or raises ValueError."""
    mapping, missing = {}, []
    for it in report["items"]:
        oid = it["old_id"]
        if it["status"] == "unchanged":
            mapping[oid] = it["new_id"]
            continue
        if oid not in decisions:
            missing.append(oid)
            continue
        choice = decisions[oid]
        allowed = {c["new"]["id"] for c in it.get("candidates", [])}
        if choice is not None and choice not in allowed:
            raise ValueError(f"{oid}: {choice} was not one of the proposed candidates.")
        mapping[oid] = choice
    if missing:
        raise ValueError(f"Decide every change first: {', '.join(missing)}.")
    used = [n for n in mapping.values() if n]
    dup = sorted({n for n in used if used.count(n) > 1})
    if dup:
        raise ValueError(f"{', '.join(dup)} was chosen for two different old elements.")
    return mapping


def repair_page_object(po_code, old_scan, new_scan, mapping):
    """Change only what must change: repaired locator lines, removed members (and the methods that need them),
    new members for new elements. Helpers and the tester's own edits are kept."""
    lines = po_code.split("\n")
    cls, attrs, methods = page_object_parts(po_code)
    owners = attr_owners(po_code, old_scan)
    new_by_id = {_id(i): i for i in _items(new_scan)}
    removed_attrs, repaired, dropped_methods = set(), {}, set()
    for attr, st in attrs.items():
        oid = owners.get(attr)
        if oid is None:
            continue                          # not one of the scan's locators: check_page_object will report it
        nid = mapping.get(oid)
        if nid is None:
            removed_attrs.add(attr)
            continue
        loc = pom.best_locator(new_by_id[nid])
        if loc is None or not pom.is_safe_locator_code(loc["playwright"]):
            raise ValueError(f"{nid} has no unique locator in the new scan, so the page object cannot use it. "
                             "Choose another candidate, or 'removed'.")
        if ast.dump(ast.parse(loc["playwright"], mode="eval").body) != ast.dump(st.value):
            repaired[attr] = (st, loc["playwright"], nid)
    # methods that (directly or through other methods) need a removed attr go too
    changed = True
    while changed:
        changed = False
        for name, (f, used) in methods.items():
            if name not in dropped_methods and used & (removed_attrs | dropped_methods):
                dropped_methods.add(name)
                changed = True
    edits = []                                # (first line, last line, replacement lines), 1-based
    for attr, (st, code, nid) in repaired.items():
        indent = lines[st.lineno - 1][:len(lines[st.lineno - 1]) - len(lines[st.lineno - 1].lstrip())]
        old_code = ast.unparse(st.value)
        item = new_by_id[nid]
        what = item["tag"] + (f"[{item['type']}]" if item.get("type") else "") if "element_id" in item else (item.get("role") or item["tag"])
        edits.append((st.lineno, st.end_lineno, [f"{indent}self.{attr} = {code}  # "
                                                 f"{pom._describe(item, pom._safe_comment(what))}, repaired by maintenance "
                                                 f"(was {pom._safe_comment(old_code, 70)})"]))
    for attr in removed_attrs:
        st = attrs[attr]
        edits.append((st.lineno, st.end_lineno, []))
    for name in dropped_methods:
        f = methods[name][0]
        end = f.end_lineno + (1 if f.end_lineno < len(lines) and not lines[f.end_lineno].strip() else 0)
        edits.append((f.lineno, end, []))
    for first, last, new in sorted(edits, reverse=True):
        lines[first - 1:last] = new

    # new elements (not matched to any old one) become new members, so later tests can use them
    used_names = {n for n in pom.RESERVED} | set(attrs) | set(methods)
    matched = {n for n in mapping.values() if n}
    added_init, added_methods, added = [], [], []
    for item in _items(new_scan):
        if _id(item) in matched:
            continue
        m = pom.element_member(item, used_names) if "element_id" in item else pom.output_member(item, used_names)
        if "skipped" in m:
            continue
        added_init.append(m["init_line"] + "  (new in this scan)")
        added_methods += m.get("method_lines", [])
        added.append(_id(item))
    code = "\n".join(lines)
    if added_init:
        cls2 = next(n for n in ast.parse(code).body if isinstance(n, ast.ClassDef))
        init = next(n for n in cls2.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
        lines = code.split("\n")
        lines[init.end_lineno:init.end_lineno] = added_init
        code = "\n".join(lines)
    if added_methods:
        code = code.rstrip("\n") + "\n\n    # --- Added by maintenance for elements that are new in this scan ---\n" + \
            "\n".join(added_methods).rstrip() + "\n"
    code = code.replace(f"from inspection {pom._safe_comment(old_scan['inspection_id'], 80)}.",
                        f"from inspection {pom._safe_comment(new_scan['inspection_id'], 80)} "
                        f"(repaired by maintenance from {pom._safe_comment(old_scan['inspection_id'], 80)}).", 1)
    if not code.endswith("\n"):
        code += "\n"
    return code, {"repaired": sorted(repaired), "removed": sorted(removed_attrs),
                  "removed_methods": sorted(dropped_methods), "added": added}


ID_REF = re.compile(r"\b(?:el|out)_\d+\b")


def move_ids(text, mapping, names=None):
    """Element and output ids inside a case's text, moved to the new scan in one pass ("Click el_4" -> "Click el_5").
    An element that is gone becomes "[removed: Reset]", so nobody reads an id that now means another element."""
    def sub(m):
        old = m.group(0)
        if old not in mapping:
            return old
        return mapping[old] or f"[removed: {(names or {}).get(old) or old}]"
    return ID_REF.sub(sub, text)


def move_plan(cases, mapping, delete_cases, names=None):
    """The plan on the new scan: element ids mapped (in element_ids AND inside the texts), deleted cases dropped.
    Nothing else in the texts changes. names: {old id: element name}, for the "[removed: ...]" marks."""
    out, numbers = [], {}
    for c in cases:
        if c["id"] in delete_cases:
            continue
        ids = [mapping[i] for i in c.get("element_ids", []) if mapping.get(i)]
        new = {**c, "element_ids": ids, "id": f"TC-{len(out) + 1}",
               "title": move_ids(c.get("title", ""), mapping, names),
               "steps": [move_ids(x, mapping, names) for x in c.get("steps", [])],
               "expected": [move_ids(x, mapping, names) for x in c.get("expected", [])]}
        numbers[c["id"]] = new["id"]
        out.append(new)
    return out, numbers


def move_tests(tests_code, new_header, numbers):
    """The test file on the new scan: new header, tests of deleted cases removed, renumbered. Bodies untouched."""
    funcs = revise.test_functions(tests_code)
    parts = []
    for n in sorted(funcs):
        new_id = numbers.get(f"TC-{n}")
        if new_id:
            parts.append(revise._rename(funcs[n]["src"], n, revise.case_number(new_id)))
    return new_header + "\n\n" + "\n\n\n".join(p.strip() for p in parts) + "\n"
