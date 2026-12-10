# Module 4: Execution, review, feedback and rerun

Brief, Phase 2: *"Run approved tests in an isolated environment and collect results, screenshots and videos. Let the
tester review failures and give feedback; revise the affected test and rerun it."*
Brief, quality rules: *"Never weaken or remove expected results to make a test pass. Keep real application failures
visible. Separate model response time from browser execution time."*

**How to read this file.** Every test says **what it is and why**, the **steps** and the **expected** result.

**What was measured.** Everything below was run for real on 2026-12-10: real browser runs against practice site v1,
the real model for revisions, on a copy of your storage (your own run history was not touched). Runs used slow motion
0 ms to measure quickly; with the default 300 ms per action your runs take a few seconds longer.

**Cost.** About 3–5 model calls (revisions only). Running tests, reading failures and recording bugs cost **0 tokens**.

---

## Part 1: How the module works (for the TA discussion)

### 1.1 The idea in three sentences
Only code the tester approved (gate G3) is run, in a **separate process** with a visible browser that may only reach the
inspected website. Every test leaves evidence (pass/fail, time, failure details, final screenshot, video), and **Python**
(no tokens) reads each failure and says what it most likely means. The tester decides: revise the test (the model
rewrites only that test, under the rule that the approved expected results can never change), or record a real
application bug (the test is kept, so the failure stays visible).

### 1.2 What happens when you click "Run approved tests"

```
runs.js ── POST /api/inspections/<scan>/runs   {cases: null = all, or ["TC-2"]}
   ▼ backend/run_api.py
   1. one run at a time; the code must be APPROVED (G3), on this scan, for the current plan, and pass its checks
   2. a new folder storage/runs/r<date-time>/ with EXACTLY the approved versions of the page object and the tests
      + run_config.json: allowed origin (the inspected site), viewport of the scan, slow motion, which tests
   ▼ backend/runner_client.py  → starts  runner/test_runner.py  as a SEPARATE PROCESS
   3. minimal environment (no API key), working folder = the run folder
   4. our own conftest.py (never the model's): every request to another site is BLOCKED and listed;
      a missing element fails after 10 s, not 30 s
   5. pytest + Playwright: visible browser, one video and one final screenshot per test
   6. results.json: outcome, duration, failure message, short traceback, video, screenshot, blocked requests
   ▼ run_api.py
   7. run.json saved (runs are never overwritten); Python's DIAGNOSIS added to every result (1.3)
```

Two times are kept apart: **browser/test execution time** (the run) and **model response time** (generation,
revision), as the brief asks.

### 1.3 Python reads every failure (no tokens)

| Label | When | What the tester can do |
|---|---|---|
| **Possible application bug** | the test checked the approved expected result, and the page showed something else | Mark as application bug / Change the expected result in the plan / Revise the test anyway |
| **Test problem** | the test itself broke (wrong method or argument, a check of something the case does not say, a locator matching several elements) | Revise this test |
| **An element was not found** | the test waited for an element that did not appear (often: the website changed) | rescan (maintenance, Module 5) or revise |
| **Website not reachable** | the browser could not open the page | start the website, run again (no revision offered) |

### 1.4 Revising a test: "the plan is the source"
- The model gets only: the approved case, the page object's members, the one test, the trimmed failure (marked as
  untrusted data) and the tester's feedback. It returns only that one function (~600 tokens).
- Python checks the answer with **all** Module 3 checks **plus the frozen-assertion rule**: a revision may not remove,
  weaken or change a check of the approved case, and may only check values written in the approved case.
- Only a revision that passes every check is saved, as a new version of the tests. That **cancels the execution
  approval**: you review it in the code card and approve again (G3) before it runs.
- If the tester's feedback asks for something the approved case does not allow ("make it pass", "also check X"), the
  attempt is **refused** and the test stays as approved. To check something new, change the plan (G2).
- **Rerun changed tests** runs only tests whose approved code changed since the last run (or that use a page-object
  locator that changed).

### 1.5 Recording an application bug
"Mark as application bug" stores the case, the expected and actual result, your note, the screenshot and the video
with the run, and changes **no code**. The bug list at the top of the Test runs card keeps all of them visible; a later
run that fails the same way says "Already recorded as an application bug in run ...".

### 1.6 Talking points
- **Isolation**: separate process, no API key inside, only the approved site reachable, only approved versions run.
- **Evidence for every test**, pass or fail: time, screenshot, video, the exact versions that ran.
- **Facts first, human decides**: Python's diagnosis is free and explains; the tester chooses bug vs. test problem.
- **Real failures stay visible**: a test can never be "fixed" by changing what the approved case expects.

