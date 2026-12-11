// Generated code UI (Phase 2, step 2d: code review + gate G3). Uses $, api and `current` from index.html.
// Code, page data and model text are always written with textContent / .value, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  // a short coloured message next to the buttons (same look as on the Plan step)
  const say = (id, text, kind) => { const n = $(id); n.textContent = text && kind === "ok" ? "✓ " + text : text;
    n.className = "small grow" + (text && kind ? " sel-note " + kind : ""); n.style.color = ""; };
  const SOURCE = { user: "Edited by you", python: "Written by Python", model: "Written by the model", restore: "Restored", repair: "Repaired" };
  const chipEl = (t, kind) => { const c = document.createElement("span"); c.className = "chip" + (kind ? " " + kind : ""); c.textContent = t; return c; };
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
    inlineStatus("codeStatus"); say("codeSaveStatus", "");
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
      const top = document.createElement("div"); top.className = "file-head";
      const title = document.createElement("span"); title.className = "file-name"; title.textContent = f.name;
      top.append(title, chipEl(`v${f.version}`), chipEl(SOURCE[f.source] || f.source),
                 chipEl(f.name.startsWith("pages/") ? "Page Object" : "tests"));
      const who = document.createElement("div");
      who.className = "usage"; who.style.margin = "0 0 6px";
      who.textContent = f.name.startsWith("pages/") ? WHO.page : WHO.tests;
      head.append(top, who);
      const cb = codeBox(f.name, f.content);          // codebox.js: coloured, numbered, still a textarea inside
      cb.ta.dataset.name = f.name;
      box.append(head, cb.box);
    });
    $("codeMeta").textContent = "Generated code";
    const chips = $("codeChips"); chips.replaceChildren();
    chips.append(chipEl(`built from test plan v${s.meta.plan_version}`), chipEl(plural(s.files.length, "file")));
    const tests = s.files.find((f) => !f.name.startsWith("pages/"));
    const m = tests && /(\d+) call\(s\), best attempt #(\d+), (\d+) problem\(s\) left/.exec(tests.note || "");
    if (tests && /^Reused/.test(tests.note || "")) chips.append(chipEl("reused · 0 tokens this time", "ok"));
    if (m) chips.append(chipEl(plural(+m[1], "model call")), chipEl(`best attempt #${m[2]}`),
                        chipEl(+m[3] ? `${plural(+m[3], "problem")} left` : "✓ No problems left", +m[3] ? "bad" : "ok"));
    const badge = $("codeBadge");
    badge.className = "appr " + (s.approval ? "ok" : "pending");
    badge.textContent = s.approval ? `✓ Execution approved · ${niceTime(s.approval.approved_at)}` : "Pending approval (G3)";
    badge.style.cssText = "";
    if (s.trail) renderTrail(s.trail); else $("codeTrailBox").hidden = true;    // the kept trail of the last generation

    const notes = [];
    if (s.stale) notes.push(`This code belongs to another scan (made ${scanTime(s.meta.inspection_id)}), so it is read-only here. Open that scan, or run maintenance to move it to this scan.`);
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
    const h = document.createElement("h3"); h.textContent = "Python's checks"; issues.appendChild(h);
    const list = document.createElement("ul"); list.className = "check-list";
    const item = (tagText, tagKind, text) => { const li = document.createElement("li"); li.className = "issue " + tagKind; const t = document.createElement("span");
      t.className = "tag " + tagKind; t.textContent = tagText; const x = document.createElement("span"); x.textContent = text;
      li.append(t, x); list.appendChild(li); };
    if (!s.issues.length) {
      ["Every locator was verified in the scan",
       "One test per approved case, typing its exact values and checking its exact texts",
       "A check for every expected result",
       "Nothing that could skip, weaken or hide a check"].forEach((t) => item("Passed", "ok", t));
    }
    s.issues.forEach((i) => item(i.severity === "error" ? "Problem" : "Check", i.severity === "error" ? "bad" : "warn", i.message));
    issues.appendChild(list);
  }

  function renderTrail(g) {
    const box = $("codeTrail");
    box.replaceChildren(trailTable(g, "code"));
    const sum = box.querySelector(".trail-sum");
    if (sum) {
      const c = document.createElement("span"); c.className = "chip";
      c.textContent = (g.helpers || []).length ? `helpers from the model: ${g.helpers.join(", ")}` : "no helpers from the model";
      sum.appendChild(c);
    }
    $("codeTrailBox").hidden = false;
  }

  function unsavedEdits() {
    return [...document.querySelectorAll("#codeFiles textarea")].some((ta) => ta.value !== loaded[ta.dataset.name]);
  }

  async function generate() {
    if (!current) return;
    // one click must not silently replace approved or edited code (earlier versions stay in the history)
    const lost = [];
    // (Generate on an unchanged plan reuses the earlier result: same code, the approval stays. To change a test the
    // tester revises it (Run step) or edits it; a cached result is only reused if it still passes every check.)
    if (approvedNow && planOutdated) lost.push(`the execution approval of the code on screen no longer applies`);
    if (unsavedEdits()) lost.push("your unsaved edits are lost");
    if (lost.length && !(await askConfirm("New code replaces the code on screen. Earlier versions stay in the history.",
        { title: "Replace the code on screen?", ok: "Replace", warn: true, list: lost.map((x) => x[0].toUpperCase() + x.slice(1)) }))) return;
    $("codeGenerate").disabled = true;
    inlineStatus("codeStatus", "", "Generating the code…", "Python writes the page object, the model writes the tests, then Python checks them (10-60 s).");
    try {
      const s = await api(`${base()}/code/generate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
      render(s);
      renderTrail(s.generation);
      const testsFile = (s.files || []).find((f) => !f.name.startsWith("pages/")) || {};
      const n = plural(((testsFile.content || "").match(/^def test_/gm) || []).length, "test");
      if (s.generation.reused) inlineStatus("codeStatus", "ok", "Code reused", `· ${n} · the same plan was coded before, so no model call and no tokens were needed.`);
      else inlineStatus("codeStatus", "ok", "Code ready", `· ${n} · review both files below, then approve execution (G3).`);
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
      changed();
    } catch (e) {
      inlineStatus("codeStatus", "error", "Could not generate the code:", e.message);
    } finally {
      $("codeGenerate").disabled = false;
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
    inlineStatus("codeStatus", "", "Updating the code to the new plan…", "Only changed or new cases go to the model.");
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
      if (s.updated) inlineStatus("codeStatus", "ok", "Code updated to the new plan", "· review the change, then approve execution (G3).");
      else inlineStatus("codeStatus", "error", "Nothing was changed:", "the model could not write tests that pass every check. See the problems in the trail, or try again.");
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
      changed();
    } catch (e) {
      inlineStatus("codeStatus", "error", "Could not update:", e.message);
    } finally {
      $("codeUpdate").disabled = false;
    }
  }

  $("codeGenerate").addEventListener("click", () => generate());
  $("codeUpdate").addEventListener("click", updateToPlan);
  $("codeSave").addEventListener("click", async () => {
    try { await save(); say("codeSaveStatus", "Saved. Checks ran again on your edits.", "ok"); }
    catch (e) { say("codeSaveStatus", `Could not save: ${e.message}`, "error"); }
  });
  $("codeApprove").addEventListener("click", async () => {
    try {
      const s = await save();                                   // approve exactly what is on screen
      if (!s.can_approve) { say("codeSaveStatus", "Fix the problems listed above before approving execution.", "error"); return; }
      const warnings = s.issues.filter((i) => i.severity === "warning").length;
      if (warnings && !(await askConfirm(`${plural(warnings, "check")} in "Python's checks" need your attention.`,
          { title: "Approve execution anyway?", ok: "Approve anyway", warn: true }))) return;
      const r = await api(`${base()}/code/approve`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ versions: shown }) });
      render(r);
      say("codeSaveStatus", `Execution approved · ${niceTime((r.approval || {}).approved_at)}`, "ok");
      changed();
      // gate G3 passed: move on to the Run step and say what happens there
      setStatus("Execution approved (G3). Next: run the approved tests. They run in a real browser with a video of every " +
                "test; Python then explains each failure: a broken test, or a possible bug in the website.", "ok");
      if (window.showStep) window.showStep("run");
    } catch (e) { say("codeSaveStatus", `Could not approve: ${e.message}`, "error"); }
  });
})();
