# Module 6: History, versions, restore and model usage

Brief, Phase 2: *"Version every generated and edited artifact, show what changed, allow going back, and report model
usage: tokens per call (provider counts, estimates labelled), response time separate from browser time, reused results
apart from fresh calls, and a session-level or page-level average response time."*

**How to read this file.** Every test says **what it is and why**, the **steps** and the **expected** result.

**What was measured.** Everything below was run for real on 2026-12-10, on a copy of your storage (your contact page:
plan v1–v3, approved code), including undoing a real maintenance to the v2 site.

**Cost.** 0 tokens. Nothing in this module calls the model.

---

## Part 1: How the module works (for the TA discussion)

### 1.1 Where everything is kept
One SQLite file, `storage/assistant.db`, table `versions`. Each row is one version of one file of one page:

| Column | Meaning |
|---|---|
| `suite_id` | the page (one per URL, e.g. `127-0-0-1-8001-contact-html`) |
| `name` | `test_plan.json`, `pages/contact_page.py`, `tests/test_contact_page.py`; also the approval records (`plan_approval.json`, `code_approval.json`) and `code_meta.json` (which plan and scan the code belongs to) |
| `version` | 1, 2, 3 … per file |
| `content` | the full text of that version |
| `source` | who made it: `model`, `python`, `user`, `repair` (maintenance G4), `restore` |
| `note` | e.g. "Edited by the tester", "Restored from v1" |
| `inspection_id` | the scan it was made on |
| `restored_from` | for a restore: which version it copies |

**Rules:**
- **Nothing is ever overwritten or deleted.** Every change is a new row.
- **Identical content is not saved again.** Saving, approving or restoring something that is already current adds no row.
- **Approvals are records too.** An approval names exact version numbers. A restore always creates a **new** version
  number, so approvals are never restored: you review and approve again (G2 for the plan, G3 for the code).

### 1.2 What the History card shows
- **Versions** of the plan, page object and tests: who made each one, when, on which scan, whether it was approved, the note.
- **Compare (diff)** any two versions: pick A and B.
- **Restore** one file: it is saved again as a new version.
- **Restore points**: every state you approved. "Approved to run" points bring back plan + page object + tests together,
  on the scan they were made on; "Plan approved" points bring back the plan.
- **Model usage** for the page (all its scans).

### 1.3 Why one file cannot go back to another scan
Element ids mean different things on different scans: on v1 `el_4` is **Submit**, on v2 it is the **Subscribe** checkbox.
A v1 page object on top of a v2 plan would point the tests at the wrong elements. So:
- **One file** can only go back to a version made on the **same scan** as the current files.
- To go back across scans (e.g. **undo a maintenance**), restore a **point**: all files move back together, pinned to
  their own scan, and that scan is opened.

### 1.4 How "current state" is decided
A point is the **current state** when the plan (and, for an execution point, the page object and tests) have the
**same content** now as when you approved it. Content, not version numbers: after a restore the content is the same but
the numbers are new. The header comment of the tests (it names a plan version) is ignored in this comparison.

If a restored plan has exactly the cases the code was made from, the code simply **follows** it: only the tests' header
line changes, so the code is not marked outdated for nothing.

### 1.5 Model usage
- Every model call is logged per scan (`storage/model_calls/<scan>.jsonl`): purpose, model, tokens in/out, response
  time, token source.
- **Tokens:** `provider` = counted by Gemini; `estimate` = our estimate (4 characters ≈ 1 token), labelled as such.
- **Response time** = model time only (measured around the HTTP call), never browser time.
- **Reused** results (an identical request answered from the cache) cost 0 tokens, 0 time, and are **not** in the average.
- **Failed** calls (provider busy, rate limit, timeout, network error) are logged with their time and the reason. They
  brought no answer and no tokens, so they are **not** in the average either; their time is shown separately.
- The **page-level** average covers every scan of the same page (v1 and v2 scans of one URL are one page).

### 1.6 Talking points
- **Traceability:** every plan, page object and test has a numbered history with author, scan and note.
- **Safe undo:** restore never loses anything; it can't mix scans; it never brings back an approval.
- **Honest numbers:** fresh, reused and failed calls are kept apart; only real answers count in the average.

---

## Part 2: Setup

1. Assistant running, practice site **v1**, **Ctrl+F5**.
2. The **contact** page with at least: two plan versions, an approved plan, approved code (Modules 2–3).
3. For Group E: Module 5's contact maintenance done (the tests are on the v2 scan).
4. Open the scan, scroll to **History, versions and model usage**. The plan and code cards' **History, diff and restore ↓**
   links jump there.