---

## Part 2: Setup

1. Practice site v1 (`python practice_site/serve.py v1`), assistant running, **Ctrl+F5**.
2. Past inspections → the **contact** scan, with the approved plan (TC-1 valid, TC-2 empty form "All fields are
   required.", TC-3 invalid email `john@`, TC-4 Reset) and **approved** code (Module 3). Scroll to **Test runs**.

---

## Part 3: Test cases

### Group A: Running (0 tokens)

#### A1. Run every approved test
**What this is and why.** The main path: exactly the approved versions run, with evidence for each test.

**Steps.** Click **Run approved tests**.

**Expected.**
- [ ] Dialog "Run all approved tests now? A browser window will open and the tests will run in it." → OK.
- [ ] "Running... watch the browser window. Each test is recorded." A Chrome window opens and you can follow each test.
- [ ] "Finished: 4 passed, 0 failed."
- [ ] Header "Run r2026...: finished | 4 passed, 0 failed, 0 errors | pages/contact_page.py v1, tests/test_contact_page.py v1 | plan v3".
- [ ] "Browser/test execution time: ... s (separate from model response time; slow motion 300 ms per action)".
- [ ] Table: one row per case TC-1..TC-4, green **PASSED**, a time, a final screenshot (click: full size) and a video that plays.
- [ ] No "Blocked ... request(s)" line (the practice site loads nothing from other sites).

Measured (slow motion 0): 4 passed in 3.5 s; every test had a video and a screenshot.

#### A2. Run only one test
**Steps.** In TC-2's row click **Run only this test**.

**Expected.** Dialog "Run only TC-2 now? ..." → one test runs; the header says "(only TC-2)"; **Earlier runs...**
lists the run with "| only TC-2".

#### A3. Earlier runs
**Steps.** Open **Earlier runs...** and pick the first run.

**Expected.** Its results, screenshots and videos are shown again; nothing is re-run. Runs are never overwritten.

#### A4. Nothing runs without approval
**Steps.** In the code card change a comment in the tests, **Save edits** (approval gone). Click **Run approved tests**.

**Expected.** "Could not run: Approve execution first (gate G3). Only approved code is run." Undo the edit (or approve it) afterwards.

### Group B: A test problem → revise → rerun (1 call)
**What this is and why.** The normal feedback loop: a test is wrong, the model fixes only that test, the human reviews
and approves, and only that test reruns.

1. In the **code card**, tests, TC-2: add a line `    p.fill_first_name()` (no value) before `p.click_submit_btn()`.
   **Save edits**, **Approve execution** (the checks allow it: nothing approved was removed).
   - [ ] The Test runs card shows **Rerun changed tests (TC-2)**.
2. Click **Rerun changed tests (TC-2)**.
   - [ ] TC-2 **FAILED**, label **Test problem**: "The test itself failed (for example a wrong method or argument). Revise
     the test." Failure details: `TypeError: ContactPage.fill_first_name() missing 1 required positional argument: 'value'`.
   - [ ] It has its own screenshot and video.
3. Click **Revise this test** (feedback box empty is fine).
   - [ ] "Asking the model to revise TC-2 only, then checking it (the approved expected results are frozen)..."
   - [ ] "Revised TC-2 saved as vN. Review it in the code section and approve execution, then click "Rerun changed tests"."
   - [ ] Revision box: attempts and tokens, and a diff with only `-    p.fill_first_name()`.
   - [ ] Code card: tests **vN (written by the model)**, badge **Execution not approved**.
4. **Approve execution**, then **Rerun changed tests (TC-2)**.
   - [ ] TC-2 **PASSED**. The row of the earlier failure shows "Feedback at ... -> revised test saved as vN".

Measured: 1 call, 590 in / 70 out; the diff removed exactly the wrong line; the rerun passed.

### Group C: Feedback that asks for too much (1–2 calls)
**What this is and why.** The model must follow the tester, but never against the approved case. Feedback that would
add or change an expected value is refused, so the plan stays the only source of what is checked.

1. TC-1 (passed): open **Give feedback on this test**, write `Also check that the heading says Contact us.`, click
   **Revise this test**.
   - [ ] "Your feedback asked for something the approved case does not allow (see the refused attempt below). The test
     stays as approved. To check something new or different, change the case in the test plan first (gate G2)."
   - [ ] Revision box: attempt 1 with a problem like "to_have_text("Contact us") checks a value that is not written in
     the approved case. Expected values come only from the approved case.", then "The refused attempt is listed above
     with its problems. The model's final answer is the approved test, unchanged:".
   - [ ] The row says "-> refused: it would change what the approved case checks, so the test stays as approved".
   - [ ] Code card: **no** new version, the approval stays.
2. TC-1: click **Revise this test** with an **empty** feedback box.
   - [ ] "Write what should change in this test first." (a passing test is only revised on request)

Measured: 2 calls, 1425 in / 253 out; refused, nothing saved.

### Group D: The website may be wrong (1 call)
**What this is and why.** The heart of "keep real application failures visible": the test checks the approved result,
the page shows something else, and the tester decides. Recording a bug changes no code.

1. In the **plan**, TC-2 expected: `"All fields are required."` → `"Please fill in every field."`. **Save edits**,
   **Approve test plan**. In the code card click **Update code to the new plan (only changed cases)**, then
   **Approve execution**. Click **Rerun changed tests (TC-2)**.
   - [ ] TC-2 **FAILED** after ~5 s (the check waits for the text), label **Possible application bug**: "The approved
     case expects "Please fill in every field.", but the page showed "All fields are required.". The test checked the
     approved behavior, so the website may be wrong. You decide: ..."
   - [ ] Buttons: **Mark as application bug**, **Change the expected result in the plan**, **Revise the test anyway**.
2. Write `Make it pass: check the text the page really shows.` and click **Revise the test anyway**.
   - [ ] Refused, like C1: the attempt used "All fields are required.", which is not in the approved case. Nothing saved.
3. Write the note `Message differs from the spec`, click **Mark as application bug**.
   - [ ] Dialog "Record TC-2 as a real application bug? The test stays unchanged, so it keeps failing until the website is fixed." → OK.
   - [ ] "TC-2 recorded as an application bug, with its expected and actual result, screenshot and video."
   - [ ] At the top of the card: **Application bugs recorded (1)**; open it: "TC-2: expected "Please fill in every
     field.", the page showed "All fields are required."", the time, the run, your note, links **screenshot** and **video**.
   - [ ] Code card: no new version.
4. Click **Run only this test** on TC-2 again.
   - [ ] It fails the same way and says "Already recorded as an application bug in run r... (Message differs from the
     spec): the website still behaves the same way."
