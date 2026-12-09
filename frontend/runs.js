// Test runs UI (Phase 2, step 3): run approved code, show pass/fail, failure details, screenshot and video.
// Uses $, api and `current` from index.html. Everything is written with textContent, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (text, kind) => { const n = $("runStatus"); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };
  const media = (run, path) => `/api/runs/${encodeURIComponent(run.run_id)}/media/${path.split("/").map(encodeURIComponent).join("/")}`;
  const COLORS = { passed: "#dcfce7;color:#166534", failed: "#fee2e2;color:#991b1b", error: "#fee2e2;color:#991b1b", skipped: "#e2e8f0;color:#334155" };

  async function loadPast(selectId) {
    const sel = $("runPast");
    sel.replaceChildren(new Option("Earlier runs...", ""));
    if (!current) return;
    try {
      const runs = await api(`${base()}/runs`);
      runs.forEach((r) => {
        const s = r.summary || {};
        sel.appendChild(new Option(`${r.run_id} | ${r.status} | ${s.passed || 0} passed, ${(s.failed || 0) + (s.error || 0)} failed`, r.run_id));
      });
      if (selectId) sel.value = selectId;
    } catch (e) { /* no runs */ }
  }

  const previous = window.onPlanChanged;     // chain after code.js: reload runs when a scan is opened
  window.onPlanChanged = function () {
    if (previous) previous();
    $("runArea").hidden = true; say("");
    loadPast();
  };

  function cell(tr, content) {
    const td = document.createElement("td");
    td.style.verticalAlign = "top";
    if (typeof content === "string") td.textContent = content; else if (content) td.appendChild(content);
    tr.appendChild(td);
    return td;
  }

  function render(run) {
    $("runArea").hidden = false;
    const s = run.summary || {};
    $("runMeta").textContent = `Run ${run.run_id}: ${run.status} | ${s.passed || 0} passed, ${s.failed || 0} failed, ${s.error || 0} errors | ` +
      Object.entries(run.versions || {}).map(([n, v]) => `${n} v${v}`).join(", ") + ` | plan v${run.plan_version}`;
    $("runTiming").textContent = run.execution_time_s !== undefined
      ? `Browser/test execution time: ${run.execution_time_s} s (separate from model response time; slow motion ${run.slow_mo_ms} ms per action)`
      : (run.message || "");
    const blocked = run.blocked_requests || [];
    $("runBlocked").hidden = blocked.length === 0;
    $("runBlocked").textContent = `Blocked ${blocked.length} request(s) to other sites (only the inspected site is allowed): ${blocked.slice(0, 5).join(", ")}`;

    const box = $("runResults");
    box.replaceChildren();
    (run.collection_errors || []).forEach((e) => {
      const pre = document.createElement("pre"); pre.textContent = e; pre.style.cssText = "color:#b91c1c;white-space:pre-wrap;font-size:12px";
      box.appendChild(pre);
    });
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Case", "Test", "Result", "Time", "Failure details", "Final screenshot", "Video"].forEach((h) => { const th = document.createElement("th"); th.textContent = h; head.appendChild(th); });
    table.appendChild(head);
    (run.tests || []).forEach((t) => {
      const tr = document.createElement("tr");
      cell(tr, t.case_id || "-");
      cell(tr, t.nodeid.split("::").pop());
      const badge = document.createElement("span");
      badge.textContent = t.outcome.toUpperCase();
      badge.style.cssText = `padding:2px 8px;border-radius:10px;font-size:12px;background:${COLORS[t.outcome] || COLORS.skipped}`;
      cell(tr, badge);
      cell(tr, `${t.duration_s} s`);
      if (t.message) {
        const d = document.createElement("details");
        const sm = document.createElement("summary"); sm.textContent = t.message.split("\n")[0].slice(0, 160);
        const pre = document.createElement("pre"); pre.textContent = t.details || t.message;
        pre.style.cssText = "white-space:pre-wrap;font-size:12px;max-width:520px";
        d.append(sm, pre);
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
      table.appendChild(tr);
    });
    box.appendChild(table);
  }

  $("runStart").addEventListener("click", async () => {
    if (!current) return;
    if (!confirm("Run the approved tests now? A browser window will open and the tests will run in it.")) return;
    $("runStart").disabled = true;
    say("Running... watch the browser window. Each test is recorded.");
    try {
      const run = await api(`${base()}/runs`, { method: "POST" });
      render(run);
      const s = run.summary || {};
      say(run.status === "finished" ? `Finished: ${s.passed || 0} passed, ${(s.failed || 0) + (s.error || 0)} failed.` : run.message, run.status === "finished" ? "ok" : "error");
      loadPast(run.run_id);
    } catch (e) {
      say(`Could not run: ${e.message}`, "error");
    } finally {
      $("runStart").disabled = false;
    }
  });
  $("runPast").addEventListener("change", async (e) => {
    if (!e.target.value) return;
    try { render(await api(`/api/runs/${encodeURIComponent(e.target.value)}`)); } catch (err) { say(err.message, "error"); }
  });
})();
