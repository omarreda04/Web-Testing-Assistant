// App shell: home screen with one card per page, the step bar (Inspect > Plan G2 > Code G3 > Run > Maintain G4 > History),
// one step on screen at a time, the scan side panel, and the address (#/scan/<id>/<step>) so a reload keeps your place.
// It only shows and hides the existing cards; their logic stays in index.html, plan.js, code.js, runs.js,
// maintenance.js and history.js. textContent only, never innerHTML: page data and model output are untrusted.
(function () {
  const STEPS = [
    { id: "inspect", name: "Inspect" },
    { id: "plan", name: "Plan", gate: "G2" },
    { id: "code", name: "Code", gate: "G3" },
    { id: "run", name: "Run" },
    { id: "maintain", name: "Maintain", gate: "G4", tool: "↻" },     // tools: open at any time, not steps to finish
    { id: "history", name: "History", tool: "⟲" },
  ];
  const PANEL_STEPS = new Set(["inspect"]);   // not on Plan and Code: the table and the code need the full width
  let step = "inspect";
  let states = {};

  function el(tag, text, cls) {
    const n = document.createElement(tag);
    if (text !== undefined && text !== null && text !== "") n.textContent = text;
    if (cls) n.className = cls;
    return n;
  }
  // one readable local time everywhere: "10 Dec 2026, 20:59"
  const when = (iso) => {
    const d = new Date(iso);
    return isNaN(d) ? (iso || "") : niceTime(iso);
  };
  const host = (url) => { try { const u = new URL(url); return u.host + (u.pathname === "/" ? "/" : u.pathname); } catch (e) { return url; } };
  // the same page key as the server (versions.suite_id_for_url): host + path, lower case, other characters -> "-"
  const suiteOf = (url) => { try { const u = new URL(url); return (u.host + u.pathname).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80).replace(/-+$/, "") || "page"; } catch (e) { return url; } };
  window.suiteOf = suiteOf;

  // ---------------------------------------------------------------- screens and steps
  function setHash() {
    const h = current ? `#/scan/${encodeURIComponent(current.inspection_id)}/${step}` : "#/pages";
    if (location.hash !== h) history.replaceState(null, "", h);
  }
  const markLinks = (which) => { $("linkAbout").classList.toggle("active", which === "about"); $("linkWork").classList.toggle("active", which === "work"); };

  // the workspace: inspect a page + your pages
  function showHome() {
    current = null;
    setStatus("");            // a message about the page you left ("Done: 4 elements found.") does not belong here
    $("landing").hidden = true;
    $("home").hidden = false; $("result").hidden = true; $("steps").hidden = true; $("scanPick").hidden = true;
    $("crumb").replaceChildren();
    document.body.classList.add("on-home");
    markLinks("work");
    setHash();
    loadPages();
  }

  // the landing page: what the project is and how it works
  function showLanding() {
    current = null;
    setStatus("");
    $("landing").hidden = false;
    $("home").hidden = true; $("result").hidden = true; $("steps").hidden = true; $("scanPick").hidden = true;
    $("crumb").replaceChildren();
    document.body.classList.add("on-home");
    markLinks("about");
    if (location.hash !== "#/") history.replaceState(null, "", "#/");
    window.scrollTo(0, 0);
  }

  function showStep(id) {
    if (!STEPS.some((s) => s.id === id)) id = "inspect";
    step = id;
    $("home").hidden = true; $("landing").hidden = true; $("result").hidden = false; $("steps").hidden = false; $("scanPick").hidden = false;
    document.body.classList.remove("on-home");
    markLinks("");
    document.querySelectorAll(".step-section").forEach((s) => { s.hidden = s.dataset.step !== id; });
    document.body.dataset.step = id;
    const panel = PANEL_STEPS.has(id);
    $("panel").hidden = !panel;
    document.body.classList.toggle("with-panel", panel);
    renderSteps();
    setHash();
    window.scrollTo(0, 0);
    if (panel) drawHighlights();
    refreshSteps();
  }
  window.showStep = showStep;

  function renderSteps() {
    const nav = $("steps"); nav.replaceChildren();
    STEPS.forEach((s, i) => {
      if (s.tool && !STEPS[i - 1].tool) nav.append(el("span", "", "steps-gap"), el("span", "Tools", "steps-tools-label"));
      else if (i) nav.appendChild(el("span", "›", "chev"));
      const st = states[s.id] || "todo";
      const item = el("button", "", "step" + (s.tool ? " tool" : "") + (s.id === step ? " active" : ""));
      item.type = "button";
      if (s.tool) {
        item.append(el("span", s.tool, "tool-ic"), el("span", s.name));
        if (st === "wait") item.appendChild(el("span", "", "tool-dot"));      // e.g. maintenance waiting after a rescan
      } else {
        item.append(el("span", { done: "✓", wait: "!", fail: "✕", pending: "…" }[st] || String(i + 1), "dot " + st), el("span", s.name));
      }
      if (s.gate) item.appendChild(el("span", (st === "locked" ? "🔒 " : "") + s.gate, "gate" + (st === "done" ? " ok" : "")));
      item.title = TITLES[s.id](st);
      item.addEventListener("click", () => showStep(s.id));
      nav.appendChild(item);
    });
  }
  const TITLES = {
    inspect: (st) => st === "done" ? "Goal and selected elements saved"
      : "Pending: write a goal, tick at least one element and click Save goal and selected elements",
    plan: (st) => ({ done: "Plan approved (G2)", wait: "A plan is waiting for your review and approval (G2)", todo: "No plan yet" }[st] || ""),
    code: (st) => ({ done: "Execution approved (G3)", wait: "Code is waiting for your review and approval (G3)", locked: "Approve the plan first (G2)", todo: "No code yet" }[st] || ""),
    run: (st) => ({ done: "The last run passed", fail: "The last run had failures", locked: "Approve execution first (G3)", todo: "Not run yet" }[st] || ""),
    maintain: (st) => ({ wait: "The tests were built on another scan: compare and repair (G4)", todo: "Nothing to maintain: the tests belong to this scan" }[st] || ""),
    history: () => "Versions, restore points and model usage",
  };

  // The status of every step, from the same endpoints the cards use (no model call).
  let refreshing = null;
  async function refreshSteps() {
    if (!current) return;
    const id = current.inspection_id, base = `/api/inspections/${encodeURIComponent(id)}`;
    const get = (p) => api(base + p).catch(() => null);
    if (refreshing) return refreshing;
    refreshing = (async () => {
      const [sel, plan, code, runs, maint] = await Promise.all([get("/selection"), get("/plan"), get("/code"), get("/runs"), get("/maintenance")]);
      if (!current || current.inspection_id !== id) return;
      const planOk = plan && plan.exists && plan.approval && !plan.stale;
      const codeOk = code && code.exists && code.approval && !code.stale;
      const last = (runs || [])[0];
      const failed = last && last.summary && ((last.summary.failed || 0) + (last.summary.error || 0)) > 0;
      states = {
        // Inspect is done only once a goal AND at least one element are saved for this scan
        inspect: sel && (sel.goal || "").trim() && (sel.element_ids || []).length ? "done" : "pending",
        plan: planOk ? "done" : plan && plan.exists && !plan.stale ? "wait" : "todo",
        code: !planOk ? "locked" : codeOk ? "done" : code && code.exists && !code.stale ? "wait" : "todo",
        run: !codeOk ? "locked" : !last ? "todo" : failed ? "fail" : "done",
        maintain: maint && maint.available ? "wait" : "todo",
        history: "todo",
      };
      renderSteps();
    })().finally(() => { refreshing = null; });
    return refreshing;
  }
  window.refreshSteps = refreshSteps;
  const later = (() => { let t; return () => { clearTimeout(t); t = setTimeout(refreshSteps, 150); }; })();

  // ---------------------------------------------------------------- a scan is shown
  function onScan(data) {
    $("crumb").replaceChildren(el("span", "/", "muted"), el("b", data.page.title || "(no title)"), el("span", host(data.page.url), "muted mono"));
    renderPanelList(data);
    fillScans(data);
    const next = window.nextStep || step;
    window.nextStep = null;
    states = {};
    showStep(next);
  }

  // the scans of this page only (v1 and v2 of the same URL), newest first
  async function fillScans(data) {
    const sel = $("past");
    try {
      const all = await api("/api/inspections");
      const mine = all.filter((i) => suiteOf(i.url) === suiteOf(data.page.url));
      sel.replaceChildren();
      mine.forEach((i, n) => sel.appendChild(new Option(`${when(i.inspected_at)} · ${plural(i.element_count, "element")}${n === 0 ? " (newest)" : ""}`, i.inspection_id)));
      sel.value = data.inspection_id;
    } catch (e) { /* the list is a convenience */ }
  }
  window.refreshPast = async function (selectId) { if (current) await fillScans(current); if (selectId) $("past").value = selectId; };

  // ---------------------------------------------------------------- the scan panel
  function renderPanelList(data) {
    const body = $("panelList"); body.replaceChildren();
    const rows = [...data.elements.filter((e) => e.visible), ...(data.outputs || []).filter((o) => o.visible)];
    rows.forEach((e) => {
      const id = e.element_id || e.output_id;
      const tr = el("tr");
      tr.append(el("td", "", ""), el("td", e.display_name || e.text || (e.output_id ? "(empty)" : "(no name)")),
                el("td", e.output_id ? (e.role || e.tag) : (e.type ? `${e.tag} (${e.type})` : e.tag), "muted small"));
      tr.firstChild.appendChild(el("span", id, "eid" + (e.output_id ? " out" : "")));
      tr.addEventListener("mouseenter", () => { window.hoverId = id; drawHighlights(); });
      tr.addEventListener("mouseleave", () => { window.hoverId = null; drawHighlights(); });
      body.appendChild(tr);
    });
  }
  $("panelFold").addEventListener("click", () => document.body.classList.toggle("panel-folded"));
  $("panelWide").addEventListener("click", () => { document.body.classList.toggle("panel-wide"); fitShot(); drawHighlights(); });

  // any el_N / out_N written in the main area (plan texts, code, maintenance) lights up in the screenshot on hover
  document.addEventListener("mouseover", (e) => {
    const t = e.target;
    if (!t || !t.closest || !t.closest("main")) return;
    const id = t.classList && t.classList.contains("eid") ? t.textContent.trim() : null;
    if (id !== (window.hoverId || null) && (id || window.hoverId)) { window.hoverId = id; drawHighlights(); }
  });

  // ---------------------------------------------------------------- home: one card per page
  // four segments, one per step: green = done, yellow = the stage you are at now, red = last run failed, grey = not yet
  // (Maintain and History are tools, not steps; a waiting maintenance shows in the card's label)
  const SEGMENTS = ["Inspect", "Plan (G2)", "Code (G3)", "Run"];
  function pageState(p) {
    const r = p.last_run, s = (r && r.summary) || {};
    const fails = (s.failed || 0) + (s.error || 0);
    const maintain = p.plan.on_older_scan || p.code.on_older_scan;
    const done = [!!(p.inspect && p.inspect.done), p.plan.approved, p.code.approved, !!r && !fails];
    // like the step bar at the top: a step only counts while every step before it is done, so after a restore
    // or a maintenance (approvals cancelled) an older passing run no longer shows green
    for (let i = 1; i < done.length; i++) done[i] = done[i] && done[i - 1];
    const seg = ["", "", "", ""];
    done.forEach((d, i) => { if (d) seg[i] = "d"; });
    if (r && fails && done[2]) seg[3] = "f";
    // the current stage: the first step that is not done yet (a rescan waiting for maintenance shows in the label)
    const cur = maintain ? -1 : done.indexOf(false);
    if (cur >= 0 && seg[cur] !== "f") seg[cur] = "c";

    let pill = ["warn", "Inspect: save a goal and the elements"], next = "inspect";
    if (!done[0]) { /* stays at Inspect */ }
    else if (!p.plan.exists) { pill = ["info", "Ready for a test plan"]; next = "plan"; }
    else if (!p.plan.approved) { pill = ["warn", `Plan v${p.plan.version} waiting for approval (G2)`]; next = "plan"; }
    else if (!p.code.exists) { pill = ["info", "Plan approved, no code yet"]; next = "code"; }
    else if (!p.code.approved) { pill = ["warn", "Code waiting for approval (G3)"]; next = "code"; }
    else if (!r) { pill = ["info", "Ready to run"]; next = "run"; }
    else if (fails) { pill = ["bad", `Last run: ${fails} failed, ${s.passed || 0} passed`]; next = "run"; }
    else { pill = ["ok", `Last run: ${s.passed || 0} / ${(s.passed || 0) + fails} passed`]; next = "run"; }
    if (maintain) { pill = ["warn", "Rescanned: maintenance waiting (G4)"]; next = "maintain"; }
    return { seg, pill, next };
  }

  async function loadPages() {
    const box = $("pageCards");
    try {
      const pages = await api("/api/pages");
      box.replaceChildren();
      $("pagesEmpty").hidden = pages.length > 0;
      pages.forEach((p) => {
        const st = pageState(p);
        const card = el("button", "", "card page-card"); card.type = "button";
        const top = el("div", "", "page-card-top");
        const title = el("b", p.title || "(no title)"); title.title = p.title || "";
        top.append(title, el("span", "", "grow"), el("span", when(p.latest_at), "small muted"));
        const bar = el("div", "", "mini-steps");
        st.seg.forEach((s, i) => { const seg = el("i", "", s); seg.title = SEGMENTS[i]; bar.appendChild(seg); });
        const foot = el("div", "", "page-card-foot");
        foot.append(el("span", st.pill[1], "pill " + st.pill[0]), el("span", "", "grow"),
                    el("span", `${plural(p.scans, "scan")}${p.bugs ? ` · ${plural(p.bugs, "bug")}` : ""}`, "small muted"));
        const url = el("div", host(p.url), "small muted mono page-card-url"); url.title = p.url;
        card.append(top, url, bar, foot);
        card.addEventListener("click", () => openScan(p.latest_scan, st.next));
        box.appendChild(card);
      });
    } catch (e) { box.replaceChildren(el("div", `Could not load your pages: ${e.message}`, "small muted")); }
  }
  window.loadPages = loadPages;

  async function openScan(id, wanted) {
    try {
      window.nextStep = wanted || "inspect";
      renderInspection(await api(`/api/inspections/${encodeURIComponent(id)}`));
      setStatus("");
    } catch (e) { setStatus(`Could not open it: ${e.message}`, "error"); showHome(); }
  }

  // ---------------------------------------------------------------- wiring
  const prevRendered = window.onInspectionRendered;          // plan.js: reload plan, code, runs, maintenance, history
  window.onInspectionRendered = async function (data) { onScan(data); if (prevRendered) await prevRendered(data); later(); };
  const prevPlan = window.onPlanChanged;
  window.onPlanChanged = function () { if (prevPlan) prevPlan(); later(); };
  const prevCode = window.onCodeChanged;
  window.onCodeChanged = function () { if (prevCode) prevCode(); later(); };
  window.onRunFinished = later;

  $("homeLink").addEventListener("click", showHome);
  window.addEventListener("hashchange", route);

  async function route() {
    const m = location.hash.match(/^#\/scan\/([^/]+)\/?([a-z]*)/);
    if (!m) { if (location.hash.startsWith("#/pages")) showHome(); else showLanding(); return; }
    const id = decodeURIComponent(m[1]);
    if (current && current.inspection_id === id) { if (m[2] && m[2] !== step) showStep(m[2]); return; }
    await openScan(id, m[2] || "inspect");
  }
  route();          // "#/" or nothing: the landing page; "#/pages": the workspace; "#/scan/…": a page's steps
})();
