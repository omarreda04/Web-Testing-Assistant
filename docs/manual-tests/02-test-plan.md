# Module 2: Collaborative test design (the test plan, gate G2)

Brief, Phase 2, 4 points: *"Suggest cases grounded in inspected elements and user-provided requirements. Include actions
and meaningful expected results. Support editing, clarification, and explicit approval of the test plan."*
Brief, quality rules: *"Distinguish page observations from assumptions about business rules. Ask the tester to confirm
expected behavior when it cannot be established from the available requirements."*

**How to read this file.** Every test has three parts:
- **What this is and why**: which part of the module it exercises, and why that matters (good material for the TA).
- **Steps**: exactly what to press.
- **Expected**: what you must see. Tick the box. If something differs, write down the test id and what you saw.

**What was measured.** Everything that does not use the model (checks, saving, versions, approval, errors) was run for
real on 2026-12-10 through the real API. What the **model** writes changes a little from call to call, so for model
steps this file says what must *always* be true, and shows one real measured example.

**Cost.** About 8–12 model calls for the whole file (each 1–2 k tokens). Tests marked **(0 tokens)** are free.

---

## Part 1: How the module works (for the TA discussion)

### 1.1 The idea in three sentences
The tester writes what the page **should** do (requirements). The model proposes test cases from those requirements and
from what the inspector **actually observed**; Python checks every proposal with fixed rules and sends real problems back to
the model. The tester answers the model's questions, edits, and finally approves **one exact version**: no code can be
generated from a plan that is not approved (gate **G2**).

### 1.2 What happens when you click "Generate test plan"

```
Browser (plan.js) ── POST /api/inspections/<scan>/plan/generate {requirements, answers}
   │
   ▼  backend/plan_api.py
   1. one generation at a time             → else "A plan is already being generated"
   2. no requirements AND no goal          → "Write some requirements (or a testing goal) first."
   │
   ▼  backend/test_plan.py: generate_plan()
   3. SCOPE: the elements you ticked in Module 1 ("selected"); none ticked → first 40 visible ("all visible").
      Elements with NO unique locator are left out (no test could find them) and listed in the trail.
   4. PROMPT (kept small): goal + requirements + your answers
                           + elements (only non-empty facts + the verified locator)
                           + OUTPUTS: where the page shows results (status line, alerts, headings)
                           + 800 characters of page text, fenced as untrusted data
   │
   ▼  backend/self_correct.py: best_of()   ← the same loop is reused by code generation and test revision
   5. call the model (Gemini free tier, at most 1600 output tokens)
   6. CHECK the answer with plain Python (free, no tokens): see 1.4
   7. a real problem → ONE short repair prompt with only the problem list → back to 5
      (at most 3 attempts; the BEST attempt is kept, not simply the last one)
   8. an answer that passed every check is cached → the identical request later costs 0 tokens ("reused")
   │
   ▼  backend/plan_api.py
   9. cases get ids TC-1, TC-2...; answered questions are removed; at most 3 questions (1 once you answered)
  10. saved as a NEW VERSION of test_plan.json (SQLite: storage/assistant.db), pinned to THIS scan
```

### 1.3 What a test case contains

| Field | Meaning | Example |
|---|---|---|
| `title` | short name | Submit empty form |
| `type` | positive / negative / boundary / ui | negative |
| `element_ids` | the observed elements it uses | `el_4` (Submit). You may type `el_1, el_4`, `el_1 el_4` or `el_1; el_4` |
| `steps` | actions with exact input values, one per line | Type "John" into the First name field (el_1) |
| `expected` | what must be true afterwards, one per line | The status line (out_1) shows "All fields are required." |
| `basis` | **where the expected result comes from** | requirement |

**`basis` is how the module separates observations from assumptions:**

| basis | Means | Rule |
|---|---|---|
| `observed` | it is **on the scanned page** | every quoted text must really appear in the scan, and an output (out_N) may only "show" what it showed when scanned (checked by Python) |
| `requirement` | you wrote it in the requirements | |
| `tester_answer` | you answered it to a question | |
| `assumption` | the model is guessing a business rule | must come with a question to you; the row is **yellow**; approving asks you to confirm |

