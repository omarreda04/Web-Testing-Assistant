// Test plan UI (Phase 2, part 1). Uses $, api and `current` from the main script in index.html.
// Everything from the page or the model is written with textContent / .value, never innerHTML.
(function () {
  const TYPES = ["positive", "negative", "boundary", "ui"];
  const BASES = ["observed", "requirement", "tester_answer", "assumption"];
  let planVersion = null;     // version of the plan currently shown
  let questions = [];         // clarifying questions from the model
  let answers = {};           // question text -> tester's answer
  let usedAnswers = {};       // the answers the saved plan was generated with (green on screen)
  let elements = {};          // element_id -> {name, tag, locator}, looked up in the scan the plan was built on
  let stale = false;          // true = the plan belongs to a different scan than the one on screen

  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  // a short coloured message next to the buttons (same look as "Saved your selection" in Inspect)
  const say = (id, text, kind) => { const n = $(id); n.textContent = text && kind === "ok" ? "✓ " + text : text;
    n.className = "small grow" + (text && kind ? " sel-note " + kind : ""); n.style.color = ""; };

  function resetUi() {
    planVersion = null; questions = []; answers = {}; usedAnswers = {}; elements = {}; stale = false;
    $("staleBanner").hidden = true; $("planScanNote").hidden = true;
    $("requirements").value = "";
    $("planRows").replaceChildren();
    // the answer boxes must go too: collectAnswers() reads every box, hidden or not, and would carry the
    // previous page's answers into this page's plan
    $("questions").replaceChildren();
    $("planArea").hidden = true; $("questionBox").hidden = true; $("trailBox").hidden = true;
    inlineStatus("planStatus"); say("planSaveStatus", "");
  }

  window.onInspectionRendered = async function (data) {
    resetUi();
    try { renderState(await api(`${base()}/plan`)); } catch (e) { /* no plan yet */ }
    if (window.onPlanChanged) window.onPlanChanged();      // the code card (code.js) reloads too
  };

  // ---------------------------------------------------------------- table
  function field(tag, value, opts = {}) {
    const el = document.createElement(tag);
    if (opts.rows) el.rows = opts.rows;
    el.value = value;
    el.style.width = "100%";
    el.style.font = "inherit";
    return el;
  }
  function select(options, value) {
    const s = document.createElement("select");
    options.forEach((o) => s.appendChild(new Option(o, o)));
    if (!options.includes(value)) s.appendChild(new Option(value || "(choose)", value));
    s.value = value;
    return s;
  }
  function addRow(c) {
    const tr = document.createElement("tr");
    const td = (child) => { const d = document.createElement("td"); if (typeof child === "string") d.textContent = child; else d.appendChild(child); tr.appendChild(d); return d; };
    td(c.id || "new");
    td(field("textarea", c.title || "", { rows: 2 })).dataset.k = "title";
    td(select(TYPES, c.type || "positive")).dataset.k = "type";
    const idCell = td(field("input", (c.element_ids || []).join(", ")));
    idCell.dataset.k = "element_ids";
    const names = document.createElement("div");      // "el_4 = Submit (button)" from the plan's own scan
    names.className = "usage";
    names.textContent = (c.element_ids || []).map((i) => !elements[i] ? `${i} = ?`
      : `${i} = ${elements[i].name} (${elements[i].tag})${elements[i].locator ? "" : ", NO LOCATOR"}`).join("; ");
    idCell.appendChild(names);
    td(field("textarea", (c.steps || []).join("\n"), { rows: 5 })).dataset.k = "steps";
    td(field("textarea", (c.expected || []).join("\n"), { rows: 5 })).dataset.k = "expected";
    const b = td(select(BASES, c.basis || "assumption")); b.dataset.k = "basis";
    const del = document.createElement("button");
    del.className = "secondary"; del.textContent = "Delete";
    del.addEventListener("click", () => { tr.remove(); say("planSaveStatus", "Case removed. Save edits to keep this change."); });
    td(del);
    const mark = () => { tr.style.background = b.firstChild.value === "assumption" ? "#fef3c7" : ""; };
    b.firstChild.addEventListener("change", mark); mark();
    $("planRows").appendChild(tr);
  }
  // The case table as on screen, compared with the last saved plan to notice unsaved edits. Only the table:
  // requirements and answers are not lost by generating, they are sent to the model.
  function snapshot() {
    return JSON.stringify([...$("planRows").children].map((tr) =>
      ["title", "type", "element_ids", "steps", "expected", "basis"].map((k) => tr.querySelector(`[data-k="${k}"]`).firstChild.value)));
  }
  let savedSnapshot = null;   // snapshot right after the plan was loaded or saved
  let approvedVersion = null; // the version that is approved, if the latest one is

  function collect() {
    const cases = [...$("planRows").children].map((tr) => {
      const get = (k) => tr.querySelector(`[data-k="${k}"]`).firstChild.value;
      return { title: get("title"), type: get("type"), element_ids: get("element_ids"), steps: get("steps"), expected: get("expected"), basis: get("basis") };
    });
    collectAnswers();
    return { requirements: $("requirements").value.trim(), answers, questions, cases };
  }

  // ---------------------------------------------------------------- questions
  function renderQuestions() {
    const box = $("questions");
    box.replaceChildren();
    // each question shows its state: answered (green, the plan was generated with this answer), typed but not used
    // yet (amber, regenerate to apply it) or open
    const mark = (wrap, input, q) => {
      const v = input.value.trim(), used = v && usedAnswers[q] === v;
      wrap.className = "qitem " + (used ? "done" : v ? "typed" : "open");
      const st = wrap.querySelector(".qstate");
      st.textContent = used ? "✓ Answered" : v ? "Not used yet: regenerate" : "Open";
      st.className = "qstate tag " + (used ? "ok" : v ? "warn" : "");
      const n = questions.filter((x) => answers[x] && usedAnswers[x] === answers[x]).length;
      $("qCount").textContent = `${n} of ${questions.length} answered`;
      $("qCount").className = "chip " + (n === questions.length ? "ok" : "");
    };
    questions.forEach((q) => {
      const wrap = document.createElement("div");
      const top = document.createElement("div"); top.className = "qtop";
      const label = document.createElement("div"); label.textContent = q; label.className = "qtext";
      const st = document.createElement("span"); st.className = "qstate tag";
      top.append(label, st);
      const input = document.createElement("input");
      input.type = "text"; input.maxLength = 500; input.value = answers[q] || ""; input.dataset.q = q;
      input.placeholder = "Your answer";
      input.addEventListener("input", () => { collectAnswers(); mark(wrap, input, q); });
      wrap.append(top, input); box.appendChild(wrap);
      mark(wrap, input, q);
    });
    $("questionBox").hidden = questions.length === 0;
  }
  function collectAnswers() {
    // an empty box takes the answer back (the question stays, unanswered)
    document.querySelectorAll("#questions input").forEach((i) => {
      if (i.value.trim()) answers[i.dataset.q] = i.value.trim(); else delete answers[i.dataset.q];
    });
  }

  // ---------------------------------------------------------------- render
  function renderState(s) {
    if (!s.exists) return;
    planVersion = s.version;
    elements = s.elements || {};
    stale = !!s.stale;
    $("staleBanner").hidden = !stale;
    $("staleBanner").textContent = stale
      ? `This plan was built on another scan (made ${scanTime(s.plan_inspection_id)}). Element ids like el_4 only mean something on that scan, ` +
        "so the plan is read-only here. Open that scan to edit or approve it, or run maintenance to move it to this scan."
      : "";
    $("planScanNote").hidden = !s.old_scan;
    $("planScanNote").textContent = s.old_scan ? OLD_SCAN_NOTE : "";
    ["planSave", "planApprove", "addCase"].forEach((id) => { $(id).disabled = stale; });
    $("requirements").value = s.plan.requirements || $("requirements").value;
    answers = { ...(s.plan.answers || {}) };
    usedAnswers = { ...answers };
    questions = [...Object.keys(answers), ...(s.plan.questions || [])].filter((q, i, a) => a.indexOf(q) === i);
    renderQuestions();
    $("planRows").replaceChildren();
    s.plan.cases.forEach(addRow);
    if (s.trail) renderTrail(s.trail); else $("trailBox").hidden = true;   // the kept trail of the last generation
    $("planArea").hidden = false;
    $("planMeta").textContent = `Test plan v${s.version}`;
    const chips = $("planChips"); chips.replaceChildren();
    const chip = (t, kind) => { const c = document.createElement("span"); c.className = "chip" + (kind ? " " + kind : ""); c.textContent = t; chips.appendChild(c); };
    chip(s.source === "user" ? "Edited by you" : "Written by the model");
    chip(plural(s.plan.cases.length, "case"));
    // the note: "Self-correction: 1 call(s), best attempt #1, 0 problem(s) left" becomes separate chips
    const m = /Self-correction: (\d+) call\(s\), best attempt #(\d+), (\d+) problem\(s\) left/.exec(s.note || "");
    if (/^Reused/.test(s.note || "")) chip("Reused · 0 tokens this time", "ok");
    if (m) { chip(plural(+m[1], "model call")); chip(`Best attempt #${m[2]}`); chip(+m[3] ? `${plural(+m[3], "problem")} left` : "✓ No problems left", +m[3] ? "bad" : "ok"); }
    else if (s.note && s.note !== "Edited by the tester") chip(s.note);
    const badge = $("approvalBadge");
    badge.className = "appr " + (s.approval ? "ok" : "pending");
    badge.textContent = s.approval ? `✓ Approved v${s.approval.plan_version} · ${niceTime(s.approval.approved_at)}` : "Pending approval (G2)";
    badge.style.cssText = "";
    renderIssues(s.issues);
    approvedVersion = s.approval ? s.approval.plan_version : null;
    savedSnapshot = snapshot();
  }
  function renderIssues(issues) {
    // Python's checks, grouped by case: problems (red) block approval, checks (amber) ask the tester to confirm.
    const box = $("planIssues");
    box.replaceChildren(); box.className = "";
    if (!issues.length) return;
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    const el = (tag, text, cls) => { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
    const errors = issues.filter((i) => i.severity === "error").length, checks = issues.length - errors;
    box.className = "issues";
    const head = el("div", "", "issues-head");
    head.appendChild(el("b", "Python's checks"));
    if (errors) head.appendChild(el("span", plural(errors, "problem"), "chip bad"));
    if (checks) head.appendChild(el("span", plural(checks, "check"), "chip warnc"));
    head.appendChild(el("span", errors ? "Fix the problems before approving. Checks need your confirmation."
                                       : "Nothing blocks approval, but please confirm each check.", "issues-hint"));
    box.appendChild(head);

    // one group per case (in case order), then the plan-wide ones; problems first inside each group
    const groups = new Map();
    issues.forEach((i) => {
      const key = i.case || 0;
      if (!groups.has(key)) groups.set(key, { title: i.title, items: [] });
      groups.get(key).items.push(i);
    });
    [...groups.keys()].sort((a, b) => (a || 1e9) - (b || 1e9)).forEach((key) => {
      const g = groups.get(key);
      const sec = el("div", "", "issues-group");
      const h = el("div", "", "issues-case");
      if (key) h.append(el("span", `TC-${key}`, "mid"), el("span", (g.title || "(no title)").replace(/^TC-\d+\s*[:.\-–]\s*/i, "")));
      else h.appendChild(el("span", "Whole plan"));
      sec.appendChild(h);
      g.items.sort((a, b) => (a.severity === "error" ? 0 : 1) - (b.severity === "error" ? 0 : 1)).forEach((i) => {
        const bad = i.severity === "error";
        const row = el("div", "", "issue " + (bad ? "bad" : "warn"));
        row.append(el("span", bad ? "Problem" : "Check", "tag " + (bad ? "bad" : "warn")), el("span", cap(i.detail || i.message)));
        sec.appendChild(row);
      });
      box.appendChild(sec);
    });
  }
  function renderTrail(g) {
    const box = $("trail");
    box.replaceChildren(trailTable(g, "plan"));
    if (g.dropped && g.dropped.length) {
      const d = document.createElement("div");
      d.className = "usage"; d.style.color = "#b45309";
      d.textContent = `Not in the new plan any more: ${g.dropped.map((t) => `"${t}"`).join(", ")}. ` +
        "If you still need a case, add it again or restore the older version (History).";
      box.appendChild(d);
    }
    if (g.left_out && g.left_out.length) {
      const d = document.createElement("div");
      d.className = "usage"; d.style.color = "#b45309";
      d.textContent = `Left out of the plan: ${g.left_out.join(", ")} (no unique locator in the scan, so no test could use them).`;
      box.appendChild(d);
    }
    $("trailBox").hidden = false;
  }

  // ---------------------------------------------------------------- actions
  async function generate(force, keepCases = false) {
    if (!current) return;
    if (stale && !(await askConfirm("The current plan was built on another scan. Generating creates a new plan for this scan; " +
                          "the old one stays in the version history.", { title: "Create a new plan for this scan?", ok: "Create plan", warn: true }))) return;
    if (!stale && planVersion !== null) {
      const lose = [];
      if (savedSnapshot !== null && snapshot() !== savedSnapshot) lose.push("your unsaved edits are lost");
      if (approvedVersion === planVersion) lose.push(`the approval of v${planVersion} no longer applies to the new plan`);
      if (lose.length && !(await askConfirm(`The model writes a new plan that replaces v${planVersion} on screen. Earlier versions stay in the history.`,
                                  { title: `Replace plan v${planVersion}?`, ok: "Replace", warn: true,
                                    list: lose.map((x) => x[0].toUpperCase() + x.slice(1)) }))) return;
    }
    collectAnswers();
    $("planGenerate").disabled = true; $("planRegen").disabled = true;
    inlineStatus("planStatus", "", "Generating the test plan…", "The model writes it, then Python checks it (10-60 s per call).");
    try {
      const s = await api(`${base()}/plan/generate`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ requirements: $("requirements").value.trim(), answers, force, keep_cases: keepCases }),
      });
      renderState(s);
      renderTrail(s.generation);
      const n = plural(((s.plan || {}).cases || []).length, "case");
      if (s.generation.reused) inlineStatus("planStatus", "ok", `Plan v${s.version} reused`, `· ${n} · the same request was answered before, so no model call and no tokens were needed.`);
      else inlineStatus("planStatus", "ok", `Plan v${s.version} ready`, `· ${n} · review and edit them below, then approve (G2).`);
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
    } catch (e) {
      inlineStatus("planStatus", "error", "Could not generate the plan:", e.message);
    } finally {
      $("planGenerate").disabled = false; $("planRegen").disabled = false;
    }
  }
  async function save() {
    const s = await api(`${base()}/plan`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(collect()) });
    renderState(s);
    return s;
  }

  $("planGenerate").addEventListener("click", () => generate(false));
  $("planRegen").addEventListener("click", () => generate(true, true));   // keep the current cases, apply the answers
  $("addCase").addEventListener("click", () => addRow({ type: "positive", basis: "requirement" }));
  $("planSave").addEventListener("click", async () => {
    try { const s = await save(); say("planSaveStatus", `Saved as v${s.version}.`, "ok"); }
    catch (e) { say("planSaveStatus", `Could not save: ${e.message}`, "error"); }
  });
  $("planApprove").addEventListener("click", async () => {
    try {
      const s = await save();                               // approve exactly what is on screen
      if (!s.can_approve) { say("planSaveStatus", "Fix the problems listed above before approving.", "error"); return; }
      const open = questions.filter((q) => !answers[q]);
      if (open.length && !(await askConfirm(`${plural(open.length, "question")} for you ${open.length === 1 ? "is" : "are"} still unanswered, ` +
                                  "so the plan may rest on guesses there:", { title: "Approve with open questions?", ok: "Approve anyway", warn: true, list: open }))) return;
      const assumed = s.plan.cases.filter((c) => c.basis === "assumption").length;
      if (assumed && !(await askConfirm(`${plural(assumed, "case")} still rest${assumed === 1 ? "s" : ""} on an assumption, not on the page or your requirements.`,
                                  { title: "Approve anyway?", ok: "Approve anyway", warn: true }))) return;
      const r = await api(`${base()}/plan/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: s.version }) });
      renderState(r);
      say("planSaveStatus", `Approved v${r.version} · ${niceTime((r.approval || {}).approved_at)}`, "ok");
      if (window.onPlanChanged) window.onPlanChanged();
      // gate G2 passed: move on to the Code step and say what happens there (as Inspect does after Save)
      setStatus(`Test plan v${r.version} approved (G2). Next: generate the code. Python writes the page object from the ` +
                "scanned locators, the model writes one test per case, and you review it and approve execution (G3).", "ok");
      if (window.showStep) window.showStep("code");
    } catch (e) { say("planSaveStatus", `Could not approve: ${e.message}`, "error"); }
  });
})();
