# Module 5: Maintenance (the website changed: rescan, compare, repair, gate G4)

Brief, Phase 2: *"When the application changes, rescan the page, detect broken locators, propose repairs, and let the
tester approve them. Flag uncertain repairs instead of silently changing tests. Preserve test intent."*

**How to read this file.** Every test says **what it is and why**, the **steps** and the **expected** result.

**What was measured.** Everything below was run for real on 2026-12-10: real scans of practice site v2 by the inspector,
the real model for the opinion, real runs of the repaired tests on v2, on a copy of your storage.

**Cost.** 1 model call (the optional opinion). Comparing, deciding and applying cost **0 tokens**.

---

## Part 1: How the module works (for the TA discussion)

### 1.1 The idea in three sentences
The tests are tied to the scan they were built on. When the website changes, the tester rescans the page, and
**Python** (no tokens) compares the old scan with the new one element by element, with evidence: what stayed, what can
be repaired with certainty, what is uncertain, what is gone. Nothing changes until the tester has decided **every**
change and approves (gate **G4**); then only locator lines and element ids move, so every test keeps its intent.

### 1.2 What v2 of the practice site changes

| Page | v1 | v2 |
|---|---|---|
| Login | `id="password"`, `id="login-btn"` | `id="pwd"` (same name, label, placeholder), `id="signin-btn"` (same text "Login") |
| Contact | Submit (`submit-btn`), Reset (`reset-btn`) | **no** Submit and Reset; new: Subscribe checkbox, **two** submit buttons "Send message" and "Send copy to me" |

### 1.3 The comparison: every old element gets exactly one status

| Status | Rule | On screen |
|---|---|---|
| **Unchanged** | the old locator still finds exactly one element of the same kind, **with the same name** | folded list |
| **Clean repair** | one element of the same kind has **strong** evidence (same name, label, text, placeholder, id, ...), clearly more than any other, has a unique locator, and no other old element claims it | proposed, preselected; you can reject it |
| **Needs your choice** | anything less certain: a tie, only weak evidence (same tag and type only), two old elements claiming one new one, or the old locator now finds an element **with a different name** | candidates with pictures and evidence; you choose |
| **Removed** | no element of the same kind and type is left | you accept it |

**Evidence**, field by field (shown as ✓ same / ≈ similar / ✗ different / only before / only now):
- **strong**: id, name, data-test, label, text, placeholder, aria-label, href, value: "same" counts;
- **medium**: label/text/placeholder that share at least half their words ("Email address" ≈ "Email");
- **weak**: same tag and type only.

Only elements of the same **kind** can replace each other (a button for a button, a field for a field). Python never
picks between equal candidates: that is exactly the "flag uncertain repairs" rule.

### 1.4 Applying the decisions (gate G4)
- **Plan**: element ids move to the new scan, in `element_ids` **and inside the texts** ("Click el_4" becomes "Click el_5";
  an element that is gone becomes `[removed: Reset]`). Nothing else in the texts changes, so the plan approval is
  **carried over**, unless a kept case lost an element (then you fix and approve the plan again, G2).
- **Page object**: only the repaired locator lines change (with a comment "repaired by maintenance (was ...)"); members
  of removed elements and the methods that need them are removed; new elements become new members.
- **Tests**: new header; bodies untouched (they keep calling `p.click_submit_btn()`, which now clicks the repaired
  locator); tests of deleted cases are removed.
- Everything is checked (Module 3 checks) **before** anything is saved; a maintenance log is stored with every decision.
- The **execution approval (G3) is never carried over**: you review the repaired code and approve it again.

### 1.5 The optional model opinion
For one "Needs your choice" element, the model gets only that element's facts and its candidates' facts (as untrusted
data, ~250 tokens) and answers with a choice or "none" plus a reason. It is advice: nothing is chosen for you. Asking
again reuses the answer (0 tokens).