### 1.4 The free Python checks

**Problems** (red, block approval; during generation they are sent back to the model to repair):

| Check | Why |
|---|---|
| no cases; empty title; duplicate title; type or basis not in the lists; no steps; no expected result | the plan must be complete |
| element id not in the scan the plan was built on | the model must not invent elements |
| element without a unique locator | a test could never find it (Module 3 would fail later) |
| expected result like "Works as expected" | nothing to check |
| an `assumption` with no question to the tester | a guess must be confirmed |
| basis `observed` but a quoted text does not appear on the scanned page | **a guess presented as an observation** (fix 13) |
| basis `observed` and an output (out_N) "shows" a text it did not show at scan time | the result of an action is never observed, even if the words are elsewhere on the page (fix 14) |

**Checks** (orange, only hints, never block: the tester decides):

| Check | Example that triggers it |
|---|---|
| very short expected result | `Success` |
| mentions a message without quoting it | `An error message is shown` |
| gives examples or alternatives instead of one result | `redirected, e.g. to a dashboard` |
| expected result is an assumption | basis = assumption |
| a selected element is not used by any case | you ticked Reset, no case uses it |

A word inside quotes never triggers these (`"Invalid username or password."` is an exact text, not an alternative), and
words that **name an element** never count as a message (`The Message field (el_3) is empty`).

### 1.5 Questions: few and useful
Every question costs the tester time, so the prompt says: **zero questions is the best outcome**; ask only when the answer
would **change a step or an expected result**; never ask what the requirements, your answers or the page already say;
never ask about how the page works inside (AJAX, reloads, CSS); start each question with its case (`TC-2: ...`).
Python enforces the numbers: **3** questions at most in the first round, **1** per round after you have answered something.

Because the prompt includes the scan's **outputs**, the model knows where messages appear and writes
`The status line (out_1) shows "..."` instead of asking "is the error a banner or next to the field?".

### 1.6 Versions, pinning, approval
- Every save is a **new version**; nothing is overwritten. Saving **identical** content creates no version (and keeps the approval).
- One plan per **page** (same URL), but **pinned to one scan**: `el_4` means "the 5th element of *that* scan". On the v2
  contact page `el_4` is the Subscribe checkbox, not Submit. So a plan is edited and approved only on its own scan;
  moving it to a new scan is maintenance (gate G4, Module 5).
- **Approve** first saves what is on screen, then approves **that exact version number**. Any later change creates a new
  version that is not approved. The code module refuses to work without an approved plan.

### 1.7 Why this design (talking points)
- **The model suggests, Python checks, the human decides.** Checks are free and deterministic; the model is only called again for real problems, with a short prompt.
- **Best attempt, not last attempt**: a repair can make things worse; we keep the best one.
- **Honesty about evidence**: `observed` must be provable from the scan; everything else is labelled where it comes from.
- **Clarification is a valid outcome**: when the data cannot say what should happen, the assistant asks instead of guessing.
- **Free tier friendly**: small prompts, short repairs, cached identical requests, clear "model busy" messages.

---

## Part 2: Setup (once)

1. Start clean: `python reset_storage.py` → type `yes`. (Deletes all saved scans, plans and history. Use
   `--backup` instead if you want to keep a copy.)
2. Terminal 1: `python -m uvicorn backend.main:app --reload --reload-dir backend`
3. Terminal 2: `python practice_site/serve.py v1`
4. Open http://127.0.0.1:8000, press **Ctrl+F5**.
5. Inspect `http://127.0.0.1:8001/contact.html` (6 elements). Tick **el_1 First name, el_2 Email address, el_3 Message,
   el_4 Submit, el_5 Reset**. Goal: `Test the contact form`. Click **Save goal and selected elements**.

Requirements used below, **R1** (copy exactly):
```
All fields are required: an empty form shows "All fields are required." An email must contain @ and a domain, otherwise "Please enter a valid email address." A valid message shows "Thank you, <first name>! Your message was sent." Reset clears the form.
```

---

## Part 3: Test cases

### Group A: Generating a plan

