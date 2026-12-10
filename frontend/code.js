// Generated code UI (Phase 2, step 2d: code review + gate G3). Uses $, api and `current` from index.html.
// Code, page data and model text are always written with textContent / .value, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (id, text, kind) => { const n = $(id); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };
  let shown = {};   // file name -> version currently on screen
  let loaded = {};  // file name -> content as loaded (to notice unsaved edits)
  let approvedNow = false, planOutdated = false;

  const WHO = {
    page: "Written by Python from locators verified in the scan. A labeled section at the end holds the model's checked helpers, if any.",
    tests: "Written by the model from the approved plan, then checked by Python. The header and imports are added by Python.",
  };

  function resetUi() {
    shown = {}; loaded = {}; approvedNow = false; planOutdated = false;
    $("codeUpdate").hidden = true; $("codeScanNote").hidden = true;
    $("codeArea").hidden = true; $("codeTrailBox").hidden = true; $("codeFiles").replaceChildren();
    say("codeStatus", ""); say("codeSaveStatus", "");
  }

  async function load() {
    resetUi();
    if (!current) return;
    try { render(await api(`${base()}/code`)); } catch (e) { /* no code yet */ }
  }
  window.onPlanChanged = load;   // plan.js calls this when a scan is opened or the plan is approved
  window.reloadCode = load;      // runs.js calls this after a test was revised
  const changed = () => { if (window.onCodeChanged) window.onCodeChanged(); };   // runs.js updates its rerun button

  function render(s) {
    if (!s.exists) return;
    $("codeArea").hidden = false;
    const box = $("codeFiles");
    box.replaceChildren();
    shown = {}; loaded = {}; approvedNow = !!s.approval; planOutdated = !!s.plan_outdated;
    s.files.forEach((f) => {
      shown[f.name] = f.version; loaded[f.name] = f.content;
      const head = document.createElement("div");
      head.style.cssText = "margin:10px 0 4px;font-size:13px";
      const title = document.createElement("strong");
      const SOURCE = { user: "edited by the tester", python: "written by Python", model: "written by the model", restore: "restored", repair: "repaired" };
      title.textContent = `${f.name}  v${f.version} (${SOURCE[f.source] || f.source})`;
      const who = document.createElement("div");
      who.className = "usage"; who.style.marginTop = "2px";
      who.textContent = f.name.startsWith("pages/") ? WHO.page : WHO.tests;
      head.append(title, who);
      const ta = document.createElement("textarea");
      ta.className = "code"; ta.spellcheck = false; ta.value = f.content; ta.dataset.name = f.name;
      ta.rows = Math.min(40, f.content.split("\n").length + 1);
      box.append(head, ta);
    });
    $("codeMeta").textContent = `Built from test plan v${s.meta.plan_version} on scan ${s.meta.inspection_id}`;
    const badge = $("codeBadge");
    badge.textContent = s.approval ? `EXECUTION APPROVED at ${s.approval.approved_at.slice(0, 19)} UTC` : "Execution not approved";
    badge.style.cssText = `padding:2px 8px;border-radius:10px;font-size:12px;background:${s.approval ? "#dcfce7;color:#166534" : "#fee2e2;color:#991b1b"}`;

    const notes = [];
    if (s.stale) notes.push(`This code belongs to another scan (${s.meta.inspection_id}), so it is read-only here. Open that scan, or run maintenance to move it to this scan.`);
    if (s.plan_unapproved) notes.push("The test plan is not approved right now (it was edited, or maintenance left a case that " +
      "needs a fix). Fix and approve the plan first (gate G2); then \"Update code to the new plan\" appears here.");
    else if (s.plan_outdated) notes.push("The approved test plan changed after this code was generated. Click \"Update code to the new plan\": " +
      "tests of unchanged cases stay exactly as you reviewed them, and the model writes only the changed or new cases.");
    $("codeUpdate").hidden = !(s.plan_outdated && !s.plan_unapproved && !s.stale);
    $("codeScanNote").hidden = !s.old_scan;
    $("codeScanNote").textContent = s.old_scan ? OLD_SCAN_NOTE : "";
    $("codeBanner").hidden = notes.length === 0;
    $("codeBanner").textContent = notes.join(" ");
    $("codeSave").disabled = s.stale;
    $("codeApprove").disabled = s.stale;

    const issues = $("codeIssues");
    issues.replaceChildren();
    if (!s.issues.length) { issues.textContent = "All checks passed: verified locators; one test per approved case that types its exact values and checks its exact texts; a check for every expected result; nothing that could skip, weaken or hide a check."; issues.style.color = "#15803d"; }
    else issues.style.color = "";
    s.issues.forEach((i) => {
      const d = document.createElement("div");
      d.textContent = `${i.severity === "error" ? "Problem" : "Check"}: ${i.message}`;
      d.style.color = i.severity === "error" ? "#b91c1c" : "#b45309";
      issues.appendChild(d);
    });
  }

  function renderTrail(g) {
    const box = $("codeTrail");
    box.replaceChildren();
    if (g.reused) {
      box.textContent = "Reused an identical earlier result: no model call was made and no tokens were used.";
    } else {
      g.attempts.forEach((a) => {
        const d = document.createElement("div");
        d.style.cssText = "font-size:13px;margin:4px 0";
        if (a.model_error) d.textContent = `Attempt ${a.attempt}: model error (${a.model_error}). Kept the best earlier answer.`;
        else {
          const errs = a.issues.filter((i) => i.severity === "error");
          d.textContent = `Attempt ${a.attempt}${a.attempt === g.best_attempt ? " (kept)" : ""}: ` +
            (errs.length ? `${errs.length} problem(s): ${errs.map((i) => i.message).join(" | ")}` : "no problems found") +
            ` [${(a.response_time_ms / 1000).toFixed(1)} s, ${a.prompt_tokens} in / ${a.completion_tokens} out (${a.token_source})]`;
        }
        box.appendChild(d);
      });
      const t = g.totals;
      const sum = document.createElement("div");
      sum.className = "usage";
      sum.textContent = `${g.passed ? "All checks passed." : "Not every check passed; showing the best attempt so you can fix the rest."} ` +
        `Total: ${t.calls} call(s), ${t.prompt_tokens} in / ${t.completion_tokens} out, ${(t.response_time_ms / 1000).toFixed(1)} s | model: ${g.model}` +
        ` | helpers from the model: ${g.helpers.length ? g.helpers.join(", ") : "none"}`;
      box.appendChild(sum);
    }
    $("codeTrailBox").hidden = false;
  }

  function unsavedEdits() {
    return [...document.querySelectorAll("#codeFiles textarea")].some((ta) => ta.value !== loaded[ta.dataset.name]);
  }

  async function generate(force) {
    if (!current) return;
    // one click must not silently replace approved or edited code (earlier versions stay in the history)
    const lost = [];
    // (a plain Generate on an unchanged plan reuses the earlier result: same code, the approval stays)
    if (approvedNow && (force || planOutdated)) lost.push(`the execution approval of the code on screen no longer applies`);
    if (unsavedEdits()) lost.push("your unsaved edits are lost");
    if (lost.length && !confirm(`New code replaces the code on screen: ${lost.join(", and ")}. ` +
        "Earlier versions stay in the history. Continue?")) return;
    $("codeGenerate").disabled = true; $("codeRegen").disabled = true;
    say("codeStatus", "Writing the page object, asking the model for the tests, then checking them...");
    try {
      const s = await api(`${base()}/code/generate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ force }) });
      render(s);
      renderTrail(s.generation);
      say("codeStatus", s.generation.reused ? "Reused an earlier identical result." : "Code ready. Review it below.", "ok");
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
      changed();
    } catch (e) {
      say("codeStatus", `Could not generate: ${e.message}`, "error");
    } finally {
      $("codeGenerate").disabled = false; $("codeRegen").disabled = false;
    }
  }

  async function save() {
    const files = {};
    document.querySelectorAll("#codeFiles textarea").forEach((ta) => { files[ta.dataset.name] = ta.value; });
    const s = await api(`${base()}/code`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ files }) });
    render(s);
    changed();
    return s;
  }

  async function updateToPlan() {
    if (!current) return;
    $("codeUpdate").disabled = true;
    say("codeStatus", "Comparing the old and new plan, then asking the model only for changed cases...");
    try {
      const s = await api(`${base()}/code/update`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const u = s.update, sm = u.summary;
      const box = $("codeTrail");
      box.replaceChildren();
      const what = document.createElement("div");
      what.style.cssText = "font-size:13px;margin:4px 0";
      what.textContent = `Kept as reviewed: ${sm.kept.join(", ") || "none"} | written by the model: ${sm.rewritten.join(", ") || "none"}` +
        (sm.removed_old.length ? ` | tests of deleted cases removed (old numbers): ${sm.removed_old.join(", ")}` : "");
      box.appendChild(what);
      if (u.model_used) box.appendChild(trailLines(u, "Update"));
      else { const n = document.createElement("div"); n.className = "usage"; n.textContent = "No model call was needed (0 tokens)."; box.appendChild(n); }
      if (s.diff && s.diff.diff) box.appendChild(diffView(s.diff.diff));
      $("codeTrailBox").hidden = false;
      render(s);
      if (s.updated) say("codeStatus", "Code updated to the new plan. Review the change, then approve execution.", "ok");
      else say("codeStatus", "The model could not write tests that pass every check, so nothing was changed. See the problems in the trail, or try again.", "error");
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
      changed();
    } catch (e) {
      say("codeStatus", `Could not update: ${e.message}`, "error");
    } finally {
      $("codeUpdate").disabled = false;
    }
  }

  $("codeGenerate").addEventListener("click", () => generate(false));
  $("codeUpdate").addEventListener("click", updateToPlan);
  $("codeRegen").addEventListener("click", () => generate(true));
  $("codeSave").addEventListener("click", async () => {
    try { await save(); say("codeSaveStatus", "Saved. Checks ran again on your edits.", "ok"); }
    catch (e) { say("codeSaveStatus", `Could not save: ${e.message}`, "error"); }
  });
  $("codeApprove").addEventListener("click", async () => {
    try {
      const s = await save();                                   // approve exactly what is on screen
      if (!s.can_approve) { say("codeSaveStatus", "Fix the problems listed above before approving execution.", "error"); return; }
      const warnings = s.issues.filter((i) => i.severity === "warning").length;
      if (warnings && !confirm(`${warnings} check(s) need your attention (see above). Approve execution anyway?`)) return;
      const r = await api(`${base()}/code/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ versions: shown }) });
      render(r);
      say("codeSaveStatus", "Execution approved for exactly these versions.", "ok");
      changed();
    } catch (e) { say("codeSaveStatus", `Could not approve: ${e.message}`, "error"); }
  });
})();
