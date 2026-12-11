# Module 1: Inspection, element selection and the first model call

Manual tests, run by hand in the browser. Every expected number below was measured by actually scanning the page
on 2026-12-10. **Real websites can change**: if a real site shows a slightly different count, check that the
*kind* of result is the same (e.g. "a hidden element is grey") and write the new number down.

How to use this file: do the steps, compare with **Expected**, tick the box. If something differs, write the
test ID and what you saw.

---

## Part 1: What happens under the hood (for the TA discussion)

### The big picture in one sentence
The tester types a URL, **a real Chrome browser opens the page and reads it** (it never clicks or types),
the assistant saves what it found (elements, ways to find them, a screenshot), and the tester picks
the elements that matter. Only then, and only if the tester asks, a small part of that data goes to the AI model.

### Step by step, when you click **Inspect**

```
Browser UI (index.html)
   │  POST /api/inspect {url}
   ▼
FastAPI backend (backend/main.py)
   │  1. lock: only one inspection at a time  → else 409 "Another inspection is already running"
   │  2. check URL starts with http:// or https:// → else 400
   ▼
backend/runner_client.py  ── starts a SEPARATE Python process ──►  runner/inspector.py
   │  - the URL is passed as an argument (no shell, so no command injection)        │
   │  - the process gets only a small list of env variables:                        │
   │    the GEMINI_API_KEY is NOT passed, so page code can never reach it           │
   │  - killed after 120 s (→ 504 "Inspection timed out")                            │
   │                                                                                 ▼
   │                                                  Playwright opens a VISIBLE Chrome, 1280×720
   │                                                  goto(url) wait for "load" (max 30 s)
   │                                                  then wait up to 5 s for network to go quiet
   │                                                  HTTP status ≥ 400 → fail "Page returned HTTP 404"
   │                                                  run 2 small read-only JavaScript functions in the page
   │                                                  build + VERIFY locators, take full-page screenshot
   │                                                  save storage/inspections/<id>.json + screenshots/<id>.png
   │  ◄── last line of output: {"inspection_id": ..., "element_count": ...}
   ▼
backend loads the JSON and sends it to the UI, which draws the table and the screenshot
```

### 1. What counts as an "element"
A JavaScript function runs **inside the page** and collects everything a user can interact with:
`a, button, input (not hidden), select, textarea, [role="button"], [onclick]`.