#### A1. First generation with complete requirements (1 call)
**What this is and why.** The main path of the module: requirements + observed elements → cases. R1 states every message,
so a good assistant needs **no questions** at all. This shows grounding (only your 5 elements), meaningful expected results
(exact quoted texts) and the self-correction trail.

**Steps.** Paste **R1** into the Test plan box, click **Generate test plan**.

**Expected.**
- [ ] While waiting: "Asking the model, then checking its plan (free models can take 10-60 s per call)..."; both generate buttons grey.
- [ ] Then green "Plan ready (v1). Review and edit it below."
- [ ] Trail: "Attempt 1 (kept): no problems found [~3 s, ~1080 in / ~650 out (provider)]" and
  "All checks passed. Total: 1 call(s), ... | model: gemini-3.5-flash-lite | scope: selected".
- [ ] Header: `Test plan v1 (model) | 4 case(s) | Self-correction: 1 call(s), best attempt #1, 0 problem(s) left`, red **Not approved**.
- [ ] **No "Questions for you" box.**
- [ ] **No Check or Problem lines** under the table.
- [ ] Cases use only el_1..el_5; under each id: "el_4 = Submit (button)" etc.
- [ ] Expected results quote R1 exactly and say where: `The status line (out_1) shows "All fields are required."`,
  `... "Please enter a valid email address."`, `... "Thank you, John! Your message was sent."` (with the name typed in the steps).
- [ ] All bases are **requirement**.

Measured on 2026-12-10 (your run): 4 cases (empty form, invalid email, valid form, reset), 0 questions, 0 checks,
1 call, 1086 in / 640 out tokens, 2.8 s.

#### A2. The identical request again: reuse (0 tokens)
**What this is and why.** The free tier has rate limits. An identical request (same requirements, answers, goal, selection
and scan) is answered from the cache, and the log says so honestly: the brief asks to *"distinguish reused results from fresh calls"*.

**Steps.** Change nothing, click **Generate test plan** again (confirm the dialog if one appears, see E6).

**Expected.**
- [ ] "Reused an earlier identical result." Trail: "Reused an identical earlier result: no model call was made and no tokens were used."
- [ ] The version stays **v1** (the content is identical, so nothing new is saved).
- [ ] Module 1's model call log shows a row "reused (no call)" with 0 / 0, not counted in the average.

#### A3. No selection: scope "all visible" (1 call)
**What this is and why.** The tester may skip selecting elements; the assistant then plans for the visible elements
(at most 40, to keep the prompt small).

**Steps.** In Module 1 click **Clear**, then **Save goal and selected elements**. Generate (confirm the dialog).

**Expected.** Trail ends with "scope: **all visible**"; cases may also use el_0 "Back to login".
Afterwards tick el_1..el_5 again and save.

### Group B: Clarification (the model asks, you answer)

#### B1. Vague requirements → few, useful questions (1 call)
**What this is and why.** When the requirements do not say what should happen, the assistant must **ask instead of
guessing**, and label guesses as `assumption`. The questions must be few and about things a test needs.

**Steps.** Replace the requirements with `The contact form sends a message.` and click **Generate test plan**.

**Expected.**
- [ ] A **Questions for you** box with **at most 3** questions, each starting with its case (`TC-1: ...`).
- [ ] The questions are about what a test needs (the exact success text, what Reset does), **not** about AJAX, reloads,
  CSS, or *where* messages appear.
- [ ] Guessed cases have basis **assumption** (yellow rows), each with a question, and an orange Check line
  "expected result is an assumption. Please confirm it."
- [ ] **No** case says the status line (out_1) shows something with basis **observed** (fix 14): the status line was
  empty when scanned, so anything it shows after clicking is a requirement, an answer, or an assumption.
- [ ] The trail may show **2 attempts**: attempt 1 with a problem like "basis is "observed", but out_1 showed nothing
  when the page was scanned, so "All fields are required." there is the result of an action and was never observed",
  then attempt 2 repaired. This is the self-correction loop catching a guess. (Why it matters: on this page the
  sentence "The email address must contain an @ and a domain." is a grey **hint**, but the real status message is
  "Please enter a valid email address.". Without fix 14 the model labelled the hint as the observed result, and the
  generated test would fail.)