### 1.6 Talking points
- **Deterministic first**: the comparison is free and explainable, with evidence a human can check.
- **No silent changes**: uncertain matches, conflicts and renamed elements are always the tester's decision.
- **Intent is preserved by construction**: tests call the same page-object methods; only locators move.
- **Two gates**: G4 approves the repair, G3 approves the repaired code before it runs.

---

## Part 2: Setup (before switching to v2)

1. Practice site **v1**, assistant running, **Ctrl+F5**.
2. **Contact** scan: approved plan and **approved code** (Modules 2–3), and one run on v1 with all tests passing (Module 4).
3. **Login** scan (`http://127.0.0.1:8001/`): approved plan, then **Generate code from the approved plan** and
   **Approve execution** (Module 3, A5).
4. Now switch the site: terminal 2 **Ctrl+C**, then `python practice_site/serve.py v2`.

---

## Part 3: Test cases

### Group A: The old tests on the new site (0 tokens)
**What this is and why.** Shows the problem maintenance solves: the website changed, the old locators no longer work.

**Steps.** Past inspections → the **v1 contact** scan → **Run approved tests**.

**Expected.**
- [ ] The tests that click Submit (TC-1..TC-3) and Reset (TC-4) **FAIL** after ~10 s each with **An element was not
  found**: "The test waited for an element that did not appear on the page."
- [ ] Under it, an amber box **"The website has probably changed"**: revising will most likely not help (the model sees
  the old scan, where the element still exists), so rescan instead; button **↻ Go to maintenance and rescan**. "Revise
  the test" is folded below it: "The website did not change? Revise the test instead".
- [ ] **↻ Go to maintenance and rescan** opens Maintenance, with one box: "**Nothing to compare yet.** The tests were built on this scan. If the website changed, click "Rescan this page": Python compares the new scan with this one, you decide each change, and approve the repairs (G4)."

### Group B: Rescan and compare the contact page (0 tokens)
**What this is and why.** The core: a free, evidence-based comparison that flags the uncertain change.

**Steps.** Maintenance card → **Rescan this page**.

**Expected.**
- [ ] "Rescanning... a Chrome window will open and close by itself." then "Rescanned. The comparison is below."
  The page now shows the new scan (7 elements).
- [ ] Plan and code cards: read-only banners ("This plan was built on another scan ...").
- [ ] Summary: "Tests built on scan ... compared with this scan ...: 6 unchanged, 0 clean repair(s), 1 need your choice,
  1 removed, 3 new on the page."
- [ ] **el_4 "Submit"**, yellow **Needs your choice**, "used by TC-1, TC-2, TC-3", reason "Nothing with the same name,
  label or text is left; only elements of the same kind and type. Which one (if any) is it?"
  - [ ] a **before** picture of Submit, and two candidates, each with a **now** picture and an evidence table:
    `Use el_5 "Send message" → page.locator('[id="send-msg"]')` and `Use el_6 "Send copy to me" → page.locator('[id="send-copy"]')`;
    rows: id ✗ different, text ✗ different, tag ✓ same, type ✓ same.
  - [ ] option "None of these: the element is gone", and a button **Ask the model's opinion**.
- [ ] **el_5 "Reset"**, red **Removed**, "used by TC-4", "No element of the same kind and type is on the new page.",
  option "Accept: the element is gone".
- [ ] Folded: "6 unchanged element(s): ..." (Back to login, First name, Email address, Message, the heading, the status line).
- [ ] "New on the page ...: el_4 "Subscribe to the newsletter", el_5 "Send message", el_6 "Send copy to me"".
- [ ] **Apply approved repairs (G4)** is greyed out: "Decide 2 more change(s): el_4, el_5".

### Group C: The model's opinion (1 call)
**Steps.** Click **Ask the model's opinion** under Submit; then click it again.

**Expected.**
- [ ] "Model's opinion: ... (1 call(s), ~250 in / ~60 out tokens; you still decide)". Measured: **"none of them"**,
  reason: both candidates have different ids and texts, no clear match. An honest answer: the evidence really is equal.
- [ ] The second click: the same opinion, "(reused earlier answer, no tokens; you still decide)".