---

## Part 3: Test cases

### Group A: Reading the history (0 tokens)

**A1. The versions table**
*What and why:* every change is a numbered version with its author.
1. In the History card pick **Test plan (cases): test_plan.json (N version(s))**.
- [ ] One row per version, newest first. Columns: A, B, Version, Made by, When (UTC), Scan, Approved, Note.
- [ ] The newest row says **vN (current)**, has a light blue background and no Restore button.
- [ ] **Made by**: "the model" for generated versions, "you" for your edits, "maintenance (G4)", "restore of vX".
- [ ] **Approved**: "✓ approved" on the plan version you approved.
- [ ] **Scan**: "same scan", or the first 15 characters of another scan's id.
2. Pick **Page object** and then **Tests**.
- [ ] Page object v1 "Python"; tests v1 "the model"; approved code versions say "✓ approved to run".

**A2. Compare two versions**
*What and why:* show what changed between any two versions.
1. With the plan selected, the table opens comparing the last two versions.
- [ ] "Changes from vX to vY: +N / -M line(s)" and a coloured diff (green = added, red = removed).
2. Pick **A** = v1 and **B** = the current version.
- [ ] The diff updates. Measured on your contact plan, v1 → v3: +6 / −3 lines.
3. Pick the same version for A and B.
- [ ] No diff is shown.

**A3. In the database (optional)**
Open `storage/assistant.db` in DB Browser for SQLite (*Open Database Read Only*) → **Browse Data** → table `versions`,
filter `name` = `test_plan`.
- [ ] The same versions as in the card, with source, note, scan and `restored_from`.

### Group B: Restoring one file (0 tokens)