Measured example (2026-12-10, after fixes 14 and 15): 2 calls (attempt 1 repaired as above), 4 cases all basis
**assumption**, 3 questions: "TC-1: What exact success message text does the status line (out_1) display after
submitting the contact form successfully?", "TC-2: ... when submitting with missing fields?", "TC-3: ... with an
invalid email address?". 2393 in / 1228 out.

#### B2. Answer and regenerate (1 call)
**What this is and why.** Your answers become evidence: cases built on them get basis `tester_answer`, and the model may ask
at most **1** new question per round, so the conversation ends quickly. **Regenerate with my answers** also sends the
current cases to the model with the rule "keep every case, change only what the answers affect" (fix 15), so answering
does not lose good cases. (The plain **Generate test plan** button still starts from scratch.)

**Steps.** Answer each question with the texts from R1 (success: `"Thank you, <first name>! Your message was sent."`,
empty form: `"All fields are required."`, bad email: `"Please enter a valid email address."`). Click **Regenerate with my answers**.

**Expected.**
- [ ] Your answers stay in their boxes; **at most 1** new question appears (usually none).
- [ ] The answered cases now have basis **tester_answer** and quote your texts.
- [ ] Fewer or no yellow rows.
- [ ] **The same cases with the same titles** are still there (fix 15). If the model drops one anyway, an orange trail
  line says: `Not in the new plan any more: "<title>". If you still need a case, add it again or restore the older
  version (History).`

Measured (2026-12-10): 1 call, 1738 in / 742 out (about 600 more input tokens than without the old cases). All 4 cases
kept with their titles; TC-1..TC-3 became **tester_answer** with the exact texts (the success case typed "John", so
"Thank you, John! Your message was sent."); TC-4 Reset stayed assumption with 1 new question: "TC-4: What happens to the
status line (out_1) or form state when clicking Reset (el_5)?". Before fix 15 the same round dropped 2 of 4 cases.

#### B3. Assumptions need your confirmation (0 tokens)
**What this is and why.** Approving a guess must be a conscious decision of the tester.

**Steps.** Make one case basis **assumption** with the Basis menu (the row turns yellow). Make sure there is at least one
question (else see C14). Click **Approve test plan**.

**Expected.** Dialog "1 case(s) still rest on an assumption. Approve anyway?". **Cancel** → nothing is approved.

#### B4. Take an answer back (0 tokens)
**What this is and why.** A wrong answer must be removable, or it keeps being sent to the model.

**Steps.** Clear one answer box completely, click **Save edits**.

**Expected.** The question is still listed, with an empty box. The answer is no longer saved (not sent to the model).

#### B5. Unanswered questions at approval (0 tokens)
**What this is and why.** Approving past open questions means the plan may rest on guesses; the tester must notice.

**Steps.** With at least one empty answer box, click **Approve test plan**.

**Expected.** Dialog "1 question(s) for you are still unanswered: - TC-...: ... The plan may rest on guesses there.
Approve anyway?". **Cancel** → not approved. **OK** → continues (then B3's dialog if there are assumptions).

### Group C: The free checks on your own edits (0 tokens)
**What this is and why.** The same checks that repair the model's plan also check *your* edits, so a plan cannot become weak
after the model is done. For each row: edit the given cell of **TC-1**, click **Save edits**, read the lines under the
table, then put the original text back (or go straight to the next row).

Start from the A1 plan (R1, all basis requirement).

