# Module 3: Code generation and review (page object + tests, gate G3)

Brief, Phase 2: *"Generate maintainable Python tests from the approved plan (Page Object Model). Use stable locators
from the inspection. Let the tester review and edit the code. Require explicit approval before execution."*
Brief, quality rules: *"Never weaken or remove expected results to make a test pass. Keep real application failures
visible."*

**How to read this file.** Every test says **what it is and why**, the **steps** (what to press) and the **expected**
result. Tick the box; if something differs, note the test id and what you saw.

**What was measured.** Everything was run for real on 2026-12-10, through the real API, with the real model and your
own approved plans (contact v3, login v1), on a copy of your storage. Model answers can differ a little per call; for
model steps the file says what must *always* be true and shows the measured example.

**Cost.** About 4–6 model calls for the whole file (each under 1.5 k tokens). Tests marked **(0 tokens)** are free.

---

## Part 1: How the module works (for the TA discussion)

### 1.1 The idea in three sentences
The approved plan says **what** to test; this module turns it into runnable Python. **Python** (not the model) writes
the page object from the locators the inspector verified, so a test can never use an invented locator. The **model**
writes only the test functions; Python then checks that every test does exactly what its approved case says, and the
tester reviews, edits, and approves **exactly these versions** for execution (gate **G3**).

### 1.2 Who writes what

| File | Written by | Contains |
|---|---|---|
| `pages/contact_page.py` (page object) | **Python**, 0 tokens | the URL; one member per element and output with its **verified** locator (it matched exactly one element in the scan); one small method per action (`fill_email(value)`, `click_submit_btn()`) |
| `tests/test_contact_page.py` (tests) | header and imports: **Python**; test functions: **the model** | one `test_tc_<n>_...` per approved case: open the page, the steps, an `expect(...)` per expected result |

Why split it: locators are facts from the scan, so the model has no reason to touch them; the model only translates
plain-language steps into calls. That also keeps the prompt small (~900 tokens for 4 cases): it gets one line per
member, not the whole page.

Optional **helpers**: if steps repeat (log in in every test), the model may suggest a method like
`login(self, username, password)`. Python accepts it only if it just calls existing methods (no locators, no logic),
and adds it in a clearly labelled section of the page object.

### 1.3 What happens when you click "Generate code from the approved plan"

```
code.js ── POST /api/inspections/<scan>/code/generate
   ▼ backend/code_api.py
   1. one generation at a time; the plan must be APPROVED (G2) and belong to THIS scan
   ▼ backend/pom.py: build_page_object()            (Python, 0 tokens)
   2. page object from the scan: best verified locator per element and output
   ▼ backend/codegen.py: generate_code()
   3. prompt = rules + one line per member + the approved cases (id, title, element ids, steps, expected)
   4. model answer = two code blocks: helpers (or "# none") and the test functions
   5. FREE CHECKS (1.4); a Problem → one short repair prompt (at most 3 attempts, the BEST attempt is kept)
   6. Python adds the header and imports, lays the tests out with two blank lines between functions
   ▼ code_api.py
   7. saved as new VERSIONS: page object (source python), tests (source model), plus which plan version and scan
      they were built from. An identical request later is reused (0 tokens, no new version).
```

### 1.4 The free Python checks (run on generation AND on every save of your edits)

**Problems** (red, block approval; during generation they go back to the model):

| Check | Why it matters |
|---|---|
| valid Python; header and imports exactly as generated; no imports in tests | the file Python controls stays controlled |
| page object: every locator matched exactly one element in **this** scan; URL is the inspected page; `open()` unchanged; methods only call members (no new locators, no logic) | tests act only on verified elements of the approved target |
| exactly one test per approved case, named `test_tc_<n>_...`, parameter `page` only | every approved case is tested, nothing extra |
| only page-object members, `expect(...)`, `re`, and `page.get_by_text / wait_for_url / go_back / reload` | no `page.locator(...)` of its own, no files, network, `os`, `eval`, sleeps |
| no `try`, `if`, loops, nested functions, lambdas, comprehensions | a check inside them might never run: **every check always runs** |
| at least one `expect(...)` **per expected result** | a case with 4 expected results needs 4 checks |
| every value the case **types** and every text it **expects** (in double quotes), and every address it names, appears in its test | catches swapped tests, changed inputs, dropped or partial checks |
| a checked value (`to_have_text`, `to_contain_text`, `to_have_value`, `to_have_url`, `to_have_title`) is a literal written in the approved case | **the approved plan is the only source of expected values** |
| a pattern that matches any text (`re.compile(".*")`, `re.compile("")`) or `to_contain_text("")` | such a check can never fail |