**B1. Restore an older plan version**
*What and why:* going back without losing anything.
1. Plan → on **v1** click **Restore** → confirm ("Make Test plan (cases) v1 current again? … It is saved as a new
   version (nothing is lost). You then review it and approve again.").
- [ ] Green: "test_plan.json v1 is current again as vN. Review it and approve again (test plan, G2)."
- [ ] The plan card shows the v1 cases, **Not approved**.
- [ ] History: new row **vN (current)**, Made by "restore of v1", note "Restored from v1"; every older version is still listed.
- [ ] Code card: "The test plan is not approved right now …" and **Approve execution** is refused. Nothing runs.

**B2. Restore the same content again**
*What and why:* restoring what is already current must not add versions.
1. Click **Restore** on **v1** again.
- [ ] Grey: "Nothing restored: v1 has the same content as the current version (vN). Nothing was saved." No new row.

**B3. Restore the tests after an edit**
1. In the code card change one typed value in a test, **Save edits** (a new tests version).
2. History → Tests → **Restore** on the version before.
- [ ] "tests/test_contact_page.py vX is current again as vY. Review it and approve again (execution, G3)."
- [ ] The code card shows the old test, no Problems, **Execution not approved**.

### Group C: Restore points (0 tokens)

**C1. The points list**
- [ ] Under **Restore points (states you approved)** one row per approved state, newest first:
  "Approved to run: plan v3, contact_page.py v1, test_contact_page.py v1" or "Plan v3 approved", with time and scan.
- [ ] The state that is current now says **current state** (green) instead of a button.
- [ ] Approving the same thing twice (click **Approve test plan** again on the same version) adds **no** second row.

**C2. Bring back the approved plan**
*What and why:* after B1 the approved plan is gone from the screen; the point brings it back in one click.
1. On "Plan v3 approved" click **Restore this point** → confirm.
- [ ] "Restored: test_plan.json vN, on scan … Approvals are not restored: review and approve again. The code was made from
  exactly these cases, so it now belongs to this plan version (only the tests' header line changed)."
- [ ] The point now shows **current state** again (although the version number is new).
2. **Approve test plan**.
- [ ] Code card: no "Update code" needed; **Approve execution** works.

**C3. Restore a point that is already current**
1. (Only possible through the API; the button is hidden.) Nothing to do by hand: the row shows **current state**.
- [ ] Measured: calling it anyway answers "Nothing restored: this approved state is already the current one. Nothing was saved."

### Group D: Model usage (0 tokens)

**D1. Page-level numbers**
- [ ] The line at the top of the card: "This page (all its scans): X s average model response time over N fresh model
  call(s); A tokens in / B out. R reused result(s): no model call, no tokens, not in the average."
  Measured on your contact page: 10.5 s average over 3 fresh calls, 3744 in / 1472 out, 1 reused.
- [ ] **Every model call for this page (newest first)**: Time, What (test plan, tests, revise one test, maintenance
  opinion, "(attempt 2)" for repairs), Scan ("this scan" or another scan's id), Fresh / reused, Response time, Tokens,
  Token source. Reused rows are grey with "—" and "0 / 0".
- [ ] Open the v2 scan (Module 5): the same list, including the calls made on the v1 scan, and the maintenance opinion.

**D2. A failed call is shown, but not counted**
*What and why:* a busy provider or a network problem costs time; it must be visible, but it is not a model answer.
1. Turn Wi-Fi off (or pull the cable). In **Ask the model** click **Summarize selection and suggest next step**.
- [ ] An error: "Network error while calling the model: …".
2. Turn Wi-Fi on, reload the page.
- [ ] Inspection's **Model call log**: an orange row "failed: Network error …", and after the average "(1 failed call(s)
  not counted: no answer came back)".
- [ ] History card: orange line "1 failed call(s) (the provider was busy, a rate limit or a timeout): X s spent with no
  answer and no tokens counted, not in the average." The average and token totals are unchanged.

### Group E: Undo a maintenance (0 tokens)
*What and why:* the strongest restore case: everything goes back to the v1 scan together.

**E1. The old scan explains why one file can't go back**
1. Open the **v1** contact scan (Past inspections).
- [ ] Plan and code cards: read-only ("built on another scan").
- [ ] History, Page object v1: Restore greyed out with "Made on this scan, but the page object moved to scan … (after
  maintenance). One file alone cannot go back to another scan: restore a point below, which brings the plan, page object
  and tests back together."
2. Open the **v2** scan. History → Page object v1:
- [ ] "Made on another scan (…). Its element ids and locators may mean different elements on the current scan; restore a
  point instead."

**E2. Restore the point before maintenance**
1. On the v2 scan, in **Restore points**, click **Restore this point** on the v1 "Approved to run" row → confirm (the
   dialog says the v1 scan will be opened).
- [ ] The v1 scan opens. "Restored: test_plan.json vA, pages/contact_page.py vB, tests/test_contact_page.py vC, on scan …
  Approvals are not restored: review and approve again."
- [ ] Page object has `submit_btn = … submit-btn` and `reset_btn` again; the plan has its 4 cases with "Click el_4".
- [ ] The point shows **current state**.
2. **Approve test plan**, **Approve execution**, run on v1 (switch the site back to v1): all tests **PASS**.
3. Open the v2 scan → Maintenance:
- [ ] The comparison is offered again (Submit needs your choice, Reset removed): the undo is complete.

### Group F: Edges

| ID | Do | Expected |
|---|---|---|
| F1 | A page with no plan yet | History: "Test plan (cases): test_plan.json (0 version(s))", "No approvals yet.", usage line still shown |
| F2 | (API only) two restores at the same moment | the second is refused: "A restore is already running" (the confirm dialog makes this impossible by hand) |
| F3 | A point whose scan file was deleted from `storage/inspections` | **Restore this point** greyed out: "The scan of this point is missing." |
| F4 | Run `python reset_storage.py` | everything is gone, History is empty, the app starts normally |

---

## Part 4: Issues found in this module

| # | Issue | Status |
|---|---|---|
| 1 | After a restore, a point never showed "current state" (it compared version numbers, and restores give new numbers); restoring it again said "Restored" but saved nothing | **Fixed**: compared by content (C2); restoring a current point says so (C3) |
| 2 | The same versions approved twice gave two identical restore points | **Fixed**: no second approval record; old duplicates are shown once (C1) |
| 3 | Restoring content that was already current said "v1 is current again as v4" | **Fixed**: "Nothing restored … Nothing was saved." (B2) |
| 4 | On the old scan, versions made on that very scan said "Made on another scan" | **Fixed**: "Made on this scan, but … moved to scan …" (E1) |
| 5 | Usage was matched by the exact URL text: the same page typed as `…:8001` and `…:8001/` was split | **Fixed**: matched by page (D1) |
| 6 | Failed model calls (busy, rate limit, timeout) were not logged at all | **Fixed**: logged as failed, shown in orange, kept out of the average and the tokens (D2) |
| 7 | Restoring the approved plan point left the code "made from an older plan" although the cases were identical, which also blocked maintenance | **Fixed**: the code follows the restored plan; only the header line changes (C2) |

**Known limits (by design).** Approvals are never restored. One file cannot cross scans. Failed calls have no token
count (the provider sends none). The history keeps everything, so `storage/assistant.db` only grows; `reset_storage.py`
clears it.