| ID | Edit | Expected line under the table | Why |
|---|---|---|---|
| C1 | Expected: `Works as expected` | **Problem**: ... is too vague. State the exact message, text, or state to check. | nothing to assert |
| C2 | Expected: `Success` | Check: ... is very short. Check that it says exactly what to verify. | might be clear; you decide |
| C3 | Expected: `An error message is shown` | Check: ... mentions a message but does not quote its exact text. Please confirm the exact wording. | the test cannot know which text |
| C4 | Expected: `The user is redirected, e.g. to a dashboard` | Check: ... gives examples or alternatives ("e.g.") instead of one exact result ... (with a suggestion) | the test would have to guess |
| C5 | Expected: `The status line (out_1) shows "All fields are required."` | no line | exact text and place |
| C6 | Expected: `Shows "Invalid username or password."` | no line | "or" inside quotes is part of the text |
| C7 | Expected: `The Message field (el_3) is empty` | no line | "Message" names the element el_3, not a message |
| C8 | Expected: empty | **Problem**: ... it has no expected result. | |
| C9 | Steps: empty | **Problem**: ... it has no steps. | |
| C10 | TC-2's title = TC-1's title | **Problem**: Case 2 (...): the title duplicates another case. | |
| C11 | Element ids: `el_99` | **Problem**: ... unknown element_ids ['el_99']. Use only the allowed elements. Under the cell: "el_99 = ?" | no invented elements |
| C12 | Element ids: empty | **Problem**: ... it lists no element_ids. | |
| C13 | Element ids: `el_1 el_4` or `el_1; el_4` | no line; after saving the cell shows `el_1, el_4` | any separator works |
| C14 | Basis: assumption, and the plan has **no** questions | **Problem**: Some cases use basis=assumption but there is no question for the tester. | a guess must be asked |
| C15 | Basis: **observed**, Expected: `The status line (out_1) shows "Please enter a valid email address."` | **Problem**: ... basis is "observed", but "Please enter a valid email address." does not appear anywhere on the scanned page. Use basis requirement or tester_answer if it comes from there; otherwise basis assumption plus a question. | that message exists only in the page's script; it was never seen (fix 13) |
| C16 | Basis: **observed**, Expected: `The status line (out_1) shows "All fields are required."` | **Problem**: ... basis is "observed", but out_1 showed nothing when the page was scanned, so "All fields are required." there is the result of an action and was never observed (even if the same words are elsewhere on the page). ... | the words are in the page's hint, but the status line was empty when scanned (fix 14) |
| C16b | Basis: **observed**, Expected: `The heading (out_0) shows "Contact us"` | no line | the heading really showed that when scanned: truly observed |
| C17 | Basis back to **requirement** with C15's text | no line | honestly labelled |

- [ ] **C18.** With any Problem line present, click **Approve test plan** → "Fix the problems listed above before approving."
  The badge stays red. (Checks alone never block.)

### Group D: Editing and versions (0 tokens)
**What this is and why.** The tester must be able to change anything, and every change must be traceable (brief: store
versions of test cases). Nothing is ever overwritten.

| ID | Do | Expected | Why |
|---|---|---|---|
| D1 | Change a word in TC-1's title, **Save edits** | "Saved as vN+1." Header: `(user) ... Edited by the tester` | each save is a version, with who made it |
| D2 | **Save edits** again, no change | "Saved as vN+1." again: no new version | identical content is not stored twice |
| D3 | **Add case**: title, type, element ids `el_1, el_4`, steps, expected (quoted text), basis requirement, **Save edits** | the new row gets the next id TC-K+1 | the tester can add cases |
| D4 | **Delete** a middle case (TC-2) | "Case removed. Save edits to keep this change." | nothing is stored until you save |
| D5 | **Save edits** | cases renumbered TC-1..TC-K without gaps | safe for Module 3: code is matched to cases by content, not number |
| D6 | Delete **every** case, **Save edits** | **Problem**: The plan has no test cases. Approval blocked | get it back via History or Generate |
| D7 | Type a step as `1. Click Submit` | saved as `Click Submit` (numbering removed) | one step per line, clean |
| D8 | Click "History, diff and restore ↓" on the card | every version of this plan with source (model / user) and note | details in Module 6 |

### Group E: Approval, gate G2 (0 tokens)
**What this is and why.** G2 is the human gate between design and code. It approves **one exact version**, so the tester
always knows what was approved, and any change cancels it.