### Group D: Decide, apply (G4), approve (G3), rerun (0 tokens)
1. Under Submit choose **Use el_5 "Send message"**. Under Reset choose **Accept: the element is gone**.
   - [ ] "Every change is decided." and a box: "These cases need an element that will be gone. Delete them, or keep them
     and fix them later ...: ☑ delete TC-4". Leave it ticked.
2. Click **Apply approved repairs (G4)**.
   - [ ] "Repairs applied." and **Applied (gate G4).**
   - [ ] "Page object: 1 locator(s) repaired (submit_btn), 1 removed, 2 new member(s). The tests keep calling the same methods."
   - [ ] "Plan moved to this scan; deleted TC-4; case texts unchanged. Your plan approval was carried over."
   - [ ] "Affected tests: TC-1, TC-2, TC-3. Next: review the code below, approve execution (G3), then "Rerun changed tests"."
   - [ ] Page object diff: `self.submit_btn = page.locator('[id="send-msg"]')  # el_5 "Send message" button[submit], repaired by maintenance (was page.locator('[id="submit-btn"]'))`,
     `reset_btn` and `click_reset_btn` removed, `subscribe` and `send_copy` added with their methods.
   - [ ] Tests diff: only the header (new plan version and scan) and the TC-4 test removed.
3. Look at the **plan**.
   - [ ] **APPROVED**, three cases; their steps now say **"Click el_5"** (in the new scan el_5 is Send message; el_4 is
     the Subscribe box). Element ids under each case: "el_5 = Send message (button)".
4. **Code** card: badge **Execution not approved** (G3 is never carried over). Click **Approve execution**, then in Test
   runs **Rerun changed tests (TC-1, TC-2, TC-3)**.
   - [ ] All three **PASS** on v2.
   - [ ] Maintenance card now: "Nothing to compare yet. ...".

Measured: applied, plan approval carried, TC-1..TC-3 passed on v2.

### Group E: Keep a broken case instead (optional, 0 tokens)
**What this is and why.** The tester may want to keep TC-4 and rewrite it for the new page. Then nothing can run until
it is fixed and approved again.

To try it you need the tests back on the v1 scan: History card → **Restore points** → the state before maintenance
(Module 6), then rescan. Or try it on the **login** page if one of its elements is removed in your own variant.

1. Decide as in D1, but **untick** "delete TC-4", then **Apply**.
   - [ ] "Approve the plan again (a kept case lost an element)." and "Still to fix: TC-4."
   - [ ] Plan: **Not approved**; TC-4's step reads **"Click [removed: Reset]"**; Problem line: "Case 4 ("Reset form
     fields"): it still uses [removed: Reset], an element that is no longer on the page. Change the steps to the new
     page, or delete the case."
   - [ ] Code card: "The test plan is not approved right now (it was edited, or maintenance left a case that needs a
     fix). Fix and approve the plan first (gate G2); ..." and a Problem: "Test for TC-4 ...: ContactPage has no member
     'click_reset_btn'."
   - [ ] **Approve execution**: "Could not approve: The test plan is not approved (...). Fix and approve the plan first
     (gate G2), then update the code to it."
2. In the plan **Delete** TC-4, **Save edits**, **Approve test plan**; in the code card **Update code to the new plan**.
   - [ ] "Kept as reviewed: TC-1, TC-2, TC-3 | written by the model: none | tests of deleted cases removed (old
     numbers): TC-4" and "No model call was needed (0 tokens)."
3. **Approve execution**, run: TC-1..TC-3 **PASS**.

Measured: exactly these messages; the update needed 0 calls; the three tests passed on v2.

### Group F: The login page: clean repairs (0 tokens)
**What this is and why.** The easy case: ids changed but everything a person sees stayed the same, so Python repairs
with certainty, and still asks for approval.

**Steps.** Past inspections → the v1 **login** scan → Maintenance → **Rescan this page**.