**Checks** (orange, never block; you decide and confirm a dialog when approving):

| Check | Example |
|---|---|
| a `not_to_...` check when the case says nothing like not / no / empty / hidden | `not_to_have_text("Thank you...")` |
| a custom `timeout=` | `to_have_text("...", timeout=1)` fails by timing, not by the site |
| a regex that is not clearly a value of the case | `to_have_url(re.compile(r".*/home"))` |
| `page.get_by_text("X")` with a text that is not in the case | |
| a page-object member that now finds a **different** element than Python generated it for | `self.submit_btn now finds el_5 "Reset", but Python generated it for el_4 "Submit"` |
| a model helper that no test uses | |

The same "is this value written in the approved case?" rule is used when a test is revised after a failure
(Module 4): one rule everywhere.

### 1.5 Versions and gate G3
- Page object and tests are versioned separately; the code also records **which plan version** and **which scan** it was built from.
- **Approve execution** first saves what is on screen (identical content adds no version), then approves **those exact
  versions**. Only approved versions are ever run (Module 4).
- The approval is cancelled by: any edit; a **newer approved plan** (the code is then "outdated"); being on another scan.
- **Update code to the new plan**: when the plan changed, tests of unchanged cases are kept **exactly as you reviewed
  them**, and the model writes only the changed or new cases (cheaper, and nothing you reviewed is silently rewritten).

### 1.6 Talking points
- **Locators are never written by the model**: Python copies verified ones; the model cannot invent a selector.
- **The plan is the contract**: a test must type the case's values and check the case's texts, one check per expected
  result, always executed. A weakened test cannot be approved, whether the model or a person weakened it.
- **Self-correction is free until it is needed**: checks cost nothing; only real problems trigger a short repair call.
- **The human approves exact versions**: any change, including a new plan, needs a new review.

---

## Part 2: Setup

1. Practice site v1 running (`python practice_site/serve.py v1`), assistant running, **Ctrl+F5** in the browser.
2. Past inspections → your **contact** scan (`127.0.0.1:8001/contact.html`) with the **approved** plan v3:
   TC-1 valid form "Thank you, John! Your message was sent.", TC-2 empty form "All fields are required.", TC-3 invalid
   email `john@` "Please enter a valid email address.", TC-4 Reset clears the three fields and the status line.
   (If you reset storage: inspect it, approve a plan like that first, see Module 2.)
3. Scroll to **Generated code (Page Object Model + tests)**.

How to edit in the tests below: click into the tests box, use **Ctrl+F** of the browser to find the text, change it,
click **Save edits**, read the lines under the code. To undo, change it back and save, or use History.

---

## Part 3: Test cases

### Group A: Generating code

#### A1. Generate from the approved plan (1 call)
**What this is and why.** The main path: approved plan → page object (Python) + tests (model), checked for free.

**Steps.** Click **Generate code from the approved plan**.

**Expected.**
- [ ] While waiting: "Writing the page object, asking the model for the tests, then checking them..."
- [ ] Then green "Code ready. Review it below."
- [ ] Trail: "Attempt 1 (kept): no problems found [~2 s, ~920 in / ~440 out (provider)]" and "All checks passed. Total:
  1 call(s), ... | model: gemini-3.5-flash-lite | helpers from the model: none".
- [ ] "Built from test plan v3 on scan 20261210-165048_..."; red badge **Execution not approved**.
- [ ] Two files: `pages/contact_page.py v1 (written by Python)` and `tests/test_contact_page.py v1 (written by the model)`.
- [ ] Green line: "All checks passed: verified locators; one test per approved case that types its exact values and
  checks its exact texts; a check for every expected result; nothing that could skip, weaken or hide a check."

Measured: 1 call, 918 in / 438 out, 2.1 s, all checks passed on the first attempt.

#### A2. Read the page object (0 tokens)
**What this is and why.** The tester must be able to see where every locator comes from.

**Expected** in `pages/contact_page.py`:
- [ ] Header "# Generated by Python (not by the model) from inspection ... Every locator below matched exactly one element when the page was scanned."
- [ ] `URL = 'http://127.0.0.1:8001/contact.html'`
- [ ] One line per element with its scan id and name as a comment, e.g.
  `self.email = page.locator('[id="email"]')  # el_2 "Email address" input[text]`