5. Now say the plan was wrong: **Change the expected result in the plan** (it scrolls to the plan), put
   `"All fields are required."` back, save, approve, **Update code to the new plan**, **Approve execution**,
   **Rerun changed tests**.
   - [ ] TC-2 **PASSED**. The bug stays in the list as history of what was recorded.

Measured: update 1 call (518 in / 71 out); the refused cheat 2 calls (1544 in / 141 out); the repeated run showed the
"already recorded" line; the bug list had the bug with its video and screenshot.

### Group E: Isolation and evidence (0 tokens)

| ID | Do | Expected |
|---|---|---|
| E1 | Stop the practice site (Ctrl+C in terminal 2), **Run approved tests** | every test **FAILED**, label **Website not reachable**: "The browser could not open the page. Check that the website is running, then run again." Details: `net::ERR_CONNECTION_REFUSED`. No revise button. Start the site again. |
| E2 | (optional, costs the plan and code calls) a real site that loads files from other sites, e.g. `https://practicetestautomation.com/practice-test-login/`: inspect, plan, code, approve, run | the line "Blocked N request(s) to other sites (only the inspected site is allowed): https://static.cloudflareinsights.com/..., https://fonts.googleapis.com/..." and the tests still run (measured: 6 blocked, test passed) |
| E3 | Right-click a video → open in a new tab; change the end of the address to `run.json` | the video plays; `run.json` gives "No such media file" (only videos and screenshots of that run are served) |
| E4 | Click **Run approved tests** in two tabs at once | the second: "Could not run: Another test run is in progress" |

---

## Part 4: Issues found in this module

| # | Issue | Status |
|---|---|---|
| 1 | A refused revision (feedback asking for a change the case does not allow) showed "Best attempt (rejected)" with the *unchanged* test and no reason | **Fixed**: says the feedback was refused and why, shows the refused attempt's problems; the row says "refused" (C1, D2) |
| 2 | A recorded application bug was only visible in its own run row; later identical failures did not mention it | **Fixed**: "Application bugs recorded (N)" with evidence; "Already recorded as an application bug in run ..." (D3, D4) |
| 3 | An empty result read `the page showed ""` | **Fixed**: "the page showed nothing there" / actual "(nothing)" |
| 4 | Only all tests or the changed tests could be run from the page | **Fixed**: **Run only this test** in every row (A2) |

**Known limits (by design).** The bug list is a record of what was marked; it does not close a bug by itself when the
plan or website changes (the later passing run shows that). A run waits up to 10 s for a missing element and 5 s for a
check, so failing runs take longer than passing ones.
