// Generated code UI (Phase 2, step 2d: code review + gate G3). Uses $, api and `current` from index.html.
// Code, page data and model text are always written with textContent / .value, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (id, text, kind) => { const n = $(id); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };
  let shown = {};   // file name -> version currently on screen

  const WHO = {
    page: "Written by Python from locators verified in the scan. A labeled section at the end holds the model's checked helpers, if any.",
    tests: "Written by the model from the approved plan, then checked by Python. The header and imports are added by Python.",
  };

  function resetUi() {
    shown = {};
    $("codeArea").hidden = true; $("codeTrailBox").hidden = true; $("codeFiles").replaceChildren();
    say("codeStatus", ""); say("codeSaveStatus", "");
  }

  async function load() {
    resetUi();
    if (!current) return;
    try { render(await api(`${base()}/code`)); } catch (e) { /* no code yet */ }
  }
  window.onPlanChanged = load;   // plan.js calls this when a scan is opened or the plan is approved

  function render(s) {
    if (!s.exists) return;
    $("codeArea").hidden = false;
    const box = $("codeFiles");
    box.replaceChildren();
    shown = {};
    s.files.forEach((f) => {
      shown[f.name] = f.version;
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
    if (s.plan_outdated) notes.push("The approved test plan changed after this code was generated. Generate the code again before approving execution.");
    $("codeBanner").hidden = notes.length === 0;
    $("codeBanner").textContent = notes.join(" ");
    $("codeSave").disabled = s.stale;
    $("codeApprove").disabled = s.stale;

    const issues = $("codeIssues");
    issues.replaceChildren();
    if (!s.issues.length) { issues.textContent = "All checks passed: syntax, verified locators, one test per approved case, assertions present, nothing that could hide a failure."; issues.style.color = "#15803d"; }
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

  async function generate(force) {
    if (!current) return;
    $("codeGenerate").disabled = true; $("codeRegen").disabled = true;
    say("codeStatus", "Writing the page object, asking the model for the tests, then checking them...");
    try {
      const s = await api(`${base()}/code/generate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ force }) });
      render(s);
      renderTrail(s.generation);
      say("codeStatus", s.generation.reused ? "Reused an earlier identical result." : "Code ready. Review it below.", "ok");
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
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
    return s;
  }

  $("codeGenerate").addEventListener("click", () => generate(false));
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
    } catch (e) { say("codeSaveStatus", `Could not approve: ${e.message}`, "error"); }
  });
})();