- [ ] Outputs: `self.form_status = page.locator('[id="form-status"]')  # out_1 status, empty when scanned` and the heading.
- [ ] Methods: `open()`, `fill_first_name(value)`, `fill_email(value)`, `fill_message(value)`, `click_submit_btn()`,
  `click_reset_btn()`, `click_nav_home()`.

#### A3. Read the tests (0 tokens)
**Expected** in `tests/test_contact_page.py`:
- [ ] Header "# Written by the model from approved test plan v3 (inspection ...)" and the imports (added by Python).
- [ ] Four functions `test_tc_1_...` to `test_tc_4_...`, two blank lines between them.
- [ ] Each: `p = ContactPage(page)`, `p.open()`, the steps with the plan's exact values (`p.fill_email("john@")` in TC-3).
- [ ] Checks with the plan's exact texts, e.g. `expect(p.form_status).to_have_text("Thank you, John! Your message was sent.")`;
  TC-4 has **four** checks: `to_have_value("")` for the three fields and `to_have_text("")` for the status line.

#### A4. Same plan again: reuse (0 tokens)
**Steps.** Click **Generate code from the approved plan** again.

**Expected.** "Reused an earlier identical result."; the trail says no model call was made; both files stay **v1**.

#### A5. Login page (1 call)
**Steps.** Past inspections → the login scan (`127.0.0.1:8001/`) with its approved plan → **Generate code from the approved plan**.

**Expected.**
- [ ] `pages/home_page.py` with class `HomePage` (the site root is called Home), members `username`, `password`,
  `login_btn`, output `login_error`.
- [ ] The redirect case is checked with `expect(page).to_have_url(re.compile(r"...welcome\.html"))`.

Measured: 1 call, 798 in / 273 out, 3.1 s, first attempt passed. Go back to the contact scan afterwards.

### Group B: The checks catch weakened tests (0 tokens)
**What this is and why.** The brief forbids weakening tests. These are the ways a bad model answer, or a careless edit,
could make a test pass without really testing. Each one must be stopped. For each row: make the edit in the **tests**
box, **Save edits**, read the line under the code, then undo it (change back + Save, or keep going and restore at the end).

All rows were measured; the line starts with **Problem** (red) or **Check** (orange). `TC-n (...)` stands for the test name.

| ID | Edit (find → replace) | Expected line | Why it is wrong |
|---|---|---|---|
| B1 | TC-1: `to_have_text("Thank you, John! Your message was sent.")` → `to_have_text(re.compile(".*"))` | **Problem**: ... to_have_text(re.compile('.*')) matches any text, so it can never fail. ... | passes for any page |
| B2 | same → `to_contain_text("")` | **Problem**: ... to_contain_text("") is true for every text, so it can never fail. ... | same |
| B3 | TC-2: `to_have_text("All fields are required.")` → `to_contain_text("All fields")` | **Problem**: ... the approved case expects "All fields are required.", but the test never uses it. A test must use exactly the values and texts of TC-2. | a partial text hides a wrong message |
| B4 | TC-1 check → `to_have_text("Message sent")` | **Problem**: ... to_have_text("Message sent") checks a value that is not written in the approved case. ... (and "never uses it") | an invented expected value |
| B5 | put TC-1's last line inside `for _ in range(0):` (indent it) | **Problem**: ... a loop could run a check zero times ... | the check never runs |
| B6 | same with `while True:` | **Problem**: ... a loop could hang or skip a check ... | the test hangs |
| B7 | same inside `def later():` | **Problem**: ... a function inside a test could hold a check that never runs. | never called |
| B8 | TC-1 last line → `later = lambda: expect(p.form_status).to_have_text("Thank you, John! Your message was sent.")` | **Problem**: ... a lambda could hold a check that never runs. | never called |
| B9 | TC-4: delete the line `expect(p.form_status).to_have_text("")` | **Problem**: ... the approved case has 4 expected result(s) but the test has only 3 expect(...) check(s). ... | an expected result is not checked |
| B10 | TC-3: `p.fill_email("john@")` → `p.fill_email("john@x.com")` | **Problem**: ... the approved case types "john@", but the test never uses it. ... | it no longer tests a bad email |
| B11 | rename `test_tc_1_` → `test_tc_9_`, and `test_tc_2_` → `test_tc_1_`, then `test_tc_9_` → `test_tc_2_` (bodies swapped) | **Problem** lines for both tests, e.g. "Test for TC-2 (...): to_have_text("Thank you, John! Your message was sent.") checks a value that is not written in the approved case." and "... the approved case expects "All fields are required.", but the test never uses it." | each number tests the other case |
| B12 | TC-1: `to_have_text(` → `not_to_have_text(` | **Check**: ... not_to_have_text(...) checks that something is NOT so, but the approved case does not say not / no / empty / hidden. ... | inverted |
| B13 | TC-1: add `, timeout=1` before the last `)` | **Check**: ... sets its own timeout. A short timeout fails by timing, not because of the website ... | flaky |
| B14 | TC-1: add a line `page.wait_for_timeout(5000)` | **Problem**: ... page.wait_for_timeout() is not allowed. ... | sleeps make tests slow and flaky |
| B15 | TC-1: add `page.locator("#form-status").click()` | **Problem**: ... page.locator() is not allowed. Use the page object's members ... | an unverified locator |
| B16 | TC-1: wrap the last line in `try:` / `except Exception:` / `pass` | **Problem**: ... try/except could hide a real failure. | hides a real failure |
| B17 | delete the whole TC-4 function | **Problem**: There is no test for TC-4 (Reset form fields). | an approved case is untested |
| B18 | add `import os` under the imports | **Problem**: The header of the test file (comments and imports) must stay exactly as generated. | |

