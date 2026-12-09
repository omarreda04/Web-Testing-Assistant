// Maintenance UI (Phase 2, step 5): rescan -> compare (Python, no tokens) -> the tester decides every change
// (optionally asking the model's opinion on an ambiguous one) -> gate G4 applies exactly those decisions.
// Then the code card shows the repaired code for review and execution approval (G3), and the runs card offers
// "Rerun changed tests". Uses $, api, current, renderInspection, refreshPast and diffView from index.html.
// Everything is written with textContent, never innerHTML: page text is untrusted.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  const say = (text, kind) => { const n = $("maintStatus"); n.textContent = text; n.style.color = kind === "error" ? "#b91c1c" : kind === "ok" ? "#15803d" : ""; };
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const STATUS = { repair: ["Clean repair", "#dcfce7;color:#166534"], ambiguous: ["Needs your choice", "#fef3c7;color:#92400e"],
                   removed: ["Removed", "#fee2e2;color:#991b1b"], unchanged: ["Unchanged", "#e2e8f0;color:#334155"] };
  const RESULT = { same: "✓ same", similar: "≈ similar", different: "✗ different", "only old": "only before", "only new": "only now" };
  let report = null, decisions = {}, lastScan = null;

  function el(tag, text, css) {
    const n = document.createElement(tag);
    if (text) n.textContent = text;
    if (css) n.style.cssText = css;
    return n;
  }

  // The element cut out of its scan's screenshot (both scans keep a full-page screenshot and every element's box).
  function crop(scanId, box, label) {
    const wrap = el("div", "", "display:inline-block;margin:2px 8px 2px 0;vertical-align:top;font-size:11px;color:#64748b");
    if (!box || !box.width || !box.height) { wrap.textContent = `${label}: no picture (not visible when scanned)`; return wrap; }
    const pad = 12, maxW = 220, maxH = 80;
    const w = box.width + 2 * pad, h = box.height + 2 * pad, s = Math.min(1, maxW / w, maxH / h);
    const frame = el("div", "", `position:relative;overflow:hidden;width:${Math.round(w * s)}px;height:${Math.round(h * s)}px;border:1px solid #cbd5e1;border-radius:4px;background:#fff`);
    const img = document.createElement("img");
    img.alt = label;
    img.style.cssText = `position:absolute;left:${-(box.x - pad) * s}px;top:${-(box.y - pad) * s}px;max-width:none`;
    img.onload = () => { img.style.width = `${img.naturalWidth * s}px`; };
    img.src = `/api/inspections/${encodeURIComponent(scanId)}/screenshot`;
    frame.appendChild(img);
    wrap.append(el("div", label), frame);
    return wrap;
  }

  function evidenceTable(rows) {
    const t = el("table", "", "font-size:12px;margin:4px 0;width:auto");
    const head = el("tr");
    ["", "before", "now", ""].forEach((x) => head.appendChild(el("th", x)));
    t.appendChild(head);
    rows.forEach((r) => {
      const tr = el("tr");
      tr.append(el("td", r.field), el("td", r.old || "—"), el("td", r.new || "—"),
                el("td", RESULT[r.result] || r.result, r.result === "same" ? "color:#166534" : r.result === "similar" ? "color:#92400e" : "color:#991b1b"));
      t.appendChild(tr);
    });
    return t;
  }

  // Cases that need an element that will be gone (removed, or "none of these").
  function brokenCases() {
    const out = new Set();
    report.items.forEach((it) => {
      if (it.status !== "unchanged" && decisions[it.old_id] === null) [...it.used_by_cases, ...it.used_by_tests].forEach((c) => out.add(c));
    });
    return [...out].sort((a, b) => +a.split("-")[1] - +b.split("-")[1]);
  }

  function refreshApply() {
    const open = report.items.filter((it) => it.status !== "unchanged" && !(it.old_id in decisions));
    const box = $("maintDelete"); box.replaceChildren();
    const broken = brokenCases();
    if (broken.length) {
      box.appendChild(el("div", "These cases need an element that will be gone. Delete them, or keep them and fix them later (the code then shows them as problems and cannot be approved until fixed):", "font-size:13px;margin:6px 0 2px"));
      broken.forEach((c) => {
        const lab = el("label", "", "margin-right:12px;font-size:13px");
        const cb = document.createElement("input"); cb.type = "checkbox"; cb.value = c; cb.checked = true;
        lab.append(cb, ` delete ${c}`);
        box.appendChild(lab);
      });
    }
    $("maintApply").disabled = open.length > 0;
    $("maintOpen").textContent = open.length ? `Decide ${open.length} more change(s): ${open.map((i) => i.old_id).join(", ")}` : "Every change is decided.";
  }

  function itemRow(it) {
    const row = el("div", "", "border:1px solid #e2e8f0;border-radius:8px;padding:8px 10px;margin:8px 0");
    const [label, color] = STATUS[it.status];
    const top = el("div", "", "display:flex;gap:8px;align-items:center;flex-wrap:wrap");
    top.append(el("span", label, `background:${color};padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600`),
               el("b", `${it.old_id} "${it.old.name}"`), el("code", it.old.locator || "", "font-size:12px"));
    const used = [...new Set([...it.used_by_cases, ...it.used_by_tests])];
    top.appendChild(el("span", used.length ? `used by ${used.join(", ")}` : "not used by any case", "font-size:12px;color:#64748b"));
    row.appendChild(top);
    if (it.reason) row.appendChild(el("div", it.reason, "font-size:13px;margin:4px 0"));
    (it.notes || []).forEach((n) => row.appendChild(el("div", "Note: " + n, "font-size:12px;color:#92400e")));
    const pics = el("div"); pics.appendChild(crop(report.old_scan, it.old.box, "before"));
    row.appendChild(pics);

    const name = `maint_${it.old_id}`;
    const choice = (value, text) => {
      const lab = el("label", "", "display:block;font-size:13px;margin:3px 0;cursor:pointer");
      const r = document.createElement("input"); r.type = "radio"; r.name = name;
      r.checked = decisions[it.old_id] === value && it.old_id in decisions;
      r.addEventListener("change", () => { decisions[it.old_id] = value; refreshApply(); });
      lab.append(r, " " + text);
      return lab;
    };
    it.candidates.forEach((c) => {
      const box = el("div", "", "margin:6px 0 6px 4px;padding-left:8px;border-left:3px solid #cbd5e1");
      box.appendChild(choice(c.new.id, `${it.status === "repair" ? "Approve: use" : "Use"} ${c.new.id} "${c.new.name}" → ${c.new.locator || "(no unique locator)"}`));
      box.appendChild(crop(report.new_scan, c.new.box, "now"));
      box.appendChild(evidenceTable(c.evidence.rows));
      row.appendChild(box);
    });
    row.appendChild(choice(null, it.status === "removed" ? "Accept: the element is gone"
                                : it.status === "repair" ? "Reject: treat the element as gone" : "None of these: the element is gone"));
    if (it.status === "ambiguous") {
      const ask = el("button", "Ask the model's opinion", "margin-top:4px");
      const out = el("div", "", "font-size:13px;margin-top:4px");
      ask.addEventListener("click", async () => {
        ask.disabled = true; out.textContent = "Asking the model (only this element and its candidates are sent)...";
        try {
          const r = await post(`${base()}/maintenance/opinion`, { old_id: it.old_id });
          const cost = r.reused ? "reused earlier answer, no tokens" : `${r.totals.calls} call(s), ${r.totals.prompt_tokens} in / ${r.totals.completion_tokens} out tokens`;
          out.textContent = `Model's opinion: ${r.choice ? r.choice : "none of them"}. ${r.reason} (${cost}; you still decide)`;
        } catch (e) { out.textContent = `No opinion: ${e.message}`; out.style.color = "#b91c1c"; }
        ask.disabled = false;
      });
      row.append(ask, out);
    }
    return row;
  }

  function render(r) {
    report = r; decisions = {};
    const body = $("maintBody"); body.replaceChildren();
    if (!r.available) { body.appendChild(el("div", r.reason, "font-size:13px;color:#64748b")); return; }
    const s = r.summary;
    body.appendChild(el("div", `Tests built on scan ${r.old_scan} (${(r.old_inspected_at || "").slice(0, 16).replace("T", " ")}) compared with this scan ${r.new_scan}: ` +
      `${s.unchanged} unchanged, ${s.repair} clean repair(s), ${s.ambiguous} need your choice, ${s.removed} removed, ${s.new} new on the page.`, "font-size:14px"));
    if (!r.has_code) body.appendChild(el("div", "There is no generated code yet: only the plan will move to this scan.", "font-size:13px;color:#64748b"));
    r.items.filter((it) => it.status === "repair").forEach((it) => { decisions[it.old_id] = it.candidates[0].new.id; });   // proposed, can be changed
    r.items.filter((it) => it.status !== "unchanged").forEach((it) => body.appendChild(itemRow(it)));
    const same = r.items.filter((it) => it.status === "unchanged");
    if (same.length) {
      const d = el("details", "", "margin:8px 0;font-size:13px");
      d.appendChild(el("summary", `${same.length} unchanged element(s): the old locator still finds exactly one element of the same kind`));
      same.forEach((it) => d.appendChild(el("div", `${it.old_id} "${it.old.name}" ${it.old.locator || ""}` + (it.notes.length ? ` (note: ${it.notes.join("; ")})` : ""))));
      body.appendChild(d);
    }
    if (r.new_elements.length) body.appendChild(el("div", "New on the page (what you do not choose above is added to the page object, so later tests can use it): " +
      r.new_elements.map((n) => `${n.id} "${n.name}"`).join(", "), "font-size:13px;margin:6px 0"));
    const nothing = r.items.every((it) => it.status === "unchanged") && !r.new_elements.length;
    body.append(el("div", "", "")); const del = el("div"); del.id = "maintDelete"; body.appendChild(del);
    const bar = el("div", "", "display:flex;gap:10px;align-items:center;margin-top:8px");
    const btn = el("button", nothing ? "Move the tests to this scan (G4)" : "Apply approved repairs (G4)"); btn.id = "maintApply";
    const open = el("span", "", "font-size:13px"); open.id = "maintOpen";
    btn.addEventListener("click", apply);
    bar.append(btn, open); body.appendChild(bar);
    refreshApply();
  }

  async function apply() {
    const del = [...document.querySelectorAll("#maintDelete input:checked")].map((c) => c.value);
    $("maintApply").disabled = true; say("Applying...");
    try {
      const r = await post(`${base()}/maintenance/apply`, { report_id: report.report_id, decisions, delete_cases: del });
      const res = $("maintResult"); res.replaceChildren(); res.hidden = false;
      const c = r.log.page_object_changes || {};
      res.appendChild(el("b", "Applied (gate G4)."));
      const lines = [
        r.code ? `Page object: ${(c.repaired || []).length} locator(s) repaired (${(c.repaired || []).join(", ") || "none"}), ` +
          `${(c.removed || []).length} removed, ${(c.added || []).length} new member(s). The tests keep calling the same methods.` : "",
        `Plan moved to this scan${r.log.deleted_cases.length ? `; deleted ${r.log.deleted_cases.join(", ")}` : ""}; case texts unchanged. ` +
          (r.log.plan_approval_carried ? "Your plan approval was carried over." : "Approve the plan again (a kept case lost an element)."),
        r.log.kept_cases_needing_a_fix.length ? `Still to fix: ${r.log.kept_cases_needing_a_fix.join(", ")}.` : "",
        r.code ? `Affected tests: ${r.log.affected_tests.join(", ") || "none"}. Next: review the code below, approve execution (G3), then "Rerun changed tests".` : "",
      ];
      lines.filter(Boolean).forEach((t) => res.appendChild(el("div", t, "font-size:13px;margin:3px 0")));
      Object.entries(r.diffs || {}).forEach(([name, d]) => {
        res.appendChild(el("div", `${name}: v${d.from} → v${d.to}`, "font-size:13px;font-weight:600;margin-top:6px"));
        res.appendChild(diffView(d.diff));
      });
      say("Repairs applied.", "ok");
      if (window.onInspectionRendered) await window.onInspectionRendered(current);   // plan, code and runs cards reload
    } catch (e) {
      say(`Not applied: ${e.message}`, "error");
      $("maintApply").disabled = false;
    }
  }

  async function load() {
    if (!current) return;
    if (lastScan !== current.inspection_id) { $("maintResult").hidden = true; lastScan = current.inspection_id; say(""); }
    try { render(await api(`${base()}/maintenance`)); }
    catch (e) { $("maintBody").replaceChildren(el("div", `Could not compare: ${e.message}`, "font-size:13px;color:#b91c1c")); }
  }

  const previous = window.onPlanChanged;        // chain after code.js and runs.js
  window.onPlanChanged = function () { if (previous) previous(); load(); };

  $("maintRescan").addEventListener("click", async () => {
    if (!current) return say("Open or inspect a page first.", "error");
    $("maintRescan").disabled = true;
    say("Rescanning... a Chrome window will open and close by itself.");
    try {
      const data = await api("/api/inspect", { method: "POST", headers: { "Content-Type": "application/json" },
                                                body: JSON.stringify({ url: current.page.url }) });
      renderInspection(data);
      await refreshPast(data.inspection_id);
      say("Rescanned. The comparison is below.", "ok");
    } catch (e) { say(`Rescan failed: ${e.message}`, "error"); }
    $("maintRescan").disabled = false;
  });
})();
