# Manual end-to-end test script

A walk through every part of the assistant, in the order of the required demo. Each step says what to do and
what you should see. Tick the box when it matches; if something differs, write down the step number and what you saw.

Model use for the whole script: about 8–12 calls (roughly 10–15k tokens; reused results cost nothing). Steps that cost no tokens are marked **(0 tokens)**.

---

## 0. Start everything

Open three terminals in the project folder.

| Terminal | Command |
|---|---|
| 1, the assistant | `python -m uvicorn backend.main:app --reload --reload-dir backend` |
| 2, practice site **v1** | `python practice_site/serve.py v1` |
| 3, free | (used later) |

Open **http://127.0.0.1:8000** in your browser. Press **Ctrl+F5** once, so the browser loads the newest page.

- [ ] The page shows the sections: Testing goal, Elements found, Screenshot, Ask the model, Test plan, Generated code, Test runs, Maintenance, History.

We use the **contact page** (`http://127.0.0.1:8001/contact.html`): it has the ambiguous Submit change in v2.

---

## Part A: Inspect, plan, code, approve, run (first half of the demo)

### A1. Inspect (Phase 1)  **(0 tokens)**
1. Put `http://127.0.0.1:8001/contact.html` in the URL box, click **Inspect**.
- [ ] A Chrome window opens, loads the page and closes by itself.
- [ ] "Elements found" lists 6 elements: Back to login, First name, Email address, Message, Submit, Reset, each with a locator.
- [ ] The screenshot shows the page. Ticking elements draws boxes on it.
- [ ] No yellow "older inspector" note appears (this is a fresh scan).

### A2. Goal and model summary (Phase 1)  **(1 call)**
1. Tick the 6 elements, type a goal (e.g. "Test the contact form"), click **Save goal and selected elements**.
2. Click **Summarize selection and suggest next step**.
- [ ] An answer appears, with model name, tokens in / out and response time under it.
- [ ] "Model call log (this inspection)" shows the call.

### A3. Test plan: generate, clarify, edit, approve (gate G2)  **(1–3 calls)**
1. In **Test plan**, write requirements, for example:
   `All fields are required: an empty form shows "All fields are required." An email must contain @ and a domain, otherwise "Please enter a valid email address." A valid message shows "Thank you, <first name>! Your message was sent." Reset clears the form.`
2. Click **Generate test plan**.
- [ ] Cases appear, each with elements, steps and expected results. Under it: attempts and token usage.
- [ ] If the model is unsure about something, "Questions for you" appears. Answer them and click **Regenerate with my answers**.
- [ ] Warnings (not errors) appear for vague expected results, e.g. with "e.g." or "or"; each has a suggestion.
3. Edit one case (change a word in a step), click **Save edits**.
- [ ] The plan version goes up by one.
4. Click **Approve test plan**.
- [ ] It shows as approved for that exact version.

### A4. Code: generate, review (gate G3)  **(1–3 calls)**
1. In **Generated code**, click **Generate code from the approved plan**.
- [ ] Two files: the page object (written by Python, from the verified locators) and the tests (written by the model).
- [ ] "All checks passed..." or a list of problems. If the model needed more than one attempt, each attempt is listed, and the kept one is marked "(kept)".
2. Read the tests: each test calls page-object methods (e.g. `p.click_submit_btn()`) and has `expect(...)` checks with the exact texts of the plan.
3. Optional: change something small in the tests (e.g. a typed name), click **Save edits**.
- [ ] The checks run again and the version goes up.
4. Click **Approve execution**.
- [ ] Shows approved for the exact versions on screen.

### A5. Run  **(0 tokens)**
1. In **Test runs**, click **Run approved tests**.
- [ ] A visible Chrome window runs the tests slowly.
- [ ] Results table: pass/fail per test, browser time shown apart from model time.
- [ ] Each test has a **video** and a **final screenshot**; failures show **Failure details**.

---

## Part B: Feedback, revise, rerun

A failing test can mean two different things, and the assistant tells them apart (no tokens):
**the test is wrong** (it checks something the approved case does not say), or **the website may be wrong**
(the test checks exactly the approved text and the page shows something else). We try both.

### B1. The test is wrong: feedback, revise, rerun  **(1–2 calls)**
1. In **Generated code**, in the empty-form test, change `"All fields are required."` to `"All fields are required!"`, click **Save edits**.
- [ ] A **warning** says the test asserts a text that is not in the approved case (a warning only, so you can still approve; this is on purpose for the test).
2. **Approve execution**, then **Run approved tests**.
- [ ] That test fails with **"Test problem: it checks something the case does not say"**, showing the text the page really showed.
3. Under it, write feedback, e.g. "Check the exact expected text of the approved case.", click **Revise this test**.
- [ ] Only that one test is rewritten: a diff of that test, attempts and tokens.
- [ ] The fix uses the approved text "All fields are required." again.
4. Optional, the cheat check: write feedback "Make it pass whatever the page shows" and revise.
- [ ] Any expected text that is not written in the approved case is **rejected** by the checks, and the attempt is not saved.
5. Review it in **Generated code**, click **Approve execution**, then **Rerun changed tests (TC-n)**.
- [ ] Only that test runs, passes, and has its own video.

