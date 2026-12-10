// Test runs UI (Phase 2, steps 3 and 4): run approved code, show pass/fail, failure details, screenshot and video;
// then the tester's feedback -> the model revises one test -> review + approve (code card) -> rerun.
// Uses $, api, current, diffView and trailLines from index.html. Everything is written with textContent, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (text, kind) => { const n = $("runStatus"); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };
  const media = (run, path) => `/api/runs/${encodeURIComponent(run.run_id)}/media/${path.split("/").map(encodeURIComponent).join("/")}`;
  const COLORS = { passed: "#dcfce7;color:#166534", failed: "#fee2e2;color:#991b1b", error: "#fee2e2;color:#991b1b", skipped: "#e2e8f0;color:#334155" };
  const KIND_COLOR = { passed: "#166534", different_result: "#b45309", site_unreachable: "#475569" };
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  let rerunCases = [];

  async function loadPast(selectId) {
    const sel = $("runPast");
    sel.replaceChildren(new Option("Earlier runs...", ""));
    if (!current) return;
    try {
      const runs = await api(`${base()}/runs`);
      runs.forEach((r) => {
        const s = r.summary || {};
        const only = r.selected_cases ? ` | only ${r.selected_cases.join(", ")}` : "";
        sel.appendChild(new Option(`${r.run_id} | ${r.status} | ${s.passed || 0} passed, ${(s.failed || 0) + (s.error || 0)} failed${only}`, r.run_id));
      });
      if (selectId) sel.value = selectId;
    } catch (e) { /* no runs */ }
  }

  // "Application bugs recorded": real failures stay visible across runs (the brief).
  async function loadBugs() {
    $("runBugs").hidden = true;
    if (!current) return;
    try {
      const bugs = await api(`${base()}/bugs`);
      const list = $("runBugsList");
      list.replaceChildren();
      bugs.forEach((b) => {
        const row = el("div", "", "font-size:13px;margin:6px 0;padding-top:6px;border-top:1px solid #fecaca");
        row.appendChild(el("div", `${b.case_id}: expected "${b.expected}", the page showed ${b.actual === "(nothing)" ? "nothing" : `"${b.actual}"`}`, "font-weight:600"));
        row.appendChild(el("div", `Recorded ${b.at.slice(0, 19).replace("T", " ")} UTC in run ${b.run_id}${b.note ? ` | note: ${b.note}` : ""}`, "color:#475569"));
        const links = el("div");
        [["screenshot", b.screenshot], ["video", b.video]].forEach(([label, path]) => {
          if (!path) return;
          const a = el("a", label, "margin-right:10px"); a.href = media({ run_id: b.run_id }, path); a.target = "_blank";
          links.appendChild(a);
        });
        row.appendChild(links);
        list.appendChild(row);
      });
      $("runBugsTitle").textContent = `Application bugs recorded (${bugs.length})`;
      $("runBugs").hidden = bugs.length === 0;
    } catch (e) { /* no runs */ }
  }

  // "Rerun changed tests": tests whose approved code, or a page-object locator they use, changed since the last run.
  async function refreshRerun() {
    $("runRevised").hidden = true; rerunCases = [];
    if (!current) return;
    try {
      const r = await api(`${base()}/rerun-candidates`);
      rerunCases = r.cases;
      $("runRevised").hidden = rerunCases.length === 0;
      $("runRevised").textContent = `Rerun changed tests (${rerunCases.join(", ")})`;
    } catch (e) { /* no code yet */ }
  }
  window.onCodeChanged = refreshRerun;          // code.js calls this after a save, approval, generation or update

  const previous = window.onPlanChanged;        // chain after code.js: reload runs when a scan is opened
  window.onPlanChanged = function () {
    if (previous) previous();
    $("runArea").hidden = true; $("runRevision").hidden = true; say("");
    loadPast();
    refreshRerun();
    loadBugs();
  };

  function cell(tr, content) {
    const td = document.createElement("td");
    td.style.verticalAlign = "top";
    if (typeof content === "string") td.textContent = content; else if (content) td.appendChild(content);
    tr.appendChild(td);
    return td;
  }
  function el(tag, text, css) {
    const n = document.createElement(tag);
    if (text) n.textContent = text;
    if (css) n.style.cssText = css;
    return n;
  }
  function button(text, secondary, onClick) {
    const b = el("button", text, "padding:4px 10px;font-size:12px;margin:4px 4px 0 0");
    if (secondary) b.className = "secondary";
    b.addEventListener("click", () => onClick(b));
    return b;
  }

  // ---------------------------------------------------------------- review column: Python's reading + the tester's choices
  function reviewCell(run, t) {
    const d = t.diagnosis || {};
    const box = el("div", "", "max-width:360px;font-size:12.5px");
    if (d.kind && d.kind !== "passed") {
      box.appendChild(el("div", d.label, `font-weight:600;color:${KIND_COLOR[d.kind] || "#991b1b"}`));
      box.appendChild(el("div", d.explain, "color:#475569;margin:2px 0 4px"));
    }
    if (t.known_bug) {
      box.appendChild(el("div", `Already recorded as an application bug in run ${t.known_bug.run_id}` +
        `${t.known_bug.note ? ` (${t.known_bug.note})` : ""}: the website still behaves the same way.`, "color:#991b1b;margin:2px 0 4px"));
    }
    if (t.case_id) box.appendChild(button("Run only this test", true, (b) => startRun([t.case_id], b)));
    (run.feedback || []).filter((f) => f.case_id === t.case_id).forEach((f) => {
      const text = f.action === "app_bug"
        ? `Marked as an application bug at ${f.at.slice(0, 19)} UTC${f.note ? `: ${f.note}` : ""}. The test was kept unchanged.`
        : `Feedback at ${f.at.slice(0, 19)} UTC: "${f.feedback || "(none)"}" -> ` +
          (f.saved_version ? `revised test saved as v${f.saved_version}`
            : f.refused ? "refused: it would change what the approved case checks, so the test stays as approved"
            : (f.passed_checks ? "the model kept the test unchanged" : "revision rejected by the checks"));
      box.appendChild(el("div", text, "color:#1d4ed8;margin:2px 0"));
    });
    if (!d.can_revise || !t.case_id) return box;

    const holder = t.outcome === "passed" ? el("details") : box;
    if (t.outcome === "passed") {
      holder.appendChild(el("summary", "Give feedback on this test"));
      box.appendChild(holder);
    }
    const fb = el("textarea", "", "min-height:48px;font-size:12.5px;margin-top:4px");
    fb.maxLength = 1000;
    fb.placeholder = t.outcome === "passed" ? "What should change in this test?" : "Optional: what is wrong with the test? (e.g. it never types the password)";
    holder.appendChild(fb);
    const actions = el("div");
    if (d.possible_bug) {
      actions.appendChild(button("Mark as application bug", false, (b) => markBug(run, t, fb.value, b)));
      actions.appendChild(button("Change the expected result in the plan", true, () => {
        $("planCard").scrollIntoView({ behavior: "smooth" });
        say(`Edit ${t.case_id}'s expected result in the test plan, save and approve it, then click "Update code to the new plan" in the code section.`, "");
      }));
      actions.appendChild(button("Revise the test anyway", true, (b) => reviseTest(run, t, fb.value, b)));
    } else {
      actions.appendChild(button("Revise this test", false, (b) => reviseTest(run, t, fb.value, b)));
    }
    holder.appendChild(actions);
    return box;
  }

  async function markBug(run, t, note, b) {
    if (!confirm(`Record ${t.case_id} as a real application bug? The test stays unchanged, so it keeps failing until the website is fixed.`)) return;
    b.disabled = true;
    try {
      render(await post(`/api/runs/${encodeURIComponent(run.run_id)}/verdict`, { case_id: t.case_id, note: note.trim() }));
      loadBugs();
      say(`${t.case_id} recorded as an application bug, with its expected and actual result, screenshot and video.`, "ok");
    } catch (e) { say(`Could not record it: ${e.message}`, "error"); b.disabled = false; }
  }

  async function reviseTest(run, t, feedback, b) {
    if (t.outcome === "passed" && !feedback.trim()) { say("Write what should change in this test first.", "error"); return; }
    b.disabled = true;
    say(`Asking the model to revise ${t.case_id} only, then checking it (the approved expected results are frozen)...`);
    try {
      const r = await post(`/api/runs/${encodeURIComponent(run.run_id)}/revise`, { case_id: t.case_id, feedback: feedback.trim() });
      showRevision(r);
      render(await api(`/api/runs/${encodeURIComponent(run.run_id)}`));
      if (r.saved) {
        say(`Revised ${t.case_id} saved as v${r.saved.version}. Review it in the code section and approve execution, then click "Rerun changed tests".`, "ok");
        if (window.reloadCode) window.reloadCode();
      } else {
        say(r.refused ? "Your feedback asked for something the approved case does not allow (see the refused attempt below). " +
            "The test stays as approved. To check something new or different, change the case in the test plan first (gate G2)." :
          r.revision.passed ? "The model kept the test unchanged (the approved checks stay as they are). If the plan is wrong, change the expected result in the plan." :
          "The revision did not pass every check, so it was NOT saved. The approved test is unchanged. See the problems below.", r.revision.passed ? "" : "error");
      }
      if (typeof loadCalls === "function") loadCalls(current.inspection_id);
      refreshRerun();
    } catch (e) { say(`Could not revise: ${e.message}`, "error"); }
    finally { b.disabled = false; }
  }

  function showRevision(r) {
    const box = $("runRevision");
    box.replaceChildren();
    const v = r.revision;
    box.appendChild(el("strong", `Revision of ${v.case_id}: ${r.saved ? `saved as tests v${r.saved.version}` : "not saved"}`));
    box.appendChild(trailLines(v, "Revision"));
    if (r.diff && r.diff.diff) {
      box.appendChild(el("div", `Change (+${r.diff.added} / -${r.diff.removed} lines):`, "font-size:13px;margin-top:6px"));
      box.appendChild(diffView(r.diff.diff));
    } else if (!r.saved && v.passed) {
      box.appendChild(el("div", r.refused
        ? "The refused attempt is listed above with its problems. The model's final answer is the approved test, unchanged:"
        : "The model's answer is the approved test, unchanged:", "font-size:13px;margin-top:6px"));
      box.appendChild(el("pre", v.function));
    } else if (!r.saved) {
      box.appendChild(el("div", "Best attempt (rejected, shown for transparency):", "font-size:13px;margin-top:6px"));
      box.appendChild(el("pre", v.function));
      v.issues.forEach((i) => box.appendChild(el("div", `${i.severity === "error" ? "Problem" : "Check"}: ${i.message}`,
        `font-size:13px;color:${i.severity === "error" ? "#b91c1c" : "#b45309"}`)));
    }
    box.hidden = false;
  }

  // ---------------------------------------------------------------- results table
  function render(run) {
    $("runArea").hidden = false;
    const s = run.summary || {};
    $("runMeta").textContent = `Run ${run.run_id}: ${run.status}${run.selected_cases ? ` (only ${run.selected_cases.join(", ")})` : ""} | ` +
      `${s.passed || 0} passed, ${s.failed || 0} failed, ${s.error || 0} errors | ` +
      Object.entries(run.versions || {}).map(([n, v]) => `${n} v${v}`).join(", ") + ` | plan v${run.plan_version}`;
    $("runTiming").textContent = run.execution_time_s !== undefined
      ? `Browser/test execution time: ${run.execution_time_s} s (separate from model response time; slow motion ${run.slow_mo_ms} ms per action)`
      : (run.message || "");
    const blocked = run.blocked_requests || [];
    $("runBlocked").hidden = blocked.length === 0;
    $("runBlocked").textContent = `Blocked ${blocked.length} request(s) to other sites (only the inspected site is allowed): ${blocked.slice(0, 5).join(", ")}`;

    const box = $("runResults");
    box.replaceChildren();
    (run.collection_errors || []).forEach((e) => box.appendChild(el("pre", e, "color:#b91c1c;white-space:pre-wrap;font-size:12px")));
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Case", "Test", "Result", "Time", "Failure details", "Final screenshot", "Video", "Review"].forEach((h) => head.appendChild(el("th", h)));
    table.appendChild(head);
    (run.tests || []).forEach((t) => {
      const tr = document.createElement("tr");
      cell(tr, t.case_id || "-");
      cell(tr, t.nodeid.split("::").pop());
      cell(tr, el("span", t.outcome.toUpperCase(), `padding:2px 8px;border-radius:10px;font-size:12px;background:${COLORS[t.outcome] || COLORS.skipped}`));
      cell(tr, `${t.duration_s} s`);
      if (t.message) {
        const d = el("details");
        d.append(el("summary", t.message.split("\n")[0].slice(0, 160)), el("pre", t.details || t.message, "white-space:pre-wrap;font-size:12px;max-width:520px"));
        cell(tr, d);
      } else cell(tr, "");
      if (t.screenshot) {
        const a = document.createElement("a"); a.href = media(run, t.screenshot); a.target = "_blank";
        const img = document.createElement("img"); img.src = a.href; img.style.cssText = "width:200px;border:1px solid #cbd5e1";
        a.appendChild(img); cell(tr, a);
      } else cell(tr, "-");
      if (t.video) {
        const v = document.createElement("video"); v.src = media(run, t.video); v.controls = true; v.preload = "metadata";
        v.style.width = "260px"; cell(tr, v);
      } else cell(tr, "-");
      cell(tr, reviewCell(run, t));
      table.appendChild(tr);
    });
    box.appendChild(table);
  }

  async function startRun(cases, button) {
    if (!current) return;
    const what = cases ? `only ${cases.join(", ")}` : "all approved tests";
    if (!confirm(`Run ${what} now? A browser window will open and the tests will run in it.`)) return;
    button.disabled = true;
    say("Running... watch the browser window. Each test is recorded.");
    try {
      const run = await post(`${base()}/runs`, cases ? { cases } : {});
      render(run);
      const s = run.summary || {};
      say(run.status === "finished" ? `Finished: ${s.passed || 0} passed, ${(s.failed || 0) + (s.error || 0)} failed.` : run.message, run.status === "finished" ? "ok" : "error");
      loadPast(run.run_id);
      refreshRerun();
    } catch (e) {
      say(`Could not run: ${e.message}`, "error");
    } finally {
      button.disabled = false;
    }
  }

  $("runStart").addEventListener("click", () => startRun(null, $("runStart")));
  $("runRevised").addEventListener("click", () => startRun(rerunCases, $("runRevised")));
  $("runPast").addEventListener("change", async (e) => {
    if (!e.target.value) return;
    try { render(await api(`/api/runs/${encodeURIComponent(e.target.value)}`)); } catch (err) { say(err.message, "error"); }
  });
})();