For each one it records:
- **tag and type** (e.g. `input (password)`), **visible text**, and its **label** (from `<label for=...>` or a wrapping `<label>`)
- **attributes** useful for finding it: `id, name, placeholder, href, value, role, aria-label, data-test, data-testid`
  (a password field's value is never recorded)
- **constraints**: required, readonly, maxlength, minlength, pattern, checked
- **options** of a dropdown (value + text)
- its **box** (x, y, width, height) on the page, used to draw the red rectangle on the screenshot
- **visible** (has a size, not `display:none`, not `visibility:hidden`, and not moved outside the page) and **enabled**
- **off_screen**: it has a size but lies completely outside the page (above, left of, or right of it). Typical case: a
  "skip to content" link that appears only on keyboard focus. Shown as "no (off-screen)".

A second function collects **output elements**: places where the page shows results
(`role="status"`, `role="alert"`, `aria-live`, `<output>`, `h1–h3`), plus **message boxes marked only by name**: a
non-interactive `div`/`span`/`p` whose own `id` or `class` says *error, alert, message, flash, notice, toast, feedback,
success, warning, validation* or *result*, that holds no controls and is not inside another output (e.g.
`<div id="error">`, `class="error-message-container"`). A hidden box records no text (it showed nothing). They are not clickable, but later the tests
need a precise place to check a message like "Invalid username or password." These are saved in the JSON
(`outputs`) and used by the plan and code modules; the table in the UI shows only the interactive elements.

### 2. Locators: the most important idea of this module
A **locator** is the instruction a test uses to find an element again, e.g. `page.locator('[id="username"]')`.
For each element the inspector builds **candidate locators** in this order of preference:

| Order | Strategy | Example | Why this order |
|---|---|---|---|
| 1 | `test_id` | `[data-test="login-button"]` | made for testing, developers rarely change it |
| 2 | `id` | `[id="username"]` | usually unique |
| 3 | `name` | `[name="email"]` | stable for form fields |
| 4 | `placeholder` | `get_by_placeholder('Email address')` | what the user sees |
| 5 | `aria-label` | `get_by_label('Undo')` | accessibility name |
| 6 | `role + name` | `get_by_role('button', name='Login', exact=True)` | how a user would describe it |
| 6a | `role + HTML text` (only if 6 found **0**) | `get_by_role('link', name='Practice', exact=True)` while the screen shows "PRACTICE" | CSS `text-transform` changes the shown text but not the browser's name; the text as written in the HTML (`textContent`) matches it. Still an exact, strong locator. |
| 6b | `role + name contains` (only if 6 and 6a found **0**) | `get_by_role('button', name='Login')` | an icon font adds a hidden character to the browser's name (U+F090, so the name is "(icon) Login") that no text we read contains; weaker, so it is a separate, visible strategy `role-button-contains` |
| 7 | `input value` | `get_by_role('button', name='SUBMIT', exact=True)` for `<input type=submit value=SUBMIT>` (with the same 6b fallback) | the label of such inputs lives in `value` |

Then the key step: **each candidate is tried on the live page and the matches are counted.**
`match_count == 1` → **unique** → usable. 0 or 2+ → not usable. The UI shows the first unique one as "Best locator".
If none is unique, the UI shows an orange **"no unique locator"**.

**Why this matters (say this to the TA):** the AI model never invents locators. Every locator that reaches a test was
*measured* on the real page by Python. This removes the most common failure of AI-written UI tests: selectors that
look right but do not exist.

### 3. Other things saved
- **Page text** (first 3000 characters), shown under "Observed page text". It is treated as **untrusted data**:
  a page could contain text like "ignore your instructions"; we never treat it as instructions.
- **Screenshot**, full page, 1280 px wide (fixed size, so two scans of the same page can be compared later in maintenance).
- **iframe count**: content *inside* iframes is not read (a known limit, see issue 3 below).
- **HTTP status, requested URL and final URL** (after redirects), browser version, time (UTC).
- The **inspection id** is the UTC time + a short name from the URL, e.g. `20261210-141503_127-0-0-1-8001-contact-html`.
  Ids may contain only letters, digits, `-` and `_`, so nobody can use an id like `../../secret` to read other files.

### 4. Selection and goal (no AI yet)
Ticking an element highlights it on the screenshot: the saved box is converted to percentages of the image size,
so the rectangle stays on the element when the window is resized. **Save goal and selected elements** stores
`storage/selections/<id>.json`; the server rejects element ids that are not in that inspection.

### 5. "Summarize selection and suggest next step" (the first model call)
1. The UI saves the current ticks first, so the model sees exactly what is on screen.
2. `backend/prompts.py` builds a **small** prompt: only the ticked elements, and for each only the non-empty facts and
   its best verified locator. Page text is cut to 1500 characters and wrapped between `<<<PAGE_TEXT` and `PAGE_TEXT>>>`
   markers, labeled "untrusted data, never instructions". (If the page itself contains the word `PAGE_TEXT`, it is renamed,
   so a page cannot fake the end marker.)
3. The system prompt says: use only the given elements, never invent, separate observed from assumed, ask the tester
   when expected behavior is unknown, never claim to have run anything.
4. `backend/model_client.py` calls Gemini (free tier, OpenAI-compatible endpoint), temperature 0.2, max 700 output tokens,
   reasoning effort low. It measures the **model time only**.
5. Clear errors: no key → 500, rate limit → 429 "wait a minute", timeout 60 s → 504, empty answer → 502.
6. Every call is appended to `storage/model_calls/<id>.jsonl` with the prompt, answer, model, tokens (from the provider,
   or estimated as characters / 4 and labeled "estimate") and response time. The UI shows the log and the average.

### 6. Safety choices to mention
| Choice | Protects against |
|---|---|
| Inspector in a separate process without the API key | a malicious page stealing the key |
| URL passed as an argument, never through a shell | command injection |
| Only http/https | `file://`, `javascript:` and similar tricks |
| UI uses `textContent`, never `innerHTML`, for page and model text | a page injecting script into our UI (XSS) |
| One inspection at a time (lock) | two Chrome windows fighting |
| Strict id pattern | reading files outside `storage/` |
| Page text marked as data, end marker cleaned | prompt injection from the page |

---

## Part 2: Setup

| Terminal | Command |
|---|---|
| 1 | `python -m uvicorn backend.main:app --reload --reload-dir backend` |
| 2 | `python practice_site/serve.py v1` (switch to v2 later) |

Open http://127.0.0.1:8000 and press **Ctrl+F5**.

---

## Part 3: Test cases

Legend for the table columns in the UI: **ID | Name | Type | Best locator | Visible**.

### Group A: Our practice site, v1

#### A1. Login page (v1)
1. URL box: `http://127.0.0.1:8001/index.html` → **Inspect**.

Expected:
- [ ] Status "Inspecting... a Chrome window will open and close by itself." A Chrome window opens and closes.
- [ ] Green "Done: 4 elements found."
- [ ] Meta line: `Practice Shop - Login | http://127.0.0.1:8001/index.html | 4 elements | <time>`
- [ ] Rows:

| ID | Name | Type | Best locator | Visible |
|---|---|---|---|---|
| el_0 | Contact us | a | id: nav-contact | yes |
| el_1 | Username | input (text) | id: username | yes |
| el_2 | Password | input (password) | id: password | yes |
| el_3 | Login | button (submit) | id: login-btn | yes |

- [ ] "Observed page text" contains "Demo account: username demo, password demo123".
- [ ] The **Past inspections** dropdown now has "Practice Shop - Login | 127.0.0.1:8001/index.html | <date time> | 4 elements" selected.
- [ ] No yellow note above the table (no iframe, no redirect).
- [ ] Open "Where the page shows results (2)": `out_0 | h1 (heading) | Practice Shop | role-heading: Practice Shop` and
  `out_1 | p (alert) | (empty when scanned) | id: login-error`. The login error appears here later, so tests can check it.

#### A2. Contact page (v1), the demo page
1. `http://127.0.0.1:8001/contact.html` → **Inspect**.

Expected: "Done: 6 elements found."

| ID | Name | Type | Best locator |
|---|---|---|---|
| el_0 | Back to login | a | id: nav-home |
| el_1 | First name | input (text) | id: first-name |
| el_2 | Email address | input (text) | id: email |
| el_3 | Message | textarea | id: message |
| el_4 | Submit | button (submit) | id: submit-btn |
| el_5 | Reset | button (reset) | id: reset-btn |

- [ ] "Where the page shows results (2)": the heading "Contact us" (`role-heading: Contact us`) and the status line
  `p (status) | (empty when scanned) | id: form-status`.

#### A3. Welcome page (v1), smallest page
1. `http://127.0.0.1:8001/welcome.html` → **Inspect**.

Expected: "Done: 1 element found." (singular). Meta says "1 element". One row: `el_0 | Log out | a | id: logout-link | yes`.
"Where the page shows results (1)": `out_0 | h1 (heading) | Welcome, demo! | id: welcome-title`.

#### A4. Site root (no file name)
1. `http://127.0.0.1:8001/` → **Inspect**.

Expected: same 4 elements as A1 (the server gives index.html). Meta URL ends in `8001/`.
- [ ] **No** redirect note (the server answers this address itself).
- [ ] Also try `http://127.0.0.1:8001` (no final `/`): still **no** redirect note. The browser always adds the `/`,
  so the note compares normalized addresses and does not complain about it.

### Group B: Our practice site, v2 (the "changed website")
Stop terminal 2 (**Ctrl+C**), run `python practice_site/serve.py v2`.

#### B1. Login page (v2)
1. `http://127.0.0.1:8001/index.html` → **Inspect**.

Expected: still 4 elements, **same names**, but two locators changed:
- [ ] el_2 Password → `id: pwd` (was `password`)
- [ ] el_3 Login → `id: signin-btn` (was `login-btn`)

This is the input for Module "Maintenance": same name, new id = a *clean repair*.

#### B2. Contact page (v2)
1. `http://127.0.0.1:8001/contact.html` → **Inspect**.

Expected: "Done: 7 elements found."

| ID | Name | Type | Best locator |
|---|---|---|---|
| el_0 | Back to login | a | id: nav-home |
| el_1 | First name | input (text) | id: first-name |
| el_2 | Email address | input (text) | id: email |
| el_3 | Message | textarea | id: message |
| el_4 | Subscribe to the newsletter | input (checkbox) | id: subscribe |
| el_5 | Send message | button (submit) | id: send-msg |
| el_6 | Send copy to me | button (submit) | id: send-copy |

- [ ] No "Submit" and no "Reset" any more. Note: the **element ids moved** (el_4 is now the checkbox). Element ids
  are positions in the page, not stable names; that is exactly why maintenance compares by attributes, not by el_N.

#### B3. Past inspections still work across versions
1. Open the **Past inspections** dropdown, pick the v1 "Contact us" scan from A2.

Expected:
- [ ] The two contact scans are told apart only by their time (same title and address): v1 has "6 elements", v2 "7 elements".
- [ ] "Loaded a saved inspection." The table shows the **v1** elements (Submit, Reset) and the v1 screenshot,
  even though the server now serves v2. (A saved scan is a snapshot; it does not reload the page.)

Switch back to v1 for the rest: **Ctrl+C**, `python practice_site/serve.py v1`.

### Group C: Five real websites

#### C1. Sauce Demo (best case: test ids)
1. `https://www.saucedemo.com/` → **Inspect**.

Expected: "Done: 3 elements found."

| ID | Name | Type | Best locator |
|---|---|---|---|
| el_0 | Username | input (text) | test_id: [data-test="username"] |
| el_1 | Password | input (password) | test_id: [data-test="password"] |
| el_2 | Login | input (submit) | test_id: [data-test="login-button"] |

- [ ] `test_id` wins even though these fields also have an `id`: it is first in the preference order.
- [ ] "Where the page shows results (1)": `out_0` **div (message box)**, empty when scanned, locator
  `page.locator('div[class~="error-message-container"]')`.
- Talking point: the error *text* appears only **after** a failed login, but its empty box is already on the page,
  marked only by its class name. The scan finds the box (so a test can check it exactly), not the text.

#### C2. The Internet, login page (icons in buttons, hidden link)
1. `https://the-internet.herokuapp.com/login` → **Inspect**.

Expected: "Done: 8 elements found."

| ID | Name | Type | Best locator | Visible |
|---|---|---|---|---|
| el_0 | Skip to content | a | role-link: Skip to content | **no (off-screen)** (grey row) |
| el_1 | The Internet: home | a | aria-label: The Internet: home | yes |
| el_2 | Fork me on GitHub | a | **no unique locator** (orange) | **no** (grey row) |
| el_3 | Username | input (text) | id: username | yes |
| el_4 | Password | input (password) | id: password | yes |
| el_5 | Login | button (submit) | **role-button-contains: Login** | yes |
| el_6 | Elemental Selenium | a | role-link: Elemental Selenium | yes |
| el_7 | Sauce Labs | a | role-link: Sauce Labs | yes |

- [ ] el_0 is a **skip link**: placed at `top:-160px` on purpose, it slides in only when a keyboard user presses Tab.
  It is shown as "no (off-screen)" (hover the cell for the reason) and **no red box is drawn** when you tick it.
  (Before the fix it counted as visible and its box floated above the screenshot.)
- [ ] el_2 is the "Fork me on GitHub" link. It has no text, so its name comes from its image's `alt` text. Link and
  image are both 0×0 on this page, so plain "no". It has no locator because a hidden element is not found by role.
- [ ] **el_5 Login** uses the weaker `role-button-contains` locator (fixed issue 1): the button holds a Font Awesome icon,
  whose CSS adds the hidden character U+F090, so the browser names it "(icon) Login" and an *exact* "Login" finds 0.
  "Name contains Login" finds exactly 1, so it is accepted.

#### C3. Practice Test Automation, login (uppercase menu, mobile-only buttons)
1. `https://practicetestautomation.com/practice-test-login/` → **Inspect**.

Expected: "Done: 15 elements found."
- [ ] el_10 Username `id: username`, el_11 Password `id: password`, el_12 Submit `button`, `id: submit`.
- [ ] el_0 'Press "Enter" to skip to content' is **no (off-screen)**: another skip link.
- [ ] el_1 is the site **logo** (a link holding only an image). Name "Practice Test Automation" (from the image's `alt`),
  best locator `role-link: Practice Test Automation`. It is unique because the footer link has a final dot
  ("Practice Test Automation.") and the match is exact.
- [ ] el_2 (a button with no text) shows *(no name)* in grey italics; el_9 "open menu" (`id: toggle-navigation`).
  Both are **Visible: no**: they are the mobile menu, hidden at our 1280 px desktop width.
- [ ] The menu links show in capitals but get exact locators with the **real** text:

| ID | Name (as shown) | Best locator |
|---|---|---|
| el_3 | HOME | role-link: Home |
| el_4 | PRACTICE | role-link: Practice |
| el_5 | COURSES | role-link: Courses |
| el_6 | AI WORKSHOP | role-link: AI Workshop |
| el_7 | BLOG | role-link: Blog |
| el_8 | CONTACT | role-link: Contact |

  Why: the HTML says `<a>Practice</a>` and CSS (`text-transform`) shows it as "PRACTICE". The browser names the link
  "Practice", so an exact search for "PRACTICE" finds 0. The inspector then tries the text as written in the HTML
  (`textContent`), "Practice", which finds exactly 1.
  Talking point: "name contains PRACTICE" would **not** work here: it matches 3 links (the logo "Practice Test
  Automation", the menu item and the footer "Practice Test Automation."), so the uniqueness check would refuse it.

#### C4. WebDriverUniversity, contact form (`name` locators and `<input type=submit>`)
1. `https://webdriveruniversity.com/Contact-Us/contactus.html` → **Inspect**.

Expected: "Done: 8 elements found."

| ID | Name | Type | Best locator |
|---|---|---|---|
| el_0 | Toggle navigation | button (button) | no unique locator, Visible no |
| el_1 | WebdriverUniversity.com (New A… | a | id: nav-title |
| el_2 | First Name | input (text) | name: first_name |
| el_3 | Last Name | input (text) | name: last_name |
| el_4 | Email Address | input (text) | name: email |
| el_5 | Comments | textarea | name: message |
| el_6 | RESET | input (reset) | role-button: RESET |
| el_7 | SUBMIT | input (submit) | role-button: SUBMIT |

- [ ] No ids on the fields, so `name` is chosen (strategy 3).
- [ ] RESET and SUBMIT are `<input>` elements: their text is in `value`, and the inspector still finds them by role
  (strategy 7).

#### C5. The Internet, dropdown (a `<select>` with options)
1. `https://the-internet.herokuapp.com/dropdown` → **Inspect**.

Expected: "Done: 6 elements found."
- [ ] el_0 Skip to content is "no (off-screen)", el_2 is "no" (same as C2).
- [ ] el_3 is `select`, `id: dropdown`.
- [ ] Its Name is **"dropdown"** (its id), because the select has no label. (Before the fix it showed all its options
  joined: "Please select an option Option 1 Option 2".)
- [ ] The options are still saved: if you tick it and ask the model, it should mention "Option 1" / "Option 2".

#### C6 (bonus corner). Checkboxes with no id, name or label
1. `https://the-internet.herokuapp.com/checkboxes` → **Inspect**.

Expected: 7 elements. el_3 and el_4 are `input (checkbox)`, Name *(no name)* in grey italics (hover: "No label, text,
image alt, placeholder, id or name was found"), **no unique locator**.
Known limit 2 (kept on purpose): nothing on these elements can identify them, so no locator is built at all.

#### C7 (bonus corner). A page with an iframe
1. `https://the-internet.herokuapp.com/iframe` → **Inspect**.

Expected: 24 elements (the editor's toolbar: File, Edit, Bold, Italic...). The **text you type into** the editor lives
inside an iframe and is **not** inspected.
- [ ] A **yellow note** above the table: "1 iframe found on this page: their contents (e.g. an embedded editor or form)
  were NOT inspected."

#### C8 (bonus corner). A long page (text cut)
1. `https://the-internet.herokuapp.com/large` → **Inspect**.

Expected: open "Observed page text". At the end: "… (cut: the first 3000 of 15392 characters are kept)"
(the second number may change if the site changes). Only the first 3000 characters are stored, to keep the data
(and later the prompts) small.

#### C9 (bonus corner). A redirect to another page
1. `https://www.saucedemo.com/inventory.html` → **Inspect** (that page needs a login).

Expected: a **yellow note**: "You asked for https://www.saucedemo.com/inventory.html but the site showed
https://www.saucedemo.com/ (a redirect)..." *(if the site does not redirect but shows an error on the same page,
there is no note: then the meta line shows the address you asked for)*. Also D11.

### Group D: Errors and bad input (all 0 tokens)

| ID | Do | Expected message (red) |
|---|---|---|
| D1 | Empty the URL box, click **Inspect** | "Enter a URL first." No browser opens. |
| D2 | `www.google.com` (no http) | "Inspection failed: URL must start with http:// or https://" No browser opens. |
| D3 | `ftp://example.com` | Same as D2. |
| D4 | `javascript:alert(1)` | Same as D2. No alert appears anywhere. |
| D5 | `http://` | Same as D2. |
| D6 | `   http://127.0.0.1:8001/index.html   ` (spaces around) | Works, 4 elements (spaces are trimmed). |
| D7 | `http://127.0.0.1:8001/nope.html` | Chrome opens and closes, then exactly "Inspection failed: the page returned HTTP 404 File not found" |
| D8 | `https://the-internet.herokuapp.com/status_codes/404` | "Inspection failed: the page returned HTTP 404" (a real site 404; this site sends no reason text). |
| D9 | `https://this-site-does-not-exist-12345.com/` | "Inspection failed: the site could not be found. Check the address [ERR_NAME_NOT_RESOLVED]" |
| D10 | Stop the practice server (Ctrl+C in terminal 2), inspect `http://127.0.0.1:8001/` | "Inspection failed: nothing is answering at this address. Is the server running? [ERR_CONNECTION_REFUSED]" Start v1 again afterwards. |
| D11 | `http://saucedemo.com` (http, no www) | Works, 3 elements. Yellow note: "You asked for http://saucedemo.com but the site showed https://www.saucedemo.com/ (a redirect)..." Meta shows the final address. |
| D12 | Open http://127.0.0.1:8000 in a **second tab**. Click **Inspect** on a real site in tab 1, then immediately **Inspect** in tab 2 | Tab 2: "Inspection failed: Another inspection is already running". Tab 1 finishes normally. |
| D13 | While an inspection runs, try clicking **Inspect** again in the same tab | Nothing happens: the button is greyed out until it finishes. |

Note on D7–D10: each message is **one sentence**, without "Launching browser..." or Playwright's "Call log". The browser's
error code stays in brackets, so it can still be searched online.

### Group E: Selection, highlights, goal, model call
Use the v1 contact page (inspect it again, or pick it from Past inspections).

| ID | Do | Expected |
|---|---|---|
| E1 | Tick el_1 First name and el_4 Submit | "2 selected", both rows blue, **two red boxes** on the screenshot exactly over the field and the button. |
| E2 | Make the browser window narrow and wide | The red boxes stay on the elements (they scale with the image). Below 900 px the screenshot moves under the table. |
| E3 | **Clear** | "0 selected", boxes gone. |
| E4 | **Select all visible** | "6 selected", 6 boxes. |
| E5 | On C2 (the-internet login), **Select all visible** | "6 selected" (not 8): the off-screen skip link el_0 and the hidden el_2 are skipped. Tick both by hand: 8 selected, but **no box** is drawn for either, and nothing floats above the screenshot. |
| E6 | Clear, empty goal, **Save goal and selected elements** | "Write a goal or tick at least one element first." |
| E7 | Goal "Test the contact form", no ticks, **Save** | "Saved: 0 element(s) and the goal." |
| E8 | Same state, **Summarize selection...** | "Tick at least one element first." No model call, call log unchanged. |
| E9 | Tick el_1..el_5, **Save** | "Saved: 5 element(s) and the goal." |
| E10 | Press **F5**, choose this scan in **Past inspections** | Goal is back, the 5 ticks are back, message "Loaded your saved selection (<time>)". |
| E11 | Paste a goal longer than 1000 characters | The box stops at 1000 characters. |
| E12 | **Summarize selection and suggest next step** (1 call) | While waiting: "Saving your selection and waiting for the model (free models can take 10-60 s)..." and the button is grey. Then an answer with **3 sections**: Summary, Suggested next step (mentions el_ ids), Questions for the tester. |
| E13 | Read the line under the answer | `Model: gemini-... (requested: gemini-3.5-flash-lite) \| Response time: X s \| Tokens: N in, M out, T total (provider)` |
| E14 | Open "Model call log (this inspection)" | One row with time, model, response time, tokens; "Average response time for this inspection: X s over 1 fresh model call(s)". |
| E15 | Check the answer for honesty | It uses only the 5 elements you ticked, does not invent other fields, and asks about things the page does not say (for example what happens after a successful send, or exact error texts). |
| E16 | Untick everything except el_4, change goal, ask again (1 call) | The answer talks about the Submit button only. The log now has 2 rows, the average is over 2 calls. |
| E17 | Pick the **Sauce Demo** scan from Past inspections | Its own (empty) call log; the contact page's calls are not shown here. |

#### E18 (optional, 1 call). Model call on a real site
On C3 (practicetestautomation), tick el_10, el_11, el_12, goal "Test login with valid and invalid credentials", ask.
- [ ] The answer may use the credentials shown in the page text (`student` / `Password123`): that is **observed** data, allowed.
- [ ] It should *not* invent an exact error message; it should ask you for it.

#### E19 (optional, no tokens). Missing key
Rename `GEMINI_API_KEY` in `.env` to something else, restart terminal 1, ask the model.
- [ ] "Model call failed: GEMINI_API_KEY is missing. Add your key to the .env file." Put the key back and restart.

---

## Part 4: Weaknesses found while preparing these tests

These were found by really scanning the sites above.

| # | Issue | Seen in | Status |
|---|---|---|---|
| 1 | Role locators are built from the text **as displayed** (`innerText`). When CSS changes the text (capital letters via `text-transform`, or an icon font inside the button), the browser's accessible name differs, so `get_by_role(..., exact=True)` matches **0** elements. | C2 Login button, C3 menu links | **Fixed** in two steps: if the shown text finds 0, the exact HTML text is tried (C3 menu, e.g. "Practice"); if that also finds 0, "name contains" is tried (C2 Login, icon font). Each is kept only if it matches exactly 1. |
| 1b | A skip link moved outside the page (`top:-160px`) counted as visible, and its red box floated above the screenshot. | C2, C3, C5 el_0 | **Fixed**: marked "no (off-screen)"; the screenshot frame also cuts off any box that sticks out. |
| 2 | An element with no id, name, label, placeholder, aria-label or text gets **no candidate at all**. | C6 checkboxes | **Kept as a limit** (decision): a position fallback ("2nd checkbox") breaks with any page change and would weaken the rule that every locator identifies its element by something stable. Now shown as *(no name)*. |
| 3 | iframe contents are not inspected, and the UI did not say so. | C7 | **Fixed**: yellow note "N iframe(s) found ... NOT inspected". |
| 4 | A `<select>` without a label showed all its options as its name. | C5 | **Fixed**: its id/name is used ("dropdown"). |
| 5 | Error messages included "Launching browser..." and Playwright's call log. | D7–D10 | **Fixed**: one plain sentence plus the browser's code, e.g. "the site could not be found. Check the address [ERR_NAME_NOT_RESOLVED]". |
| 6 | Past inspections showed only the title, and every the-internet page has the title "The Internet". | dropdown | **Fixed**: "title \| host/path \| date time \| N elements". |
| 7 | A link holding only an image (a logo) had no name and no locator. | C3 el_1 | **Fixed**: the image's `alt` (or the `title` attribute) gives the name and a role locator, e.g. `role-link: Practice Test Automation`. |
| 8 | A redirect to another page was not mentioned. | D11, C9 | **Fixed**: yellow note "You asked for X but the site showed Y". |
| 9 | "1 elements"; elements with no name showed their tag ("a", "input"). | A3, C6 | **Fixed**: "1 element"; *(no name)* in grey with an explanation on hover. |
| 10 | Page text was cut at 3000 characters silently. | C8 | **Fixed**: "… (cut: the first 3000 of N characters are kept)". |
| 11 | The output places (status lines, alerts, headings) the tests rely on were invisible in the UI. | A1, A2 | **Fixed**: folded list "Where the page shows results (N)" under the table. |
| 12 | A message box with no role (`<div id="error">`) was not an output, so a test searched the whole page for the text and also matched the same words in the page's instructions ("matched 2 elements"). | C1 | **Fixed**: message boxes are found by their id or class; the review names the elements a locator matched. |

Things that are **by design** (good TA answers, not bugs): message *texts* that appear only after an action are
not in the scan, only their box (C1); mobile-only elements are hidden at 1280 px (C3); el_N ids are positions, not names (B2).
