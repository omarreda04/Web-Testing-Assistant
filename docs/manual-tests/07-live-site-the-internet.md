# Live site: vague vs. good requirements (The Internet, login page)

**What this is and why.** The whole normal workflow (Inspect → Plan G2 → Code G3 → Run → Review) on a real public
practice site, done twice: once with **vague** requirements and once with **good** ones. The point is to see what
the human-in-the-loop parts do when the assistant does *not* know the answers, and how much better everything gets
when the tester gives exact requirements.

**Site.** https://the-internet.herokuapp.com/login ("The Internet" by Dave Haeffner, made for test-automation practice).

**Why it is a hard page for the assistant** (everything below was checked live on 2026-12-11):
1. **The messages are not on the page when it is scanned.** The message box `out_0` (`#flash-messages`) is empty at
   scan time; the texts only appear after a submit. The model cannot "observe" them: it has to ask or guess.
2. **The messages are not what a person would guess.** An empty username does not say "required", it says
   "Your username is invalid!". A right username with an empty password says "Your password is invalid!".
3. **The message box also contains a "×" close button.** Its full text is `Your username is invalid!` + newline + `×`.
   An exact check (`to_have_text("Your username is invalid!")`) **fails**; a "contains" check passes.
4. **Success is on another page.** A valid login goes to `/secure`; the scan only knows the login page.
5. **Case and spaces matter.** `TomSmith` or ` tomsmith` (leading space) is rejected.
6. **The page text gives away the valid login** ("Enter tomsmith for the username and SuperSecretPassword! for the
   password"), so that part *can* be observed. Only the error behaviour is unknown.
7. **A third-party request is blocked during runs** (`log.optimizely.com`): the runner only allows the approved site.
   The page works without it.

**Cost.** Two plan generations, two code generations and maybe a few revisions: roughly 10 model calls in total.

---

## Part 1: The ground truth (what the site really does)

Use this table to judge every expected result the assistant writes. It is the oracle, not the model.

| # | Username | Password | Page after submit | Message box `out_0` shows (contains) |
|---|---|---|---|---|
| G1 | `tomsmith` | `SuperSecretPassword!` | `https://the-internet.herokuapp.com/secure` | `You logged into a secure area!` |
| G2 | *(empty)* | *(empty)* | stays on `/login` | `Your username is invalid!` |
| G3 | `tomsmith` | *(empty)* | stays on `/login` | `Your password is invalid!` |
| G4 | `tomsmith` | `wrong` | stays on `/login` | `Your password is invalid!` |
| G5 | `TomSmith` | `SuperSecretPassword!` | stays on `/login` | `Your username is invalid!` |
| G6 | `tomsmith` | `supersecretpassword!` | stays on `/login` | `Your password is invalid!` |
| G7 | after G1, click **Logout** | | back on `/login` | `You logged out of the secure area!` |

Every message is followed by a newline and a "×" in the same box.

## Part 2: Setup

1. Start the assistant: `python -m uvicorn backend.main:app --reload --reload-dir backend`, open http://127.0.0.1:8000.
   No practice site is needed.
2. Workspace → **Inspect a page** → `https://the-internet.herokuapp.com/login` → Inspect.

**Expected.**
- [ ] A Chrome window opens and closes; the page "The Internet" with **8 elements and 2 outputs**:
  - `el_0` Skip to content, `el_1` The Internet: home, `el_2` Fork me on GitHub (no unique locator), `el_3` Username
    (`[id="username"]`), `el_4` Password (`[id="password"]`), `el_5` Login button, `el_6` Elemental Selenium,
    `el_7` Sauce Labs.
  - `out_0` the message box (`[id="flash-messages"]`, **empty**), `out_1` the heading "Login Page".
- [ ] `el_2` "Fork me on GitHub" is marked as having no unique locator (a case must not use it: Python refuses it).

Both runs below use the **same scan**. Before Run B, start a fresh plan (generate a new one with the new requirements;
the old plan stays in History).

---

## Part 3: Run A: vague requirements

### A1. Inspect: goal and elements
**Steps.** Goal: `Test the login.` Select `el_3` Username, `el_4` Password, `el_5` Login, `out_0`. Save.

### A2. Plan
**Steps.** Plan → Requirements:

```
Users should be able to log in with valid credentials. Wrong or missing credentials should show an error.
```

Click **Generate test plan**.

**Expected (Python guarantees these):**
- [ ] At most **3 questions** for you. They should be about what you did not say, e.g. the exact error texts, or
  what a successful login shows. (Which questions exactly is up to the model.)
- [ ] A valid-login case may be **basis observed** (the credentials are written on the page).
- [ ] Every error case is **basis assumption** (the texts were never on the page), so each one gets an amber
  **Check: expected result is an assumption. Please confirm it.**
- [ ] Error cases that say "an error message" without quoting it get an amber **Check: … mentions a message but does
  not quote its exact text**.
- [ ] If the model writes something like "redirects or shows a welcome message": an amber **Check: … gives examples or
  alternatives ("or") …**.
- [ ] If the model claims a quoted error text is "observed": a red **Problem: basis is "observed", but "…" does not
  appear anywhere on the scanned page**, and self-correction sends it back (see the trail).
- [ ] The question counter says **0 of N answered**.

**What to watch (the model decides, so write down what happens):**
- Does it **guess** error texts (e.g. "Invalid username or password")? Compare them with Part 1: they will be wrong.
- Does it invent a "required" message for empty fields? (The real site says "invalid".)

### A3. Approve with open questions (on purpose)
**Steps.** Do not answer. Click **Approve test plan**.

**Expected.**
- [ ] A warning dialog: **"Approve with open questions?"** listing the unanswered questions. Click **Approve anyway**.
  (This is the run where the plan rests on guesses.)

### A4. Code
**Steps.** Code → **Generate code from the approved plan**.

**Expected.**
- [ ] The page object is written by Python with `username`, `password`, `login_btn` (or similar) and `flash_messages`
  members, each with the locator from the scan.
- [ ] Python's checks: green "Passed" rows, or amber Checks. A guessed text is still "in the approved case", so Python
  accepts it: **the checks protect the plan, not the truth**. That is why the plan review matters.
- [ ] **Approve execution (G3)**.

### A5. Run and review
**Steps.** Run → **Run approved tests**.

**Expected.**
- [ ] The valid-login test probably **passes** (credentials were on the page) if it only checks the URL `/secure`.
- [ ] Tests with guessed texts **fail** with **Possible application bug**. The review shows expected (the guess) vs
  actual (e.g. `Your username is invalid!\n×`). This is the key moment: the *site* is right, the *plan* was a guess.
- [ ] Even a test that guessed the right words but used an exact check fails, because of the "×".
- [ ] A line "Blocked N request(s) to other sites (only the inspected site is allowed): …log.optimizely.com…"
  (the runner blocks other sites; the tests are not affected).

**What the tester should do here (try one):**
- **Change the expected result in the plan** → put the real text from the "actual" column, save, approve (G2),
  **Update code to the new plan**, approve (G3), rerun.
- Do **not** click "Mark as application bug": the website is fine; the plan was wrong.

### A6. Record Run A
| Measure | Run A |
|---|---|
| Questions asked | |
| Amber checks on the plan | |
| Red problems on the plan (before self-correction) | |
| Cases with basis assumption | |
| Model calls / tokens (History → model usage) | |
| Tests passed / failed on the first run | |
| Failures caused by a guessed text | |

---

## Part 4: Run B: good requirements

### B1. Inspect: goal and elements
**Steps.** Same scan. Goal: `Check the login rules and every message the login page shows.` Same elements
(`el_3`, `el_4`, `el_5`, `out_0`). Save.

### B2. Plan
**Steps.** Plan → Requirements (copy exactly):

```
Login page: https://the-internet.herokuapp.com/login. Valid user: username tomsmith, password SuperSecretPassword!
(both case-sensitive, no spaces are trimmed). After submit, the message box (out_0) contains one message followed by
a "×" close button, so check that it CONTAINS the message text.
R1 Valid login: tomsmith / SuperSecretPassword! -> the browser goes to /secure and the message box contains
   "You logged into a secure area!"
R2 Both fields empty -> stays on /login and the message box contains "Your username is invalid!"
R3 Username tomsmith, empty password -> the message box contains "Your password is invalid!"
R4 Username tomsmith, password wrong -> the message box contains "Your password is invalid!"
R5 Username TomSmith (wrong case), password SuperSecretPassword! -> the message box contains
   "Your username is invalid!"
R6 Username tomsmith, password supersecretpassword! (wrong case) -> the message box contains
   "Your password is invalid!"
```

Click **Generate test plan** (a new plan; if a plan from Run A exists, generating replaces it as a new version).

**Expected.**
- [ ] **0 questions** (everything is answered by the requirements), or at most one about something truly open.
- [ ] About **6 cases**, one per requirement, each **basis requirement**.
- [ ] Each expected result quotes the exact message, e.g. `The message box (out_0) contains "Your password is invalid!"`.
- [ ] **No amber "assumption", "does not quote" or "or" checks** on the plan. (Compare with A2.)
- [ ] No red problems after self-correction.

### B3. Approve the plan (G2)
- [ ] **Approve test plan**: no "open questions" dialog.

### B4. Code (G3)
**Steps.** **Generate code from the approved plan**.

**Expected.**
- [ ] Message checks use `to_contain_text("…")` with the exact texts from R1–R6 (the case says "contains").
  If the model uses `to_have_text` anyway, those tests will fail in B5: see "If it fails" below.
- [ ] The valid-login test checks the URL with `expect(page).to_have_url(re.compile(...secure...))` and the message.
- [ ] Python's checks: **Passed**. **Approve execution**.

### B5. Run
**Expected.**
- [ ] **All tests pass** (about 6/6), each with a video.
- [ ] R1's video shows the move to the Secure Area page.

**If it fails** (the model used an exact `to_have_text` and the "×" breaks it):
- [ ] The review shows **Possible application bug**, actual `You logged into a secure area!\n×`.
- [ ] Use **Revise the test anyway** with the feedback: `The message box also contains a × close button. Check that
  it contains the text (to_contain_text), as the case says.` → the revised test is saved as a new version; approve
  (G3) and rerun only that test: it passes. This shows the revise loop fixing a *test* problem, not a site problem.

### B6. Record Run B and compare
| Measure | Run A (vague) | Run B (good) |
|---|---|---|
| Questions asked | | |
| Amber checks on the plan | | |
| Red problems on the plan (before self-correction) | | |
| Cases with basis assumption | | |
| Model calls / tokens | | |
| Tests passed / failed on the first run | | |
| Failures caused by a guessed text | | |

**Expected conclusion.** Run A: questions, assumptions and amber checks, then failures that are *plan* mistakes, not
site bugs, which the review exposes with expected vs actual. Run B: no guesses, exact texts, all tests pass. The
assistant never invents certainty: what it cannot see on the page it asks about, flags, or lets the run disprove.

---

## Part 5: Extra things to try (optional)

| # | Do | Expected |
|---|---|---|
| X1 | Run A: answer the questions with the real texts from Part 1, then **Regenerate with my answers** | each answered question turns green **✓ Answered**; the cases now quote real texts; the assumption checks disappear |
| X2 | Run B: in the plan, change R3's text to `"Password is required"`, save, approve, update code, run | that test fails as **Possible application bug**; this time the plan is wrong on purpose. Restore the right text from History |
| X3 | Add a case that uses `el_2` (Fork me on GitHub) | red **Problem**: el_2 had no unique locator in the scan, so a test cannot find it |
| X4 | Plan R7: "Logout from the secure area shows "You logged out of the secure area!"" | the scan has no Logout element (it is on `/secure`): watch whether the model refuses, asks, or the code checks fail. A limit of one-page scans |