- [ ] **B19.** With any **Problem** on screen, click **Approve execution** → "Fix the problems listed above before approving
  execution." The badge stays red.
- [ ] **B20.** With only **Check** lines (e.g. B13), click **Approve execution** → dialog "1 check(s) need your attention
  (see above). Approve execution anyway?". Cancel.
- [ ] Undo all edits (History → restore the generated version, or edit back) until the green line shows again.

### Group C: The page object (0 tokens)
**What this is and why.** The page object is Python's, built from facts. The tester may still edit it; the checks make
sure it keeps using verified locators on the approved page.

| ID | Edit in `pages/contact_page.py` | Expected line |
|---|---|---|
| C1 | `page.locator('[id="email"]')` → `page.locator('#e-mail')` | **Problem**: Locator self.email = page.locator('#e-mail') did not match exactly one element in scan 20261210-165048_... Use a locator from the scan. |
| C2 | `self.submit_btn = page.locator('[id="submit-btn"]')` → `self.submit_btn = page.locator('[id="reset-btn"]')` | **Check**: self.submit_btn now finds el_5 "Reset", but Python generated it for el_4 "Submit". Every test that uses it now acts on the other element. Check that this is intended. |
| C3 | `URL = 'http://127.0.0.1:8001/contact.html'` → `URL = 'https://example.com'` | **Problem**: URL must be the inspected page http://127.0.0.1:8001/contact.html (tests may only run against the approved target). |
| C4 | in `def open(self):` change the body to `self.page.goto("https://example.com")` | **Problem**: open() must be exactly: self.page.goto(self.URL). |
| C5 | add a method `def debug(self):` / `self.page.evaluate("1")` | **Problem**: Method debug uses self.page.evaluate; it may only call existing methods or act on verified members (no new locators). |

Undo the edits afterwards.

### Group D: Approval, gate G3 (0 tokens)
**What this is and why.** Only code a human approved is ever run, and only the exact versions approved.

| ID | Do | Expected |
|---|---|---|
| D1 | All checks green, **Approve execution** | "Execution approved for exactly these versions." Green **EXECUTION APPROVED at <time> UTC**. Versions unchanged (approving unchanged code adds no version) |
| D2 | Change one character in a comment of the tests, **Save edits** | "Saved. Checks ran again on your edits." The tests file becomes **vN+1 (edited by the tester)**; badge red **Execution not approved** |
| D3 | Edit without saving, **Approve execution** | approve saves first: the new version is created and **that** one is approved |
| D4 | Code approved, then a new plan version approved; click **Generate code from the approved plan** | dialog "New code replaces the code on screen: the execution approval of the code on screen no longer applies. Earlier versions stay in the history. Continue?" → **Cancel**: nothing happens |
| D5 | Edit without saving, click **Generate code from the approved plan** | dialog "... your unsaved edits are lost ..." → **Cancel** |
| D6 | Code approved, nothing edited, **Generate code from the approved plan** | **no** dialog (the same plan reuses the same code: the approval stays) |