**Expected.**
- [ ] "4 unchanged, 2 clean repair(s), 0 need your choice, 0 removed, 0 new on the page."
- [ ] **el_2 "Password"**, green **Clean repair**, "used by TC-2, TC-3": `Approve: use el_2 "Password" → page.locator('[id="pwd"]')`
  (preselected); evidence: id ✗ different, label ✓ same, name ✓ same, placeholder ✓ same, tag ✓, type ✓.
- [ ] **el_3 "Login"**, **Clean repair**: `page.locator('[id="signin-btn"]')`; evidence: text ✓ same, id ✗ different.
- [ ] Apply is enabled right away ("Every change is decided.").
- [ ] **Apply approved repairs (G4)** → "2 locator(s) repaired (login_btn, password), 0 removed, 0 new member(s)",
  "Your plan approval was carried over.", "Affected tests: TC-1, TC-2, TC-3". The page-object diff changes exactly
  those two lines; the tests diff changes only the header.
- [ ] **Approve execution**, **Rerun changed tests**: all **PASS** on v2.

### Group G: The same locator, a different element (optional, 0 tokens)
**What this is and why.** The hardest trap: the website keeps an id but gives it to a **different** element. The old
locator still "works", so a naive tool would call it unchanged and the tests would silently click the wrong button.

1. With the contact tests on the v2 scan (after D), open `practice_site/v2/contact.html` in an editor and **swap** the
   two ids: `id="send-msg"` ↔ `id="send-copy"` (so "Send copy to me" now has `send-msg`). Save.
2. Maintenance → **Rescan this page**.
   - [ ] **el_5 "Send message"** is **Needs your choice** (not unchanged): "The old locator still finds an element, but
     its text changed from "Send message" to "Send copy to me". Is it still the same element?"
   - [ ] The first candidate is the element the old locator finds ("Send copy to me", id ✓ same, text ✗ different), then
     the real "Send message" (text ✓ same, id ✗ different).
3. Do **not** apply. Undo the edit: `git checkout practice_site/v2/contact.html` (or swap back).

Measured on a copy of v2 where `submit-btn` was put on "Send copy to me": exactly this flag and candidate order.

### Group H: Edges (0 tokens)

| ID | Do | Expected |
|---|---|---|
| H1 | Maintenance on the scan the tests already belong to | "**Nothing to compare yet.** The tests were built on this scan. If the website changed, click "Rescan this page": Python compares the new scan with this one, you decide each change, and approve the repairs (G4)." |
| H2 | Switch the site back to **v1**, rescan the (repaired) login page | 2 clean repairs back to `password` / `login-btn`: the comparison works in both directions |
| H3 | Stop the practice site, **Rescan this page** | "Rescan failed: Inspection failed: nothing is answering at this address. Is the server running? [ERR_CONNECTION_REFUSED]" |
| H4 | A page with no plan yet | "There is no test plan for this page yet, so there is nothing to maintain." |

---

## Part 4: Issues found in this module

| # | Issue | Status |
|---|---|---|
| 1 | Element ids inside the case texts were not moved: after the repair TC-2 still said "Click el_4", which on the v2 scan is the Subscribe box | **Fixed**: ids in titles, steps and expected results move with the plan; a gone element reads `[removed: Reset]` (D3) |
| 2 | An element whose locator still matched but whose name changed completely was "unchanged", with only a note in a folded list | **Fixed**: "Needs your choice", with the element the old locator finds as first candidate (G) |
| 3 | A kept case that still used a removed element could be approved again | **Fixed**: Problem "it still uses [removed: ...]" (E1) |
| 4 | When maintenance left the plan unapproved, the code card and the run said "the approved plan changed, click Update code", which would also fail | **Fixed**: "The test plan is not approved ... Fix and approve the plan first (gate G2)" (E1) |

**Known limits (by design).** Words in the case texts are not rewritten ("Click the Submit button (el_5)" keeps the word
Submit): only ids move, which is why the approval can be carried. The execution approval is never carried. Elements
are compared by what the scan observed; a change that keeps every observed fact the same is not detectable.