| ID | Do | Expected | Why |
|---|---|---|---|
| E1 | No Problem lines, **Approve test plan** (answer the dialogs) | "Approved vN." Green **APPROVED vN at <time> UTC** | |
| E1b | Right after **Generate test plan** (v1, nothing changed), **Approve test plan** | "Approved v1." The header still says `v1 (model)`: approving saves what is on screen, but identical content adds no version | you approve exactly the model's version |
| E1c | Answer the model's question, **Regenerate with my answers** (vN), then right away **Approve test plan** | "Approved vN." No new version; the answered question still shows with its answer | answering is part of the regenerated version, not an extra edit |
| E2 | Change a cell, **don't save**, **Approve test plan** | approve saves first: vN+1 is created and **that** one is approved | you approve exactly what you see |
| E3 | After approving, change a cell, **Save edits** | badge red **Not approved** | the approval belonged to the older version |
| E4 | Plan **not** approved: Generated code → **Generate code from the approved plan** | refused, 0 tokens: "Approve the test plan first (gate G2). Code is only generated from an approved plan." | no code without G2 |
| E5 | Approve again | green badge; the code card can generate | |
| E6 | Plan **approved**, click **Generate test plan** | dialog "The model writes a NEW plan that replaces vN on screen: the approval of vN no longer applies to the new plan. Earlier versions stay in the history. Continue?" **Cancel** → nothing happens | one click must not silently undo an approval |
| E7 | Change a cell (don't save), click **Generate test plan** | same dialog with "your unsaved edits are lost". Typing only answers or requirements does **not** trigger it (those are sent to the model) | no silent loss of work |

### Group F: The plan is pinned to its scan (0 tokens)
**What this is and why.** Element ids are positions in one scan. On the v2 contact page el_4 is the Subscribe checkbox, so a
v1 plan must not be edited or approved there. Moving it is maintenance (Module 5).

Stop terminal 2 (Ctrl+C), run `python practice_site/serve.py v2`.

| ID | Do | Expected |
|---|---|---|
| F1 | Inspect `http://127.0.0.1:8001/contact.html` (v2, 7 elements) | the plan card still shows the plan (same page) with a yellow banner "This plan was built on another scan (...). Element ids like el_4 only mean something on that scan, so the plan is read-only here..." |
| F2 | look at the buttons | **Save edits**, **Approve test plan**, **Add case** greyed out |
| F3 | click **Generate test plan** | dialog "The current plan was built on another scan. Generating creates a NEW plan for this scan (the old one stays in the version history). Continue?" → **Cancel** |
| F4 | Past inspections → the v1 contact scan | banner gone, buttons active, approval badge as before |

Switch back to v1.

### Group G: Errors and limits

| ID | Do | Expected | Why |
|---|---|---|---|
| G1 | Empty requirements and save an empty goal (ticks stay), Generate | "Could not generate: Write some requirements (or a testing goal) first." (0 tokens) | nothing to ground the plan on |
| G2 | Paste more than 2000 characters into requirements | the box stops at 2000 | keeps prompts small |
| G3 | Second tab: Generate in both quickly | second: "Could not generate: A plan is already being generated" | one model call at a time (rate limits) |
| G4 | (optional) remove the key from `.env`, restart, Generate | "Could not generate: GEMINI_API_KEY is missing. Add your key to the .env file." | |
| G5 | Answer questions over several rounds (more than 10 answers in total), Save, Regenerate | works (up to 30 answers); above 30 one readable line "answers: Dictionary should have at most 30 items..." | was a crash with raw JSON (your first A1) |
| G6 | (when Gemini is overloaded, it happens) | "Could not generate: The model is busy or unavailable right now (provider answered HTTP 503). Try again in a minute." | was raw JSON |

#### G7. Elements a test could never find (0 tokens, then 1 call)
**What this is and why.** Module 1 showed that some elements have no unique locator (the-internet checkboxes). A case that
needs one could never become code, so the plan refuses them early instead of failing in Module 3.

1. Inspect `https://the-internet.herokuapp.com/checkboxes`. Tick only **el_3** and **el_4** (the checkboxes, *(no name)*,
   no unique locator), goal `Test the checkboxes`, save. Requirements `Each checkbox can be ticked and unticked.` → Generate.
   - [ ] "Could not generate: None of the chosen elements has a unique locator, so no test could use them. Select other
     elements in the element table." (refused before any model call)
2. Also tick **el_5** "Elemental Selenium", save, Generate.
   - [ ] A plan for el_5 only, and an orange trail line "Left out of the plan: el_3, el_4 (no unique locator in the scan,
     so no test could use them)."
