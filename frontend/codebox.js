// An editable code box with Python syntax colours and line numbers. No library: a coloured <pre> sits under a
// transparent <textarea>, so the text you edit is still a plain textarea (its .value is what gets saved).
// The colours are built from text nodes and <span>s with textContent, never innerHTML.
(function () {
  const KEYWORDS = new Set(("def class return import from as if elif else for while in not and or is None True False " +
    "with try except finally raise pass lambda yield assert break continue global nonlocal async await del").split(" "));
  // one pass over the text: comments, strings, decorators, words, numbers
  const TOKEN = /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|[rbfu]?"(?:\\.|[^"\\\n])*"|[rbfu]?'(?:\\.|[^'\\\n])*')|(@[A-Za-z_][\w.]*)|([A-Za-z_]\w*)|(\b\d+(?:\.\d+)?\b)/g;

  function paint(pre, text) {
    pre.replaceChildren();
    let last = 0, prevWord = "";
    const add = (t, cls) => {
      if (!t) return;
      if (!cls) { pre.appendChild(document.createTextNode(t)); return; }
      const s = document.createElement("span"); s.className = cls; s.textContent = t; pre.appendChild(s);
    };
    text.replace(TOKEN, (m, comment, str, deco, word, num, at) => {
      add(text.slice(last, at));
      if (comment) add(m, "tk-com");
      else if (str) add(m, "tk-str");
      else if (deco) add(m, "tk-deco");
      else if (num) add(m, "tk-num");
      else if (word) {
        const next = text.slice(at + m.length).match(/^\s*\(/);
        if (KEYWORDS.has(word)) add(m, "tk-kw");
        else if (prevWord === "def" || prevWord === "class") add(m, "tk-def");
        else if (word === "self") add(m, "tk-self");
        else if (next) add(m, "tk-call");
        else add(m);
        prevWord = word;
        last = at + m.length;
        return m;
      }
      prevWord = "";
      last = at + m.length;
      return m;
    });
    add(text.slice(last));
    pre.appendChild(document.createTextNode("\n"));   // keeps the last empty line the same height as in the textarea
  }

  // one line of Python with the same colours (used by the diff boxes)
  window.paintPythonLine = function (el, line) { paint(el, line); if (el.lastChild) el.removeChild(el.lastChild); };

  // name: shown in the top bar; returns { box, ta } (ta = the textarea to read and save)
  window.codeBox = function (name, content) {
    const box = document.createElement("div"); box.className = "codebox";
    const bar = document.createElement("div"); bar.className = "codebox-bar";
    const dots = document.createElement("span"); dots.className = "codebox-dots";
    for (let i = 0; i < 3; i++) dots.appendChild(document.createElement("i"));
    const title = document.createElement("span"); title.className = "codebox-name"; title.textContent = name;
    const lang = document.createElement("span"); lang.className = "codebox-lang"; lang.textContent = "Python";
    const copy = document.createElement("button"); copy.type = "button"; copy.className = "codebox-copy"; copy.textContent = "Copy";
    bar.append(dots, title, lang, copy);

    const body = document.createElement("div"); body.className = "codebox-body";
    const gutter = document.createElement("pre"); gutter.className = "codebox-gutter"; gutter.setAttribute("aria-hidden", "true");
    const area = document.createElement("div"); area.className = "codebox-area";
    const pre = document.createElement("pre"); pre.className = "codebox-hl"; pre.setAttribute("aria-hidden", "true");
    const ta = document.createElement("textarea");
    ta.className = "codebox-ta"; ta.spellcheck = false; ta.wrap = "off"; ta.value = content;
    ta.setAttribute("aria-label", name);
    area.append(pre, ta);
    body.append(gutter, area);
    box.append(bar, body);

    const refresh = () => {
      paint(pre, ta.value);
      const lines = ta.value.split("\n").length;
      gutter.textContent = Array.from({ length: lines }, (_, i) => i + 1).join("\n");
      area.style.height = `${lines * 20 + 24 + 14}px`;     // every line visible; 14 px for the sideways scrollbar
    };
    ta.addEventListener("input", refresh);
    ta.addEventListener("scroll", () => { pre.scrollLeft = ta.scrollLeft; });
    ta.addEventListener("keydown", (e) => {                // Tab inserts 4 spaces instead of leaving the box
      if (e.key !== "Tab" || e.shiftKey) return;
      e.preventDefault();
      const s = ta.selectionStart;
      ta.setRangeText("    ", s, ta.selectionEnd, "end");
      refresh();
    });
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(ta.value); copy.textContent = "Copied"; }
      catch (e) { ta.select(); copy.textContent = "Press Ctrl+C"; }
      setTimeout(() => { copy.textContent = "Copy"; }, 1500);
    });
    refresh();
    return { box, ta };
  };
})();
