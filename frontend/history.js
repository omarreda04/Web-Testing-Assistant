// History card (Phase 2, step 6): versions of the plan, page object and tests, text diffs, restore of one file
// (same scan only) or of a whole approved point, and every model call for this page with the page-level average.
// Uses $, api, current, renderInspection and diffView from index.html. textContent only, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (text, kind) => { const n = $("histStatus"); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const WHO = { model: "the model", python: "Python", user: "you", repair: "maintenance (G4)", restore: "restore" };
  const PURPOSE = { summarize_selection: "summary / next step", generate_test_plan: "test plan", repair_test_plan: "test plan (fix)",
                    generate_test_code: "tests", repair_generate_test_code: "tests (fix)", revise_test: "revise one test",
                    repair_revise_test: "revise one test (fix)", update_tests_to_plan: "update to plan",
                    repair_update_tests_to_plan: "update to plan (fix)", maintenance_opinion: "maintenance opinion",
                    repair_maintenance_opinion: "maintenance opinion (fix)" };
  const time = (iso) => (iso || "").slice(0, 16).replace("T", " ");
  let data = null, pick = { a: null, b: null };

  function el(tag, text, css) {
    const n = document.createElement(tag);
    if (text !== undefined && text !== null && text !== "") n.textContent = text;
    if (css) n.style.cssText = css;
    return n;
  }
  function table(head, rows) {
    const t = el("table", "", "font-size:12px");
    const tr = el("tr"); head.forEach((h) => tr.appendChild(el("th", h))); t.appendChild(tr);
    rows.forEach((r) => t.appendChild(r));
    return t;
  }

  function renderUsage(u) {
    const box = $("histUsage"); box.replaceChildren();
    const avg = u.average_response_ms === null ? "no model calls yet" : `${(u.average_response_ms / 1000).toFixed(1)} s average model response time`;
    box.appendChild(el("div", `This page (all its scans): ${avg} over ${u.fresh_calls} fresh model call(s); ` +
      `${u.prompt_tokens} tokens in / ${u.completion_tokens} out. ${u.reused_results} reused result(s): no model call, no tokens, not in the average.`,
      "font-size:14px;font-weight:600"));
    if (u.failed_calls) box.appendChild(el("div", `${u.failed_calls} failed call(s) (the provider was busy, a rate limit or a timeout): ` +
      `${(u.failed_time_ms / 1000).toFixed(1)} s spent with no answer and no tokens counted, not in the average.`, "font-size:13px;color:#b45309"));
    if (!u.calls.length) return;
    const d = el("details", "", "margin-top:4px");
    d.appendChild(el("summary", "Every model call for this page (newest first)", "font-size:13px;cursor:pointer"));
    d.appendChild(table(["Time (UTC)", "What", "Scan", "Fresh / reused", "Response time", "Tokens in / out", "Token source"],
      u.calls.map((c) => {
        const tr = el("tr");
        [time(c.called_at), (PURPOSE[c.purpose] || c.purpose || "?") + (c.attempt > 1 ? ` (attempt ${c.attempt})` : ""),
         c.inspection_id === current.inspection_id ? "this scan" : c.inspection_id.slice(0, 15),
         c.failed ? `failed: ${c.error || "no answer"}` : c.reused ? "reused (no call)" : "fresh call",
         c.reused ? "—" : `${(c.response_time_ms / 1000).toFixed(1)} s`,
         c.reused || c.failed ? "0 / 0" : `${c.prompt_tokens} / ${c.completion_tokens}`, c.token_source || ""].forEach((t) => tr.appendChild(el("td", t)));
        if (c.reused) tr.style.color = "#64748b";
        if (c.failed) tr.style.color = "#b45309";
        return tr;
      })));
    box.appendChild(d);
  }

  function file() { return data && data.files.find((f) => f.name === $("histFile").value); }

  async function showDiff() {
    const f = file(), box = $("histDiff"); box.replaceChildren();
    if (!f || !pick.a || !pick.b || pick.a === pick.b) return;
    const [a, b] = [Math.min(pick.a, pick.b), Math.max(pick.a, pick.b)];
    try {
      const d = await api(`${base()}/history/diff?name=${encodeURIComponent(f.name)}&a=${a}&b=${b}`);
      box.appendChild(el("div", d.identical ? `v${a} and v${b} have the same content.` : `Changes from v${a} to v${b}: +${d.added} / -${d.removed} line(s)`, "font-size:13px;font-weight:600"));
      if (!d.identical) box.appendChild(diffView(d.diff));
    } catch (e) { box.appendChild(el("div", `No diff: ${e.message}`, "color:#b91c1c")); }
  }

  function renderVersions() {
    const f = file(), box = $("histVersions"); box.replaceChildren(); $("histDiff").replaceChildren();
    if (!f) return;
    const vs = f.versions;
    pick = { a: vs[1] ? vs[1].version : null, b: vs[0] ? vs[0].version : null };    // default: the last change
    const rows = vs.map((v) => {
      const tr = el("tr");
      if (v.current) tr.style.background = "#eff6ff";
      const radio = (side) => {
        const r = document.createElement("input"); r.type = "radio"; r.name = `hist_${side}`; r.checked = pick[side] === v.version;
        r.addEventListener("change", () => { pick[side] = v.version; showDiff(); });
        return r;
      };
      const ta = el("td"); ta.appendChild(radio("a")); const tb = el("td"); tb.appendChild(radio("b"));
      tr.append(ta, tb, el("td", `v${v.version}` + (v.current ? " (current)" : ""), "font-weight:600"),
                el("td", WHO[v.source] + (v.restored_from ? ` of v${v.restored_from}` : "")),
                el("td", time(v.created_at)),
                el("td", v.same_scan_as_current ? "same scan" : v.inspection_id.slice(0, 15)),
                el("td", v.approved ? (f.name === "test_plan.json" ? "✓ approved" : "✓ approved to run") : ""),
                el("td", v.note, "max-width:320px"));
      const act = el("td");
      if (!v.current) {
        const btn = el("button", "Restore");
        btn.disabled = !v.can_restore;
        if (v.why_not) btn.title = v.why_not;
        btn.addEventListener("click", () => restoreFile(f, v));
        act.appendChild(btn);
        if (v.why_not && !v.current) act.appendChild(el("div", v.why_not, "font-size:11px;color:#64748b;max-width:220px"));
      }
      tr.appendChild(act);
      return tr;
    });
    box.appendChild(table(["A", "B", "Version", "Made by", "When (UTC)", "Scan", "Approved", "Note", ""], rows));
    box.appendChild(el("div", "Pick A and B to compare any two versions.", "font-size:12px;color:#64748b"));
    showDiff();
  }

  function renderPoints() {
    const box = $("histPoints"); box.replaceChildren();
    if (!data.points.length) { box.appendChild(el("div", "No approvals yet.", "font-size:13px;color:#64748b")); return; }
    data.points.forEach((p) => {
      const row = el("div", "", "border:1px solid #e2e8f0;border-radius:8px;padding:6px 10px;margin:6px 0;display:flex;gap:10px;align-items:center;flex-wrap:wrap");
      const what = p.kind === "execution"
        ? `Approved to run: plan v${p.plan_version}, ${Object.entries(p.files).map(([n, v]) => `${n.split("/").pop()} v${v}`).join(", ")}`
        : `Plan v${p.plan_version} approved` + (p.via ? " (carried over by maintenance)" : "");
      row.append(el("span", time(p.approved_at), "font-size:12px;color:#64748b"), el("span", what, "font-size:13px"),
                 el("span", p.inspection_id === current.inspection_id ? "this scan" : `scan ${p.inspection_id.slice(0, 15)}`, "font-size:12px;color:#64748b"));
      if (p.current) row.appendChild(el("span", "current state", "font-size:12px;color:#166534;font-weight:600"));
      else {
        const btn = el("button", "Restore this point");
        btn.disabled = !p.scan_exists;
        if (!p.scan_exists) btn.title = "The scan of this point is missing.";
        btn.addEventListener("click", () => restorePoint(p));
        row.appendChild(btn);
      }
      box.appendChild(row);
    });
  }

  async function restoreFile(f, v) {
    if (!confirm(`Make ${f.label} v${v.version} current again?\n\nIt is saved as a new version (nothing is lost). You then review it and approve again.`)) return;
    say("Restoring...");
    try {
      const r = await post(`${base()}/history/restore`, { name: f.name, version: v.version });
      if (r.unchanged) { say(r.message); return; }
      say(r.message, "ok");
      if (window.onInspectionRendered) await window.onInspectionRendered(current);    // plan, code, runs, maintenance, history reload
      $("histFile").value = f.name; renderVersions();
    } catch (e) { say(`Not restored: ${e.message}`, "error"); }
  }

  async function restorePoint(p) {
    const other = p.inspection_id !== current.inspection_id ? `\n\nThis point belongs to scan ${p.inspection_id}; that scan will be opened.` : "";
    if (!confirm(`Bring back this approved state (${p.kind === "execution" ? "plan + page object + tests" : "the plan"})?` +
                 `\n\nEverything is saved as new versions (nothing is lost). Approvals are not restored: you review and approve again.${other}`)) return;
    say("Restoring...");
    try {
      const r = await post(`${base()}/history/restore-point`, { kind: p.kind, approval_version: p.approval_version });
      if (r.unchanged) { say(r.message); await load(); return; }
      const target = r.inspection_id === current.inspection_id ? current : await api(`/api/inspections/${encodeURIComponent(r.inspection_id)}`);
      if (target === current) { if (window.onInspectionRendered) await window.onInspectionRendered(current); }
      else { renderInspection(target); if (typeof refreshPast === "function") await refreshPast(target.inspection_id); }
      say(r.message, "ok");
    } catch (e) { say(`Not restored: ${e.message}`, "error"); }
  }

  async function load() {
    if (!current) return;
    try {
      const keep = $("histFile").value;
      data = await api(`${base()}/history`);
      renderUsage(data.usage);
      const sel = $("histFile"); sel.replaceChildren();
      data.files.forEach((f) => sel.appendChild(new Option(`${f.label}: ${f.name} (${f.versions.length} version(s))`, f.name)));
      if (data.files.some((f) => f.name === keep)) sel.value = keep;
      renderVersions(); renderPoints();
    } catch (e) {
      $("histVersions").replaceChildren(el("div", `No history: ${e.message}`, "font-size:13px;color:#64748b"));
    }
  }

  $("histFile").addEventListener("change", renderVersions);
  document.querySelectorAll(".histLink").forEach((b) => b.addEventListener("click", () => {
    const want = b.dataset.file === "plan" ? (n) => n === "test_plan.json" : (n) => n.startsWith("tests/");
    const f = data && data.files.find((x) => want(x.name));
    if (f) { $("histFile").value = f.name; renderVersions(); }
    $("histCard").scrollIntoView({ behavior: "smooth" });
  }));

  const prevPlan = window.onPlanChanged;        // chain: reload the history when a scan is opened or the plan changes
  window.onPlanChanged = function () { if (prevPlan) prevPlan(); load(); };
  const prevCode = window.onCodeChanged;        // and after every code save, approval, revision or update
  window.onCodeChanged = function () { if (prevCode) prevCode(); load(); };
})();