3. Type `el_3` into a case's element ids, **Save edits**.
   - [ ] **Problem**: "... el_3 had no unique locator in the scan, so a test cannot find it. Remove it from this case (or
     test it by hand)." Under the cell "el_3 = input (input), NO LOCATOR". Approval blocked.

### Group H: Switching pages (0 tokens, then 1 call)

#### H1. Answers stay with their own page
**What this is and why.** Questions and answers belong to one page's plan. Switching to another page must start with an
empty question box, or an old answer is sent to the model and saved into the wrong plan.

**Steps.** On the contact page, have a plan with at least one answered question (Group B). Inspect the **login** page
`http://127.0.0.1:8001/` (or pick it in Past inspections), requirements:
`Successful login redirects to http://127.0.0.1:8001/welcome.html. Empty username or password shows "Username and password are required." Wrong username or password shows "Invalid username or password."`
→ **Generate test plan**.

**Expected.**
- [ ] No "Questions for you" box (the model asks nothing; nothing from the contact page appears).
- [ ] 3 cases: valid login (redirect, basis requirement), empty fields and wrong credentials (the alert out_1 shows the quoted text).
- [ ] Back on the contact scan, its own questions and answers are still there.

---

## Part 4: Issues found in this module

| # | Issue | Status |
|---|---|---|
| 1 | Element ids separated by spaces were read as one unknown id | **Fixed** (C13) |
| 2 | A case could use an element with no unique locator | **Fixed, strict** (G7) |
| 3 | More than 10 answers crashed Save and Regenerate with raw JSON (your first A1) | **Fixed**: 30 answers, fewer questions (G5) |
| 4 | Generate replaced the plan without asking | **Fixed**: dialog (E6, E7) |
| 5 | Clearing an answer did not take it back | **Fixed** (B4) |
| 6 | Unanswered questions did not warn at approval | **Fixed** (B5) |
| 7 | Server input errors showed as raw JSON | **Fixed**, in every card |
| 8 | The model asked 4 new, often useless questions every round (AJAX, TLDs, trimming) | **Fixed**: question rules (B1) |
| 9 | The prompt lacked the scan's outputs, so the model asked where messages appear | **Fixed**: outputs in the prompt (A1) |
| 10 | No limit on questions per round | **Fixed**: 3, then 1 (B2) |
| 11 | A question sent as an object showed as `{'question': '...'}` | **Fixed** |
| 12 | Gemini "high demand" (HTTP 503) showed as raw JSON | **Fixed** (G6) |
| 12b | "The Message field (el_3) is empty" got a false warning (the field is called Message) | **Fixed** (C7) |
| 13 | A guessed text could be labelled `observed` | **Fixed**: quoted texts of observed cases must appear in the scan (C15) |
| 14 | A text that is on the page (the hint) was labelled as what the status line *shows* after an action, with basis `observed` | **Fixed**: an output may only "show" with basis observed what it showed at scan time (B1, C16) |
| 15 | Answering questions and regenerating **dropped good cases** (4 → 2), because each generation started from scratch | **Fixed**: "Regenerate with my answers" sends the current cases with "keep them"; the trail names any dropped case (B2) |

| 17 | Approving an unchanged model plan created a new version (v2, source user) with the same content: the model's save wrote `"id"` first, the tester's save last, so the texts differed | **Fixed**: every plan is stored in one fixed field order (E1b) |
| 18 | Answer a question → **Regenerate with my answers** (v2) → **Approve** created v3 with the same cases: generation stored the answered question only under answers, the page sent it back in the open questions too | **Fixed**: an answered question is always stored only under answers (E1c) |
| 16 | Answers from the previous page leaked into the next page's plan: switching pages hid the old answer boxes but did not remove them, and Generate collected them again. Seen as a contact-form question on the login page | **Fixed**: switching pages empties the answer boxes (H1) |

**By design**: Checks never block (the tester decides); the model's exact cases differ per call; cases are renumbered after
a delete (Module 3 matches by content).
