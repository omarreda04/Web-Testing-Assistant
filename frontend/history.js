// History card (Phase 2, step 6): versions of the plan, page object and tests, text diffs, restore of one file
// (same scan only) or of a whole approved point, and every model call for this page with the page-level average.
// Uses $, api, current, renderInspection and diffView from index.html. textContent only, never innerHTML.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (text, kind, rest) => inlineStatus("histStatus", kind || "", readableIds(text), rest && readableIds(rest));
  const chip = (t, kind) => { const c = document.createElement("span"); c.className = "chip" + (kind ? " " + kind : ""); c.textContent = t; return c; };
  const SHORT = (name) => name === "test_plan.json" ? "Test plan" : name.startsWith("pages/") ? "Page object" : "Tests";
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const WHO = { model: "The model", python: "Python", user: "You", repair: "Maintenance (G4)", restore: "Restore" };
  const PURPOSE = { summarize_selection: "Summary / next step", generate_test_plan: "Test plan", repair_test_plan: "Test plan (fix)",
                    generate_test_code: "Tests", repair_generate_test_code: "Tests (fix)", revise_test: "Revise one test",
                    repair_revise_test: "Revise one test (fix)", update_tests_to_plan: "Update to plan",
                    repair_update_tests_to_plan: "Update to plan (fix)", maintenance_opinion: "Maintenance",
                    repair_maintenance_opinion: "Maintenance (fix)" };
  const time = (iso) => niceTime(iso);
  const cap = (t) => t ? t.charAt(0).toUpperCase() + t.slice(1) : t;
  // a scan id ("20261210-215623_127-0-0-1-8001-contact-html", time in UTC) -> "10 Dec 2026, 11:56 pm"
  const scanLabel = (id) => id === current.inspection_id ? "This scan" : `Scan of ${scanTime(id)}`;
  // scan ids inside notes and reasons become readable times
  const readable = readableIds;
  let data = null, pick = { a: null, b: null };

  function el(tag, text, css) {
    const n = document.createElement(tag);
    if (text !== undefined && text !== null && text !== "") n.textContent = text;
    if (css) n.style.cssText = css;
    return n;
  }
  function table(head, rows) {
    const t = el("table"); t.className = "htable";
    const tr = el("tr"); head.forEach((h) => tr.appendChild(el("th", h)));
    t.appendChild(el("thead")).appendChild(tr);
    const tb = t.appendChild(el("tbody"));
    rows.forEach((r) => tb.appendChild(r));
    return t;
  }

  function renderUsage(u) {
    const box = $("histUsage"); box.replaceChildren();
    const tiles = el("div"); tiles.className = "stat-tiles";
    const tile = (value, label, sub) => { const t = el("div"); t.className = "stat-tile"; t.append(el("b", value), el("span", label)); if (sub) t.appendChild(el("i", sub)); return t; };
    const n = (x) => Number(x || 0).toLocaleString("en-GB");
    tiles.append(
      tile(u.average_response_ms === null ? "—" : `${(u.average_response_ms / 1000).toFixed(1)} s`, "Average model response time", "Fresh calls only"),
      tile(n(u.fresh_calls), "Fresh model calls"),
      tile(n(u.prompt_tokens), "Tokens in"),
      tile(n(u.completion_tokens), "Tokens out"),
      // same fresh calls as the two totals above, so the average matches them
      tile(u.fresh_calls ? `${n(Math.round(u.prompt_tokens / u.fresh_calls))} / ${n(Math.round(u.completion_tokens / u.fresh_calls))}` : "—",
           "Average tokens in / out per call", "Fresh calls only"),
      tile(n(u.reused_results), "Reused results", "No call, no tokens"));
    box.appendChild(tiles);
    if (u.failed_calls) {
      const w = el("div"); w.className = "tnote bug";
      w.textContent = `${u.failed_calls} failed call(s) (the provider was busy, a rate limit or a timeout): ` +
        `${(u.failed_time_ms / 1000).toFixed(1)} s spent with no answer and no tokens counted, not in the average.`;
      box.appendChild(w);
    }
    if (!u.calls.length) return;
    const d = el("div"); d.className = "subsection";
    d.append(el("h3", "Every model call for this page"), el("div", "Newest first, across all scans of this page. Reused results cost nothing and are greyed out.", "font-size:12.5px;color:#64748b;margin-bottom:6px"));
    d.appendChild(table(["Time", "What", "Scan", "Fresh / reused", "Response time", "Tokens in / out", "Token source"],
      u.calls.map((c) => {
        const tr = el("tr");
        [time(c.called_at), (PURPOSE[c.purpose] || c.purpose || "?") + (c.attempt > 1 ? ` (attempt ${c.attempt})` : ""),
         scanLabel(c.inspection_id),
         c.failed ? `Failed: ${c.error || "no answer"}` : c.reused ? "Reused (no call)" : "Fresh call",
         c.reused ? "—" : `${(c.response_time_ms / 1000).toFixed(1)} s`,
         c.reused || c.failed ? "0 / 0" : `${c.prompt_tokens} / ${c.completion_tokens}`, cap(c.token_source || "")].forEach((t) => tr.appendChild(el("td", t)));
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
      box.appendChild(el("h3", d.identical ? `v${a} and v${b} have the same content` : `Changes from v${a} to v${b}`, "font-size:14px;margin:18px 0 0"));
      if (!d.identical) box.appendChild(diffView(d.diff, f.name, [`v${a} → v${b}`]));
    } catch (e) { box.appendChild(el("div", `No diff: ${e.message}`, "color:#b91c1c")); }
  }

  function renderVersions() {
    const f = file(), box = $("histVersions"); box.replaceChildren(); $("histDiff").replaceChildren();
    if (!f) return;
    const vs = f.versions;
    if (!vs.length) {
      const n = el("div"); n.className = "inline-status info";
      const i = el("span", "i"); i.className = "st-icon";
      n.append(i, el("span", "No versions yet. They appear here once you generate or save a test plan."));
      box.appendChild(n); return;
    }
    pick = { a: vs[1] ? vs[1].version : null, b: vs[0] ? vs[0].version : null };    // default: the last change
    const rows = vs.map((v) => {
      const tr = el("tr");
      if (v.current) tr.className = "cur";
      const radio = (side) => {
        const r = document.createElement("input"); r.type = "radio"; r.name = `hist_${side}`; r.checked = pick[side] === v.version;
        r.addEventListener("change", () => { pick[side] = v.version; showDiff(); });
        return r;
      };
      const ta = el("td"); ta.appendChild(radio("a")); const tb = el("td"); tb.appendChild(radio("b"));
      const ver = el("td"); ver.append(el("b", `v${v.version}`)); if (v.current) ver.append(" ", chip("Current", "ok"));
      const who = el("td"); who.appendChild(chip(WHO[v.source] + (v.restored_from ? ` of v${v.restored_from}` : ""), v.source === "repair" ? "warnc" : ""));
      const scan = el("td", v.same_scan_as_current ? "This scan" : scanLabel(v.inspection_id), v.same_scan_as_current ? "" : "color:#b45309");
      const appr = el("td");
      if (v.approved) { const tg = el("span", f.name === "test_plan.json" ? "✓ Approved" : "✓ Approved to run"); tg.className = "tag ok"; appr.appendChild(tg); }
      tr.append(ta, tb, ver, who, el("td", time(v.created_at), "white-space:nowrap"), scan, appr, el("td", cap(readable(v.note)), "color:#475569;max-width:360px"));
      const act = el("td");
      if (!v.current) {
        const btn = el("button", "↺ Restore"); btn.className = "secondary small-btn";
        btn.disabled = !v.can_restore;
        if (v.why_not) btn.title = readable(v.why_not);
        btn.addEventListener("click", () => restoreFile(f, v));
        act.appendChild(btn);
        if (v.why_not) act.appendChild(el("div", readable(v.why_not).replace(/ \(the scan of [^)]*\)/, ""), "font-size:11.5px;color:#64748b;max-width:240px;margin-top:4px"));
      }
      tr.appendChild(act);
      return tr;
    });
    box.appendChild(table(["A", "B", "Version", "Made by", "When", "Scan", "Approved", "Note", ""], rows));
    box.appendChild(el("div", "Pick A and B to compare any two versions; the newest change is shown by default.", "font-size:12px;color:#64748b;margin-top:6px"));
    showDiff();
  }

  function renderPoints() {
    const box = $("histPoints"); box.replaceChildren();
    if (!data.points.length) { box.appendChild(el("div", "No approvals yet.", "font-size:13px;color:#64748b")); return; }
    data.points.forEach((p) => {
      const row = el("div"); row.className = "tpoint" + (p.current ? " cur" : "");
      const what = p.kind === "execution"
        ? `Approved to run: plan v${p.plan_version}, ${Object.entries(p.files).map(([n, v]) => `${n.split("/").pop()} v${v}`).join(", ")}`
        : `Plan v${p.plan_version} approved` + (p.via ? " (carried over by maintenance)" : "");
      const txt = el("div"); txt.className = "tpoint-text";
      const top = el("div"); top.append(el("b", p.kind === "execution" ? "Approved to run (G3)" : "Plan approved (G2)"),
                                         chip(scanLabel(p.inspection_id)));
      txt.append(top, el("div", what, "color:#475569;font-size:13px"), el("div", time(p.approved_at), "color:#94a3b8;font-size:12px"));
      const gap = el("span"); gap.className = "grow";
      const dot = el("span"); dot.className = "tpoint-dot";
      row.append(dot, txt, gap);
      if (p.current) row.appendChild(chip("✓ Current state", "ok"));
      else {
        const btn = el("button", "↺ Restore this point"); btn.className = "secondary small-btn";
        btn.disabled = !p.scan_exists;
        if (!p.scan_exists) btn.title = "The scan of this point is missing.";
        btn.addEventListener("click", () => restorePoint(p));
        row.appendChild(btn);
      }
      box.appendChild(row);
    });
  }

  async function restoreFile(f, v) {
    if (!(await askConfirm("It is saved as a new version, so nothing is lost. You then review it and approve again.",
        { title: `Make ${f.label} v${v.version} current again?`, ok: "Restore" }))) return;
    say("Restoring…");
    try {
      const r = await post(`${base()}/history/restore`, { name: f.name, version: v.version });
      if (r.unchanged) { say(r.message, "info"); return; }
      say(r.message, "ok");
      if (window.onInspectionRendered) await window.onInspectionRendered(current);    // plan, code, runs, maintenance, history reload
      $("histFile").value = f.name; renderVersions();
    } catch (e) { say("Not restored:", "error", e.message); }
  }

  async function restorePoint(p) {
    const other = p.inspection_id !== current.inspection_id ? ` This point belongs to the scan of ${scanTime(p.inspection_id)}; that scan will be opened.` : "";
    if (!(await askConfirm("Everything is saved as new versions, so nothing is lost. Approvals are not restored: you review and approve again." +
                 other.replace(/\n/g, " "), { title: `Bring back this approved state (${p.kind === "execution" ? "plan + page object + tests" : "the plan"})?`, ok: "Restore" }))) return;
    say("Restoring…");
    try {
      const r = await post(`${base()}/history/restore-point`, { kind: p.kind, approval_version: p.approval_version });
      if (r.unchanged) { say(r.message, "info"); await load(); return; }
      const target = r.inspection_id === current.inspection_id ? current : await api(`/api/inspections/${encodeURIComponent(r.inspection_id)}`);
      if (target === current) { if (window.onInspectionRendered) await window.onInspectionRendered(current); }
      else { renderInspection(target); if (typeof refreshPast === "function") await refreshPast(target.inspection_id); }
      say(r.message, "ok");
    } catch (e) { say("Not restored:", "error", e.message); }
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
      renderTabs(); renderVersions(); renderPoints();
    } catch (e) {
      $("histVersions").replaceChildren(el("div", `No history: ${e.message}`, "font-size:13px;color:#64748b"));
    }
  }

  // one tab per file (Test plan / Page object / Tests) instead of a dropdown; the hidden select stays the single source
  function renderTabs() {
    const tabs = $("histTabs"); tabs.replaceChildren();
    data.files.forEach((f) => {
      const b = el("button"); b.type = "button"; b.className = "htab" + ($("histFile").value === f.name ? " on" : "");
      const cnt = el("span", `${f.versions.length} version${f.versions.length === 1 ? "" : "s"}`); cnt.className = "htab-n";
      b.append(el("b", SHORT(f.name)), el("code", f.name), cnt);
      b.addEventListener("click", () => { $("histFile").value = f.name; renderTabs(); renderVersions(); });
      tabs.appendChild(b);
    });
  }
  $("histFile").addEventListener("change", () => { renderTabs(); renderVersions(); });
  document.querySelectorAll(".histLink").forEach((b) => b.addEventListener("click", () => {
    const want = b.dataset.file === "plan" ? (n) => n === "test_plan.json" : (n) => n.startsWith("tests/");
    const f = data && data.files.find((x) => want(x.name));
    if (f) { $("histFile").value = f.name; renderTabs(); renderVersions(); }
    if (window.showStep) window.showStep("history");
  }));

  const prevPlan = window.onPlanChanged;        // chain: reload the history when a scan is opened or the plan changes
  window.onPlanChanged = function () { if (prevPlan) prevPlan(); load(); };
  const prevCode = window.onCodeChanged;        // and after every code save, approval, revision or update
  window.onCodeChanged = function () { if (prevCode) prevCode(); load(); };
})();
