// Test plan UI (Phase 2, part 1). Uses $, api and `current` from the main script in index.html.
// Everything from the page or the model is written with textContent / .value, never innerHTML.
(function () {
  const TYPES = ["positive", "negative", "boundary", "ui"];
  const BASES = ["observed", "requirement", "tester_answer", "assumption"];
  let planVersion = null;     // version of the plan currently shown
  let questions = [];         // clarifying questions from the model
  let answers = {};           // question text -> tester's answer
  let elements = {};          // element_id -> {name, tag, locator}, looked up in the scan the plan was built on
  let stale = false;          // true = the plan belongs to a different scan than the one on screen

  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (id, text, kind) => { const n = $(id); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };

  function resetUi() {
    planVersion = null; questions = []; answers = {}; elements = {}; stale = false;
    $("staleBanner").hidden = true; $("planScanNote").hidden = true;
    $("requirements").value = "";
    $("planRows").replaceChildren();
    // the answer boxes must go too: collectAnswers() reads every box, hidden or not, and would carry the
    // previous page's answers into this page's plan
    $("questions").replaceChildren();
    $("planArea").hidden = true; $("questionBox").hidden = true; $("trailBox").hidden = true;
    say("planStatus", ""); say("planSaveStatus", "");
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
    questions.forEach((q) => {
      const wrap = document.createElement("div");
      wrap.style.marginBottom = "8px";
      const label = document.createElement("div"); label.textContent = q; label.style.fontSize = "14px";
      const input = document.createElement("input");
      input.type = "text"; input.maxLength = 500; input.value = answers[q] || ""; input.dataset.q = q;
      input.style.cssText = "width:100%;padding:6px;border:1px solid #b8c2cc;border-radius:6px";
      wrap.append(label, input); box.appendChild(wrap);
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
      ? `This plan was built on another scan (${s.plan_inspection_id}). Element ids like el_4 only mean something on that scan, ` +
        "so the plan is read-only here. Open that scan to edit or approve it, or run maintenance to move it to this scan."
      : "";
    $("planScanNote").hidden = !s.old_scan;
    $("planScanNote").textContent = s.old_scan ? OLD_SCAN_NOTE : "";
    ["planSave", "planApprove", "addCase"].forEach((id) => { $(id).disabled = stale; });
    $("requirements").value = s.plan.requirements || $("requirements").value;
    answers = { ...(s.plan.answers || {}) };
    questions = [...Object.keys(answers), ...(s.plan.questions || [])].filter((q, i, a) => a.indexOf(q) === i);
    renderQuestions();
    $("planRows").replaceChildren();
    s.plan.cases.forEach(addRow);
    $("planArea").hidden = false;
    $("planMeta").textContent = `Test plan v${s.version} (${s.source}) | ${s.plan.cases.length} case(s) | ${s.note}`;
    const badge = $("approvalBadge");
    badge.textContent = s.approval ? `APPROVED v${s.approval.plan_version} at ${s.approval.approved_at.slice(0, 19)} UTC` : "Not approved";
    badge.style.cssText = `padding:2px 8px;border-radius:10px;font-size:12px;background:${s.approval ? "#dcfce7;color:#166534" : "#fee2e2;color:#991b1b"}`;
    renderIssues(s.issues);
    approvedVersion = s.approval ? s.approval.plan_version : null;
    savedSnapshot = snapshot();
  }
  function renderIssues(issues) {
    const box = $("planIssues");
    box.replaceChildren();
    issues.forEach((i) => {
      const d = document.createElement("div");
      d.textContent = `${i.severity === "error" ? "Problem" : "Check"}: ${i.message}`;
      d.style.color = i.severity === "error" ? "#b91c1c" : "#b45309";
      box.appendChild(d);
    });
  }
  function renderTrail(g) {
    const box = $("trail");
    box.replaceChildren();
    if (g.reused) {
      box.textContent = "Reused an identical earlier result: no model call was made and no tokens were used.";
    } else {
      g.attempts.forEach((a) => {
        const d = document.createElement("div");
        d.style.cssText = "font-size:13px;margin:4px 0";
        if (a.model_error) { d.textContent = `Attempt ${a.attempt}: model error (${a.model_error}). Kept the best earlier plan.`; }
        else {
          const errs = a.issues.filter((i) => i.severity === "error");
          d.textContent = `Attempt ${a.attempt}${a.attempt === g.best_attempt ? " (kept)" : ""}: ` +
            (errs.length ? `${errs.length} problem(s) found: ${errs.map((i) => i.message).join(" | ")}` : "no problems found") +
            ` [${(a.response_time_ms / 1000).toFixed(1)} s, ${a.prompt_tokens} in / ${a.completion_tokens} out (${a.token_source})]`;
        }
        box.appendChild(d);
      });
      const t = g.totals;
      const sum = document.createElement("div");
      sum.className = "usage";
      sum.textContent = `${g.passed ? "All checks passed." : "Not every check passed; showing the best attempt so you can fix the rest."} ` +
        `Total: ${t.calls} call(s), ${t.prompt_tokens} in / ${t.completion_tokens} out, ${(t.response_time_ms / 1000).toFixed(1)} s | model: ${g.model} | scope: ${g.scope}`;
      box.appendChild(sum);
    }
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
    if (stale && !confirm("The current plan was built on another scan. Generating creates a NEW plan for this scan " +
                          "(the old one stays in the version history). Continue?")) return;
    if (!stale && planVersion !== null) {
      const lose = [];
      if (savedSnapshot !== null && snapshot() !== savedSnapshot) lose.push("your unsaved edits are lost");
      if (approvedVersion === planVersion) lose.push(`the approval of v${planVersion} no longer applies to the new plan`);
      if (lose.length && !confirm(`The model writes a NEW plan that replaces v${planVersion} on screen: ${lose.join(", and ")}. ` +
                                  "Earlier versions stay in the history. Continue?")) return;
    }
    collectAnswers();
    $("planGenerate").disabled = true; $("planRegen").disabled = true;
    say("planStatus", "Asking the model, then checking its plan (free models can take 10-60 s per call)...");
    try {
      const s = await api(`${base()}/plan/generate`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ requirements: $("requirements").value.trim(), answers, force, keep_cases: keepCases }),
      });
      renderState(s);
      renderTrail(s.generation);
      say("planStatus", s.generation.reused ? "Reused an earlier identical result." : `Plan ready (v${s.version}). Review and edit it below.`, "ok");
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
    } catch (e) {
      say("planStatus", `Could not generate: ${e.message}`, "error");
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
      if (open.length && !confirm(`${open.length} question(s) for you are still unanswered:\n\n- ${open.join("\n- ")}\n\n` +
                                  "The plan may rest on guesses there. Approve anyway?")) return;
      const assumed = s.plan.cases.filter((c) => c.basis === "assumption").length;
      if (assumed && !confirm(`${assumed} case(s) still rest on an assumption. Approve anyway?`)) return;
      const r = await api(`${base()}/plan/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version: s.version }) });
      renderState(r);
      say("planSaveStatus", `Approved v${r.version}.`, "ok");
      if (window.onPlanChanged) window.onPlanChanged();
    } catch (e) { say("planSaveStatus", `Could not approve: ${e.message}`, "error"); }
  });
})();
