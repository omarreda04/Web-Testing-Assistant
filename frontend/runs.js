// Test runs UI (Phase 2, steps 3 and 4): run approved code, show pass/fail, failure details, screenshot and video;
// then the tester's feedback -> the model revises one test -> review + approve (code card) -> rerun.
// Uses $, api, current, diffView and trailLines from index.html. Everything is written with textContent, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  // the status box under the buttons (same look as Plan and Code); no kind = working (spinner)
  const say = (text, kind, rest) => inlineStatus("runStatus", kind || "", text, rest);
  const chip = (t, kind) => { const c = document.createElement("span"); c.className = "chip" + (kind ? " " + kind : ""); c.textContent = t; return c; };
  const runLabel = (r) => r.started_at ? niceTime(r.started_at) : r.run_id;
  // runs are named by number per page, oldest = #1, plus what was run: "Run #3 · only TC-2 · tests v2"
  let runNumbers = {};          // run_id -> number
  let shownRun = null;          // the run whose results are on screen
  const testsVersion = (r) => { const e = Object.entries(r.versions || {}).find(([n]) => !n.startsWith("pages/")); return e ? `tests v${e[1]}` : ""; };
  const scopeOf = (r) => r.selected_cases ? `only ${r.selected_cases.join(", ")}` : "all tests";
  const runName = (r) => (runNumbers[r.run_id] ? `Run #${runNumbers[r.run_id]}` : "Run");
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
      runNumbers = {};
      runs.forEach((r, i) => { runNumbers[r.run_id] = runs.length - i; });        // newest first, so the oldest is #1
      sel.firstChild.textContent = `Earlier runs (${runs.length})`;
      runs.forEach((r) => {
        const s = r.summary || {};
        const failed = (s.failed || 0) + (s.error || 0);
        const result = r.status === "finished" ? (failed ? `${failed} failed` : `all ${s.passed || 0} passed`) : r.status;
        sel.appendChild(new Option(`${runName(r)} · ${scopeOf(r)} · ${testsVersion(r)} · ${result} · ${runLabel(r)}`, r.run_id));
      });
      if (shownRun && runNumbers[shownRun.run_id]) setRunTitle(shownRun);
      if (selectId) sel.value = selectId;
      else if (runs.length && $("runArea").hidden) {        // show the newest run right away
        const id = current.inspection_id;
        const run = await api(`/api/runs/${encodeURIComponent(runs[0].run_id)}`);
        if (current && current.inspection_id === id && $("runArea").hidden) { render(run); sel.value = run.run_id; }
      }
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
        row.appendChild(el("div", `Recorded ${niceTime(b.at)} in run ${b.run_id}${b.note ? ` | note: ${b.note}` : ""}`, "color:#475569"));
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
    const b = el("button", text);
    if (secondary) b.className = "secondary";
    b.addEventListener("click", () => onClick(b));
    return b;
  }

  // ---------------------------------------------------------------- review column: Python's reading + the tester's choices
  function reviewCell(run, t) {
    const d = t.diagnosis || {};
    const card = el("div"); card.className = "tcard review";
    const head = el("div", "Review"); head.className = "tcard-head";
    const box = el("div"); box.className = "tcard-body";
    card.append(head, box);
    // the verdict: a coloured pill with Python's reading, and one short explanation under it
    const verdict = el("div"); verdict.className = "tverdict";
    const pill = el("span"); pill.className = "tverdict-pill";
    const why = el("div"); why.className = "tverdict-text";
    if (t.outcome === "passed") {
      pill.classList.add("ok"); pill.textContent = "✓ Passed";
      why.textContent = "The page did what the approved case expects.";
    } else {
      pill.classList.add(d.possible_bug ? "bug" : d.kind === "site_unreachable" ? "other" : "test");
      pill.textContent = (d.possible_bug ? "! " : "✕ ") + (d.label || "Failed");
      why.textContent = d.explain || "";
    }
    verdict.append(pill, why);
    box.appendChild(verdict);
    if (t.known_bug) {
      const n = el("div", `Already recorded as an application bug in run ${t.known_bug.run_id}` +
        `${t.known_bug.note ? ` (${t.known_bug.note})` : ""}: the website still behaves the same way.`); n.className = "tnote bug";
      box.appendChild(n);
    }
    if (t.case_id) {
      const row = el("div"); row.className = "tactions";
      row.appendChild(button("▶ Run only this test", true, (b) => startRun([t.case_id], b)));
      box.appendChild(row);
    }
    (run.feedback || []).filter((f) => f.case_id === t.case_id).forEach((f) => {
      const text = f.action === "app_bug"
        ? `Marked as an application bug on ${niceTime(f.at)}${f.note ? `: ${f.note}` : ""}. The test was kept unchanged.`
        : `Feedback on ${niceTime(f.at)}: "${f.feedback || "(none)"}" -> ` +
          (f.saved_version ? `revised test saved as v${f.saved_version}`
            : f.refused ? "refused: it would change what the approved case checks, so the test stays as approved"
            : (f.passed_checks ? "the model kept the test unchanged" : "revision rejected by the checks"));
      const n = el("div", text); n.className = "tnote" + (f.action === "app_bug" ? " bug" : "");
      box.appendChild(n);
    });
    if (!d.can_revise || !t.case_id) return card;

    box.appendChild(Object.assign(el("hr"), { className: "tsep" }));
    // An element that is not found usually means the website changed. Revising cannot fix that: the model sees the
    // scan the test was built on, where the element still exists, so it keeps the test as it is. Point to maintenance
    // first, and keep "revise" folded for the case where the test really uses the wrong element.
    const missing = d.kind === "element_not_found";
    if (missing) {
      const m = el("div"); m.className = "tmaint";
      m.appendChild(Object.assign(el("div", "The website has probably changed"), { className: "tmaint-title" }));
      m.appendChild(Object.assign(el("div", "Revising this test will most likely not help: the model sees the scan the test was " +
        "built on, where this element still exists, so it keeps the test unchanged. Rescan the page instead: " +
        "maintenance compares the two scans and lets you approve the repaired locators (gate G4)."), { className: "tmaint-text" }));
      const r = el("div"); r.className = "tactions";
      r.appendChild(button("↻ Go to maintenance and rescan", false, () => {
        if (window.showStep) window.showStep("maintain");   // its card explains the next step (rescan, decide, G4)
      }));
      m.appendChild(r);
      box.appendChild(m);
    }
    const holder = t.outcome === "passed" || missing ? el("details") : box;
    if (t.outcome === "passed" || missing) {
      holder.className = "tfeedback";
      holder.appendChild(el("summary", missing ? "The website did not change? Revise the test instead" : "Give feedback on this test"));
      box.appendChild(holder);
    } else {
      box.appendChild(el("div", "What should happen next?", "font-weight:700;font-size:13px"));
    }
    const fb = el("textarea");
    fb.maxLength = 1000;
    fb.placeholder = t.outcome === "passed" ? "What should change in this test?"
      : missing ? "What is wrong with the test? (e.g. it clicks the wrong button)" : "Optional: what is wrong with the test? (e.g. it never types the password)";
    holder.appendChild(fb);
    const actions = el("div"); actions.className = "tactions"; actions.style.marginTop = "8px";
    if (d.possible_bug) {
      actions.appendChild(button("Mark as application bug", false, (b) => markBug(run, t, fb.value, b)));
      actions.appendChild(button("Change the expected result in the plan", true, () => {
        if (window.showStep) window.showStep("plan");
        say(`Edit ${t.case_id}'s expected result in the test plan, save and approve it, then click "Update code to the new plan" in the code section.`, "info");
      }));
      actions.appendChild(button("Revise the test anyway", true, (b) => reviseTest(run, t, fb.value, b)));
    } else {
      actions.appendChild(button("Revise this test", false, (b) => reviseTest(run, t, fb.value, b)));
    }
    holder.appendChild(actions);
    return card;
  }

  async function markBug(run, t, note, b) {
    if (!(await askConfirm(`The test of ${t.case_id} stays unchanged, so it keeps failing until the website is fixed. ` +
        "The bug stays listed on this page.", { title: `Record ${t.case_id} as a real application bug?`, ok: "Record bug", warn: true }))) return;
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
    const failed = (s.failed || 0) + (s.error || 0), total = (s.passed || 0) + failed;
    shownRun = run;
    setRunTitle(run);
    const badge = $("runBadge");
    badge.className = "appr " + (run.status !== "finished" ? "pending" : failed ? "bad" : "ok");
    badge.textContent = run.status !== "finished" ? run.status : failed ? `${failed} of ${total} failed` : `✓ All ${total} passed`;
    const chips = $("runChips"); chips.replaceChildren();
    chips.append(chip(runLabel(run)));
    chips.append(chip(`${s.passed || 0} passed`, s.passed ? "ok" : ""), chip(`${s.failed || 0} failed`, s.failed ? "bad" : ""),
                 chip(`${s.error || 0} errors`, s.error ? "bad" : ""));
    Object.entries(run.versions || {}).forEach(([n, v]) => chips.append(chip(`${n} v${v}`)));
    if (run.plan_version) chips.append(chip(`plan v${run.plan_version}`));
    if (run.execution_time_s !== undefined) {
      const t = chip(`${run.execution_time_s} s in the browser`);
      t.title = "Browser and test time only, separate from the model's response time";
      chips.append(t, chip(`slow motion ${run.slow_mo_ms} ms per action`));
    }
    $("runTiming").hidden = run.execution_time_s !== undefined || !run.message;
    $("runTiming").textContent = run.execution_time_s !== undefined ? "" : (run.message || "");
    const blocked = run.blocked_requests || [];
    $("runBlocked").hidden = blocked.length === 0;
    $("runBlocked").textContent = `Blocked ${blocked.length} request(s) to other sites (only the inspected site is allowed): ${blocked.slice(0, 5).join(", ")}`;

    const box = $("runResults");
    box.replaceChildren();
    (run.collection_errors || []).forEach((e) => box.appendChild(el("pre", e, "color:#b91c1c;white-space:pre-wrap;font-size:12px")));
    const list = el("div", "", "border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;margin-top:10px");
    (run.tests || []).forEach((t) => {
      const ok = t.outcome === "passed", d = t.diagnosis || {};
      const row = el("button", "", `display:flex;align-items:center;gap:10px;width:100%;padding:10px 14px;border:0;border-bottom:1px solid #e2e8f0;border-radius:0;` +
        `background:${ok ? "#fff" : "#fef2f2"};color:#0f172a;font-weight:400;text-align:left`);
      row.type = "button";
      row.appendChild(el("span", ok ? "✓" : t.outcome === "skipped" ? "–" : "✕",
        `width:20px;height:20px;border-radius:50%;display:grid;place-items:center;flex-shrink:0;color:#fff;font-size:11px;font-weight:700;background:${ok ? "#16a34a" : t.outcome === "skipped" ? "#94a3b8" : "#dc2626"}`));
      row.appendChild(el("b", t.case_id || "-"));
      row.appendChild(el("span", prettyName(t.nodeid)));
      if (!ok && d.label) row.appendChild(el("span", d.label, `font-size:12px;font-weight:600;padding:1px 8px;border-radius:999px;border:1px solid;color:${KIND_COLOR[d.kind] || "#991b1b"}`));
      if (t.known_bug) row.appendChild(el("span", "recorded bug", "font-size:12px;font-weight:600;padding:1px 8px;border-radius:999px;border:1px solid #fecaca;color:#991b1b;background:#fff"));
      row.appendChild(el("span", "", "flex:1"));
      row.appendChild(el("span", `${t.duration_s} s`, "font-size:12px;color:#64748b"));
      const chev = el("span", ok ? "▾" : "▴", "font-size:12px;color:#64748b");
      row.appendChild(chev);

      const detail = el("div"); detail.className = "tdetail";
      detail.hidden = ok;
      row.addEventListener("click", () => { detail.hidden = !detail.hidden; chev.textContent = detail.hidden ? "▾" : "▴"; });
      if (t.message) {
        const m = el("details"); m.className = "tmsg";
        m.append(el("summary", t.message.split("\n")[0].slice(0, 200)), el("pre", t.details || t.message, "white-space:pre-wrap;font-size:12px"));
        detail.appendChild(m);
      }
      const grid = el("div"); grid.className = "tgrid";
      const mediaCard = (label, path, cls, inner) => {
        const c = el("div"); c.className = "tcard";
        const h = el("div", label); h.className = "tcard-head";
        if (path) { const a = el("a", "Open ↗"); a.href = media(run, path); a.target = "_blank"; a.rel = "noopener"; h.appendChild(a); }
        const body = el("div"); body.className = "tcard-media" + (cls ? " " + cls : "");
        if (inner) body.appendChild(inner); else body.appendChild(el("span", "None recorded", "color:#94a3b8;font-size:12px"));
        c.append(h, body); return c;
      };
      let video = null, shot = null;
      if (t.video) { video = document.createElement("video"); video.src = media(run, t.video); video.controls = true; video.preload = "metadata"; }
      if (t.screenshot) {
        shot = document.createElement("img"); shot.src = media(run, t.screenshot); shot.alt = `Final screenshot of ${t.case_id || "the test"}`;
        shot.title = "Click to open full size"; shot.addEventListener("click", () => window.open(shot.src, "_blank", "noopener"));
      }
      grid.append(mediaCard("Video", t.video, "", video), mediaCard("Final screenshot", t.screenshot, "snap", shot), reviewCell(run, t));
      detail.appendChild(grid);
      list.append(row, detail);
    });
    box.appendChild(list);
  }

  function setRunTitle(run) {
    $("runMeta").textContent = `${runName(run)} · ${scopeOf(run)}${testsVersion(run) ? ` · ${testsVersion(run)}` : ""}`;
  }

  // test_tc_3_invalid_email_missing_domain -> "Invalid email missing domain"
  function prettyName(nodeid) {
    const n = nodeid.split("::").pop().replace(/\[.*\]$/, "").replace(/^test_(tc_\d+_)?/, "").replace(/_/g, " ");
    return n.charAt(0).toUpperCase() + n.slice(1);
  }

  async function startRun(cases, button) {
    if (!current) return;
    const what = cases ? `only ${cases.join(", ")}` : "all approved tests";
    if (!(await askConfirm(`A browser window will open and run ${what}. Watch it run: every test is recorded on video ` +
        "and gets a final screenshot.", { title: cases ? "Run this test?" : "Run the approved tests?", ok: "Run tests" }))) return;
    button.disabled = true;
    say("Running the tests…", "", "Watch the browser window: every test is recorded.");
    try {
      const run = await post(`${base()}/runs`, cases ? { cases } : {});
      render(run);
      const s = run.summary || {};
      const failed = (s.failed || 0) + (s.error || 0);
      if (run.status !== "finished") say("The run did not finish:", "error", run.message || "");
      else if (failed) say(`Finished: ${failed} of ${(s.passed || 0) + failed} failed`, "error",
                           "· open a failed test below: Python says whether the test or the website looks wrong.");
      else say(`Finished: all ${s.passed || 0} tests passed`, "ok", `· ${run.execution_time_s} s in the browser.`);
      loadPast(run.run_id);
      refreshRerun();
      if (window.onRunFinished) window.onRunFinished();
    } catch (e) {
      say("Could not run:", "error", e.message);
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