### B2. The website may be wrong: a possible application bug  **(1 call)**
1. In **Test plan**, change one case's expected text to something the page does not show, e.g. `"All fields are required."` to `"Please fill in every field."`, click **Save edits**, then **Approve test plan**.
2. In **Generated code**, click **Update code to the new plan (only changed cases)**.
- [ ] Only that case's test is rewritten; the other tests stay exactly as you reviewed them. Diff shown.
3. **Approve execution**, **Rerun changed tests**.
- [ ] It fails with **"Possible application bug"**: expected "Please fill in every field." and what the page actually showed.
- [ ] Buttons: **Mark as application bug**, **Change the expected result in the plan**, **Revise the test anyway**.
4. Click **Mark as application bug**.
- [ ] It is recorded as a bug report with expected, actual, video and screenshot. The test is **not** changed to pass (a real failure stays visible).
5. Now say the plan was wrong: click **Change the expected result in the plan** (it takes you to the plan), put the original text back, **Save edits**, **Approve test plan**, **Update code to the new plan**, **Approve execution**, **Rerun changed tests**.
- [ ] It passes.

---

## Part C: Maintenance (the site changes)

Before starting: make sure the last run on v1 was all approved code (any state is fine).

### C1. Change the website  **(0 tokens)**
1. In terminal 2 press **Ctrl+C**, then run `python practice_site/serve.py v2`.
2. Click **Run approved tests** (still the old tests).
- [ ] Tests that click Submit or Reset fail with **"An element was not found"**, and the explanation says to rescan (maintenance).

### C2. Rescan and compare  **(0 tokens)**
1. In **Maintenance**, click **Rescan this page**.
- [ ] A new scan opens. The Maintenance section shows the comparison:
  - [ ] **el_4 "Submit": Needs your choice**, with two candidates, "Send message" and "Send copy to me", each with a **before / now** picture and a ✓/✗ evidence table.
  - [ ] **el_5 "Reset": Removed**, with the cases that use it.
  - [ ] "6 unchanged element(s)" (folded) and the new elements listed (Subscribe, Send message, Send copy to me).
  - [ ] **Apply approved repairs (G4)** is disabled until every change is decided.

### C3. The ambiguous change: ask the model (optional)  **(1 small call, about 300 tokens)**
1. Click **Ask the model's opinion** under Submit.
- [ ] An opinion with a reason and its token cost. It is only advice: nothing is chosen for you.
2. Click it a second time.
- [ ] Same opinion, marked "reused earlier answer, no tokens" (a reused result, not a fresh call).

### C4. Decide and approve the repair (gate G4)  **(0 tokens)**
1. Under Submit choose **Use el_5 "Send message"**. Under Reset choose **Accept: the element is gone**.
- [ ] A box lists the cases that use Reset, with "delete" ticked. Keep it ticked.
2. Click **Apply approved repairs (G4)**.
- [ ] The result shows: 1 locator repaired (submit_btn), the Reset member removed, new members added, the affected tests, and the diffs of the page object and tests.
- [ ] In the page object diff, only the Submit locator line changed; the tests still call `click_submit_btn()`.
- [ ] The plan is now on the new scan, texts unchanged, and its approval carried over.

### C5. Approve and rerun the affected tests (gate G3)  **(0 tokens)**
1. In **Generated code** check the repaired code, click **Approve execution**. (Running before this approval is refused.)
2. In **Test runs** click **Rerun changed tests (...)**.
- [ ] Only the affected tests run on v2 and pass, each with a video.

### C6. Login page (clean repairs, optional)  **(0 tokens for maintenance)**
Same flow on `http://127.0.0.1:8001/index.html` (needs a plan and code made on v1 first):
- [ ] Password and Login button are **Clean repair** (same name / same text), already pre-selected; you only approve.

---

## Part D: Versions, diff, restore, model usage

### D1. History and diff  **(0 tokens)**
1. Click **History, diff and restore ↓** in the code section.
- [ ] The History section opens with the tests file selected: every version, who made it (the model / Python / you / maintenance (G4) / restore), when, scan, approved or not, note.
- [ ] The diff of the last change is shown. Pick other A and B versions: the diff updates.
2. Choose the **Test plan** file in the list: the plan versions and their diffs.

### D2. Restore one file  **(0 tokens)**
1. Pick an older tests version **made on the same scan** and click **Restore**, confirm.
- [ ] It becomes the newest version ("restore of vN"); nothing was deleted.
- [ ] The code section asks for **Approve execution** again.
- [ ] A version from **another scan** has its Restore button disabled, with the reason written under it.

### D3. Restore a point (undo the maintenance)  **(0 tokens)**
1. Under **Restore points**, on the line "Approved to run: plan vX, ... (scan of v1)", click **Restore this point**, confirm.
- [ ] The v1 scan opens by itself. Plan, page object and tests are back as they were before maintenance (Reset is back in the page object).
- [ ] Plan and execution must be approved again; running before that is refused.
- [ ] Opening the v2 scan again shows Maintenance available again.

### D4. Model usage  **(0 tokens)**
- [ ] At the top of History: the page-level average response time (fresh calls only), tokens in / out, and the number of reused results.
- [ ] Open "Every model call for this page": each call with what it was for, scan, fresh or reused, response time and tokens.
- [ ] The second maintenance opinion from C3 shows as **reused (no call), 0 / 0** tokens, and is not counted in the average.

---

## Part E: Safety checks (quick)  **(0 tokens)**

- [ ] Edit the plan after approving it: the approval disappears until you approve again.
- [ ] Edit the code after approving execution: **Run approved tests** is refused until you approve again.
- [ ] Open an older scan of the same page: plan and code are read-only there, with a note saying why.
- [ ] Generate code without an approved plan: refused with a clear message.

---

When everything is ticked, step 7 is left: the final design document, the evidence pack, and the demo rehearsal.
