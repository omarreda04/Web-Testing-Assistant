// Maintenance UI (Phase 2, step 5): rescan -> compare (Python, no tokens) -> the tester decides every change
// (optionally asking the model's opinion on an ambiguous one) -> gate G4 applies exactly those decisions.
// Then the code card shows the repaired code for review and execution approval (G3), and the runs card offers
// "Rerun changed tests". Uses $, api, current, renderInspection, refreshPast, diffView, inlineStatus and niceTime
// from index.html. Everything is written with textContent, never innerHTML: page text is untrusted.
(function () {
  const base = () => `/api/inspections/${encodeURIComponent(current.inspection_id)}`;
  // the status box under the Rescan button (same look as Plan, Code and Run); no kind = working (spinner)
  const say = (text, kind, rest) => inlineStatus("maintStatus", kind || "", text, rest);
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const STATUS = { repair: ["Clean repair", "ok"], ambiguous: ["Needs your choice", "warn"], removed: ["Removed", "bad"], unchanged: ["Unchanged", ""] };
  const RESULT = { same: "✓ Same", similar: "≈ Similar", different: "✗ Different", "only old": "Only before", "only new": "Only now" };
  const RESULT_CLASS = { same: "ok", similar: "warn" };
  let report = null, decisions = {}, lastScan = null;

  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  const chip = (t, kind) => el("span", t, "chip" + (kind ? " " + kind : ""));

  // The element cut out of its scan's screenshot (both scans keep a full-page screenshot and every element's box).
  function crop(scanId, box, label, kind) {
    const wrap = el("div", "", "mshot " + (kind || ""));
    wrap.appendChild(el("div", label, "mshot-label"));
    const area = el("div", "", "mshot-area");
    wrap.appendChild(area);
    if (!box || !box.width || !box.height) { area.appendChild(el("span", "No picture (not visible when scanned)", "mshot-none")); return wrap; }
    const pad = 16, maxW = 300, maxH = 110;
    const w = box.width + 2 * pad, h = box.height + 2 * pad, s = Math.min(1.6, maxW / w, maxH / h);
    const frame = el("div", "", "mshot-frame");
    frame.style.width = `${Math.round(w * s)}px`; frame.style.height = `${Math.round(h * s)}px`;
    const img = document.createElement("img");
    img.alt = label;
    img.style.left = `${-(box.x - pad) * s}px`; img.style.top = `${-(box.y - pad) * s}px`;
    img.onload = () => { img.style.width = `${img.naturalWidth * s}px`; };
    img.src = `/api/inspections/${encodeURIComponent(scanId)}/screenshot`;
    frame.appendChild(img);
    area.appendChild(frame);
    return wrap;
  }
  function gone(text) {
    const wrap = el("div", "", "mshot gone");
    wrap.append(el("div", "Now", "mshot-label"));
    const area = el("div", "", "mshot-area"); area.appendChild(el("span", text, "mshot-none")); wrap.appendChild(area);
    return wrap;
  }
  // before → now, side by side
  function pair(left, right) {
    const p = el("div", "", "mpair");
    p.append(left, el("div", "→", "mpair-arrow"), right);
    return p;
  }

  function evidenceTable(rows) {
    const t = el("table", "", "mevidence");
    const head = el("tr");
    ["Attribute", "Before", "Now", ""].forEach((x) => head.appendChild(el("th", x)));
    t.appendChild(el("thead")).appendChild(head);
    const tb = t.appendChild(el("tbody"));
    rows.forEach((r) => {
      const tr = el("tr");
      const res = el("td"); res.appendChild(el("span", RESULT[r.result] || r.result, "tag " + (RESULT_CLASS[r.result] || "bad")));
      tr.append(el("td", r.field, "mfield"), el("td", r.old || "—"), el("td", r.new || "—"), res);
      tb.appendChild(tr);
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
    const box = $("maintDelete"); box.replaceChildren(); box.hidden = true;
    const broken = brokenCases();
    if (broken.length) {
      box.hidden = false;
      box.appendChild(el("div", "Cases that need an element that will be gone", "mdel-title"));
      box.appendChild(el("div", "Delete them, or untick to keep them and fix them later (the code then shows them as problems and cannot be approved until fixed).", "mdel-text"));
      const row = el("div", "", "mdel-row");
      broken.forEach((c) => {
        const lab = el("label", "", "mdel-item");
        const cb = document.createElement("input"); cb.type = "checkbox"; cb.value = c; cb.checked = true;
        lab.append(cb, ` Delete ${c}`);
        row.appendChild(lab);
      });
      box.appendChild(row);
    }
    // the selected option of every change is highlighted
    document.querySelectorAll("#maintBody .mopt").forEach((o) => o.classList.toggle("on", o.querySelector("input").checked));
    document.querySelectorAll("#maintBody .mitem").forEach((c) => c.classList.toggle("decided", c.dataset.id in decisions));
    $("maintApply").disabled = open.length > 0;
    const o = $("maintOpen");
    o.className = "sel-note " + (open.length ? "warn" : "ok");
    o.textContent = open.length ? `Decide ${open.length} more change${open.length === 1 ? "" : "s"}: ${open.map((i) => i.old_id).join(", ")}` : "✓ Every change is decided.";
  }

  function itemRow(it) {
    const card = el("div", "", "mitem"); card.dataset.id = it.old_id;
    const [label, kind] = STATUS[it.status];
    const head = el("div", "", "mitem-head");
    head.append(el("span", label, "appr " + (kind === "ok" ? "ok" : kind === "warn" ? "pending" : kind === "bad" ? "bad" : "")),
                el("span", it.old_id, "mid"), el("b", `"${it.old.name}"`), el("code", it.old.locator || "", "mloc"));
    const used = [...new Set([...it.used_by_cases, ...it.used_by_tests])];
    const usedBox = el("span", "", "mused");
    if (used.length) { usedBox.appendChild(el("span", "Used by", "")); used.forEach((c) => usedBox.appendChild(chip(c))); }
    else usedBox.textContent = "Not used by any case";
    head.appendChild(usedBox);
    card.appendChild(head);
    if (it.reason) card.appendChild(el("div", it.reason, "mreason"));
    (it.notes || []).forEach((n) => card.appendChild(el("div", "Note: " + n, "tnote bug")));

    const name = `maint_${it.old_id}`;
    const before = () => crop(report.old_scan, it.old.box, "Before", "old");
    const option = (value, title, sub, visual, table) => {
      const lab = el("label", "", "mopt");
      const top = el("div", "", "mopt-top");
      const r = document.createElement("input"); r.type = "radio"; r.name = name;
      r.checked = it.old_id in decisions && decisions[it.old_id] === value;
      r.addEventListener("change", () => { decisions[it.old_id] = value; refreshApply(); });
      const t = el("div", "", "mopt-title"); t.appendChild(el("b", title)); if (sub) t.appendChild(el("code", sub, "mloc"));
      top.append(r, t);
      lab.appendChild(top);
      if (visual || table) {
        const body = el("div", "", "mopt-body");
        if (visual) body.appendChild(visual);
        if (table) body.appendChild(table);
        lab.appendChild(body);
      }
      return lab;
    };
    const opts = el("div", "", "mopts");
    it.candidates.forEach((c) => {
      opts.appendChild(option(c.new.id, `${it.status === "repair" ? "Approve: use" : "Use"} ${c.new.id} "${c.new.name}"`,
        c.new.locator || "(no unique locator)",
        pair(before(), crop(report.new_scan, c.new.box, "Now", "new")), evidenceTable(c.evidence.rows)));
    });
    const goneText = it.status === "removed" ? "Accept: the element is gone"
                   : it.status === "repair" ? "Reject: treat the element as gone" : "None of these: the element is gone";
    opts.appendChild(option(null, goneText, "",
      it.status === "removed" ? pair(before(), gone("Not on the new page")) : null, null));
    card.appendChild(opts);

    if (it.status === "ambiguous") {
      const row = el("div", "", "mask");
      const ask = el("button", "Ask the model's opinion", "secondary");
      const out = el("div", "", "tnote");
      out.hidden = true;
      ask.addEventListener("click", async () => {
        ask.disabled = true; out.hidden = false; out.className = "tnote";
        out.textContent = "Asking the model (only this element and its candidates are sent)…";
        try {
          const r = await post(`${base()}/maintenance/opinion`, { old_id: it.old_id });
          const cost = r.reused ? "reused earlier answer, no tokens" : `${r.totals.calls} call(s), ${r.totals.prompt_tokens} in / ${r.totals.completion_tokens} out tokens`;
          out.textContent = `Model's opinion: ${r.choice ? r.choice : "none of them"}. ${r.reason} (${cost}; you still decide)`;
        } catch (e) { out.textContent = `No opinion: ${e.message}`; out.className = "tnote bug"; }
        ask.disabled = false;
      });
      row.append(ask, el("span", "Optional: one small model call. You still decide.", "mhint"));
      card.append(row, out);
    }
    return card;
  }

  function render(r) {
    report = r; decisions = {};
    const body = $("maintBody"); body.replaceChildren();
    if (!r.available) {
      const n = el("div", "", "inline-status info");
      const text = el("span");
      if (r.title) text.append(el("b", r.title), " ");
      text.append(r.reason);
      n.append(el("span", "i", "st-icon"), text);
      body.appendChild(n); return;
    }
    const s = r.summary;

    // header: what is compared with what, and the counts
    const head = el("div", "", "plan-head");
    const top = el("div", "", "plan-head-top"); top.appendChild(el("span", "Comparison", "plan-title"));
    head.appendChild(top);
    const scans = el("div", "", "scan-chips");
    scans.append(chip(`Tests built on the scan of ${niceTime(r.old_inspected_at)}`), el("span", "→", "mpair-arrow small"), chip("This scan"));
    head.appendChild(scans);
    const counts = el("div", "", "scan-chips");
    counts.append(chip(`${s.unchanged} unchanged`), chip(`${s.repair} clean repair${s.repair === 1 ? "" : "s"}`, s.repair ? "ok" : ""),
                  chip(`${s.ambiguous} need${s.ambiguous === 1 ? "s" : ""} your choice`, s.ambiguous ? "warnc" : ""),
                  chip(`${s.removed} removed`, s.removed ? "bad" : ""), chip(`${s.new} new on the page`));
    head.appendChild(counts);
    body.appendChild(head);
    if (!r.has_code) body.appendChild(el("div", "There is no generated code yet: only the plan will move to this scan.", "mreason"));

    r.items.filter((it) => it.status === "repair").forEach((it) => { decisions[it.old_id] = it.candidates[0].new.id; });   // proposed, can be changed
    const changes = r.items.filter((it) => it.status !== "unchanged");
    if (changes.length) {
      const sec = el("div", "", "subsection");
      sec.append(el("h3", "Changes to decide"), el("div", "Pick what each element is now. The pictures are cut from the two scans' screenshots.", "usage"));
      changes.forEach((it) => sec.appendChild(itemRow(it)));
      body.appendChild(sec);
    }

    const same = r.items.filter((it) => it.status === "unchanged");
    if (same.length) {
      const sec = el("div", "", "subsection");
      sec.append(el("h3", "Unchanged"), el("div", "The old locator still finds exactly one element of the same kind.", "usage"));
      const t = el("table", "", "mlist");
      const hr = el("tr"); ["ID", "Name", "Locator", ""].forEach((x) => hr.appendChild(el("th", x)));
      t.appendChild(el("thead")).appendChild(hr);
      const tb = t.appendChild(el("tbody"));
      same.forEach((it) => {
        const tr = el("tr");
        const id = el("td"); id.appendChild(el("span", it.old_id, "mid"));
        const loc = el("td"); loc.appendChild(el("code", it.old.locator || "", "mloc"));
        tr.append(id, el("td", it.old.name), loc, el("td", (it.notes || []).join("; "), "mhint"));
        tb.appendChild(tr);
      });
      sec.appendChild(t);
      body.appendChild(sec);
    }
    if (r.new_elements.length) {
      const sec = el("div", "", "subsection");
      sec.append(el("h3", "New on the page"), el("div", "What you do not choose above is added to the page object, so later tests can use it.", "usage"));
      const chips = el("div", "", "scan-chips");
      r.new_elements.forEach((n) => chips.appendChild(chip(`${n.id} "${n.name}"`)));
      sec.appendChild(chips);
      body.appendChild(sec);
    }

    const nothing = r.items.every((it) => it.status === "unchanged") && !r.new_elements.length;
    const del = el("div", "", "mdel"); del.id = "maintDelete"; body.appendChild(del);
    const bar = el("div", "", "bar gatebar");
    const open = el("span"); open.id = "maintOpen";
    const note = el("div", "", "gate-note");
    note.append(el("b", "Gate G4"), el("span", "Your approval applies exactly these decisions to the plan, page object and tests."));
    const btn = el("button", nothing ? "Move the tests to this scan (G4)" : "Apply approved repairs (G4)"); btn.id = "maintApply";
    btn.addEventListener("click", apply);
    bar.append(open, el("span", "", "grow"), note, btn);
    body.appendChild(bar);
    refreshApply();
  }

  async function apply() {
    const del = [...document.querySelectorAll("#maintDelete input:checked")].map((c) => c.value);
    $("maintApply").disabled = true; say("Applying the repairs…");
    try {
      const r = await post(`${base()}/maintenance/apply`, { report_id: report.report_id, decisions, delete_cases: del });
      const res = $("maintResult"); res.replaceChildren(); res.hidden = false;
      const c = r.log.page_object_changes || {};
      res.appendChild(el("h3", "Applied (gate G4)"));
      const list = el("ul", "", "check-list");
      const add = (text, kind) => { if (!text) return; const li = el("li"); li.append(el("span", kind === "warn" ? "To do" : "Done", "tag " + (kind || "ok")), el("span", text)); list.appendChild(li); };
      if (r.code) add(`Page object: ${(c.repaired || []).length} locator(s) repaired (${(c.repaired || []).join(", ") || "none"}), ` +
        `${(c.removed || []).length} removed, ${(c.added || []).length} new member(s). The tests keep calling the same methods.`);
      add(`Plan moved to this scan${r.log.deleted_cases.length ? `; deleted ${r.log.deleted_cases.join(", ")}` : ""}. ` +
          (r.log.plan_approval_carried ? "Your plan approval was carried over." : "Approve the plan again (a kept case lost an element)."),
          r.log.plan_approval_carried ? "ok" : "warn");
      if (r.log.kept_cases_needing_a_fix.length) add(`Still to fix: ${r.log.kept_cases_needing_a_fix.join(", ")}.`, "warn");
      if (r.code) add(`Affected tests: ${r.log.affected_tests.join(", ") || "none"}. Next: review the code, approve execution (G3), then rerun.`, "warn");
      res.appendChild(list);
      if (Object.keys(r.diffs || {}).length) {
        res.append(el("h3", "What changed in the files", "mres-h"),
                   el("div", "Removed lines are red, added lines green. Review them again in the Code step before approving.", "usage"));
      }
      Object.entries(r.diffs || {}).forEach(([name, d]) => {
        res.append(diffView(d.diff, name, [`v${d.from} → v${d.to}`, name.startsWith("pages/") ? "Page Object" : "tests"]));
      });
      say("Repairs applied (G4)", "ok", "· next: review the code and approve execution (G3).");
      if (window.onInspectionRendered) await window.onInspectionRendered(current);   // plan, code and runs cards reload
    } catch (e) {
      say("Not applied:", "error", e.message);
      $("maintApply").disabled = false;
    }
  }

  async function load() {
    if (!current) return;
    if (lastScan !== current.inspection_id) { $("maintResult").hidden = true; lastScan = current.inspection_id; say(""); }
    try { render(await api(`${base()}/maintenance`)); }
    catch (e) { $("maintBody").replaceChildren(el("div", `Could not compare: ${e.message}`, "tnote bug")); }
  }

  const previous = window.onPlanChanged;        // chain after code.js and runs.js
  window.onPlanChanged = function () { if (previous) previous(); load(); };

  $("maintRescan").addEventListener("click", async () => {
    if (!current) return say("Open or inspect a page first.", "error");
    $("maintRescan").disabled = true;
    say("Rescanning…", "", "a Chrome window opens and closes by itself.");
    try {
      const data = await api("/api/inspect", { method: "POST", headers: { "Content-Type": "application/json" },
                                                body: JSON.stringify({ url: current.page.url }) });
      renderInspection(data);
      await refreshPast(data.inspection_id);
      say("Rescanned", "ok", "· the comparison is below.");
    } catch (e) { say("Rescan failed:", "error", e.message); }
    $("maintRescan").disabled = false;
  });
})();