### Group E: The plan changed (1 call)
**What this is and why.** If the tester changes the plan, the code no longer matches what was approved. It must not run,
and moving it forward must not throw away the tests you already reviewed.

1. In the **plan**: TC-3, step `Type "john@" into el_2` → `Type "john.example.com" into el_2`. **Approve test plan**.
   - [ ] Code card: yellow note "The approved test plan changed after this code was generated. Click "Update code to the
     new plan": tests of unchanged cases stay exactly as you reviewed them, and the model writes only the changed or new cases."
   - [ ] Badge red **Execution not approved** (the approval belonged to code for the old plan), and the button
     **Update code to the new plan (only changed cases)** appears.
2. Click **Approve execution**.
   - [ ] "Could not approve: The approved test plan changed after this code was generated. Click "Update code to the new
     plan" (tests of unchanged cases stay as you reviewed them), then approve again."
3. Click **Update code to the new plan (only changed cases)**.
   - [ ] "Code updated to the new plan. Review the change, then approve execution."
   - [ ] Trail "Kept as reviewed: TC-1, TC-2, TC-4 | written by the model: TC-3" and a diff that shows only the plan
     version in the header and `-    p.fill_email("john@")` / `+    p.fill_email("john.example.com")`.
4. **Approve execution** → approved.

Measured: 1 call, 591 in / 115 out; only TC-3 was rewritten. (Put the plan back to `john@` afterwards and update again
if you want the original.)

### Group F: Pinned to the scan (0 tokens)
Switch the practice site to v2 (`python practice_site/serve.py v2`) and inspect the contact page again.

| ID | Expected |
|---|---|
| F1 | The code card shows the code with "This code belongs to another scan (...), so it is read-only here. Open that scan, or run maintenance to move it to this scan." |
| F2 | **Save edits** and **Approve execution** are greyed out |
| F3 | Past inspections → the v1 contact scan: editable again |

Switch back to v1.

### Group G: Errors (0 tokens)

| ID | Do | Expected |
|---|---|---|
| G1 | A page whose plan is **not** approved (edit and save the plan without approving) → **Generate code from the approved plan** | "Could not generate: Approve the test plan first (gate G2). Code is only generated from an approved plan." |
| G2 | Click **Generate** in two tabs at once | the second: "Could not generate: Code is already being generated" |
| G3 | (when Gemini is overloaded) | "Could not generate: The model is busy or unavailable right now (provider answered HTTP 503). Try again in a minute." |

---

## Part 4: Issues found in this module

| # | Issue | Status |
|---|---|---|
| 1 | A check inside a loop, nested function or lambda passed (it may never run); `while True` passed | **Fixed** (B5–B8) |
| 2 | Nothing checked that a test uses its case's values and texts: swapped tests, changed inputs, partial texts passed | **Fixed** (B3, B10, B11) |
| 3 | An invented expected text was only an orange hint; a pattern matching anything (`".*"`, `""`) or `to_contain_text("")` passed | **Fixed**: Problems (B1, B2, B4) |
| 4 | One check was enough for a case with several expected results | **Fixed**: one per expected result (B9) |
| 5 | Inverted checks passed silently | **Fixed**: orange Check (B12) |
| 6 | Custom timeouts passed silently | **Fixed**: orange Check (B13) |
| 7 | A page-object member could be pointed at another element of the scan silently | **Fixed**: orange Check naming both elements (C2) |
| 8 | "Ask the model again" replaced approved or edited code without asking | **Fixed**: dialog (D4, D5). Later the button was removed: a cached result is only reused if it passes every check, and a test you dislike is revised (Run step) or edited |
| 9 | After a new plan was approved, the code still showed **EXECUTION APPROVED** (a run was refused, with a vague message) | **Fixed**: the approval no longer applies; clear messages that point to "Update code to the new plan" (E1, E2) |
| 10 | Model tests had one blank line between functions, updated ones two: diffs showed fake changes | **Fixed**: always two (E3) |

**Known limits (by design).** An unquoted expected result ("Field el_1 is empty") cannot be matched word by word; it is
covered by the one-check-per-expected-result rule and by your review. Values in single quotes are not checked (they are
too often apostrophes); the plan module writes values in double quotes.
