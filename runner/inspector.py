import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent

# Read ONLY the browser setting from .env. load_dotenv() would also copy the API key into this
# process, and the runner must never hold secrets. The backend normally passes BROWSER_CHANNEL itself.
BROWSER_CHANNEL = os.getenv("BROWSER_CHANNEL") or dotenv_values(ROOT / ".env").get("BROWSER_CHANNEL") or None
OUT_DIR = ROOT / "storage" / "inspections"
SHOT_DIR = ROOT / "storage" / "screenshots"

SCHEMA_VERSION = "1.4"   # 1.2 adds "outputs"; 1.3 adds "off_screen", "source_text" and the "-contains" role locators;
                         # 1.4 adds message boxes found by name ("found_by", "class_names"); hidden outputs have no text
VIEWPORT = {"width": 1280, "height": 720}  # fixed, so inspections are comparable
NAV_TIMEOUT_MS = 30_000
TEXT_LIMIT = 3000

# JavaScript that runs INSIDE the page. It only reads data, it never clicks or types.
EXTRACT_JS = r"""
() => {
  const selector = 'a, button, input:not([type="hidden"]), select, textarea, [role="button"], [onclick]';
  const nodes = Array.from(document.querySelectorAll(selector));
  const pageWidth = document.documentElement.scrollWidth;
  return nodes.map((el, i) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    const left = rect.left + window.scrollX, top = rect.top + window.scrollY;
    // Moved completely outside the page on purpose (e.g. a "skip to content" link at top:-160px that only
    // appears on keyboard focus). It has a size, but nobody can see or click it as the page is shown.
    // Only for elements WITH a size: a display:none element has a 0x0 box at 0,0 and is "hidden", not off-screen.
    const hasSize = rect.width > 0 && rect.height > 0;
    const offScreen = hasSize && (left + rect.width <= 0 || top + rect.height <= 0 || left >= pageWidth);
    let label = '';
    if (el.id) {
      const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
      if (l) label = l.innerText.trim();
    }
    if (!label && el.closest('label')) label = el.closest('label').innerText.trim();
    return {
      index: i,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      visible_text: (el.innerText || '').trim().slice(0, 100),
      // The text as written in the HTML, before CSS changes it (text-transform shows "Practice" as "PRACTICE").
      // The browser names elements from this text, so role locators may need it.
      source_text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 100),
      // For elements with no text (e.g. a logo link holding only an image): the image's alt text or the element's
      // title, which the browser then uses as its name.
      text_alternative: ((el.querySelector('img[alt]') || {}).alt || el.getAttribute('title') || '').trim().slice(0, 100),
      label: label,
      attributes: {
        id: el.getAttribute('id') || '',
        name: el.getAttribute('name') || '',
        placeholder: el.getAttribute('placeholder') || '',
        href: el.getAttribute('href') || '',
        value: el.type === 'password' ? '' : (el.getAttribute('value') || ''),
        role: el.getAttribute('role') || '',
        'aria-label': el.getAttribute('aria-label') || '',
        'data-test': el.getAttribute('data-test') || '',
        'data-testid': el.getAttribute('data-testid') || ''
      },
      constraints: {
        required: !!el.required,
        readonly: !!el.readOnly,
        maxlength: el.getAttribute('maxlength') || '',
        minlength: el.getAttribute('minlength') || '',
        pattern: el.getAttribute('pattern') || '',
        checked: (el.type === 'checkbox' || el.type === 'radio') ? el.checked : null
      },
      options: el.tagName === 'SELECT'
        ? Array.from(el.options).map(o => ({ value: o.value, text: o.text.trim() }))
        : null,
      box: {
        x: Math.round(left),
        y: Math.round(top),
        width: Math.round(rect.width),
        height: Math.round(rect.height)
      },
      off_screen: offScreen,
      visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none' && !offScreen,
      enabled: !el.disabled
    };
  });
}
"""


# JavaScript for OUTPUT elements: places where the page shows results (status lines, alerts,
# headings). They are not interactive, but test assertions need verified locators for them too.
# Many sites mark their message box only by name (<div id="error">, class="error-message-container"), with no
# role or aria-live: such a box counts too ("message box") when its own id or class says so, it is not a control,
# holds no controls and is not inside another output. Without it a test can only search the whole page for the
# text, which also finds the same words elsewhere (e.g. in the page's instructions).
OUTPUT_JS = r"""
() => {
  const selector = '[role="status"], [role="alert"], [aria-live], output, h1, h2, h3';
  const NAME = /(^|[-_\s])(error|errors|alert|alerts|message|messages|msg|flash|notice|notification|toast|feedback|success|warning|validation|result)([-_\s]|$)/i;
  const BOX_TAGS = 'div, span, p, section, small, strong';
  const CONTROLS = 'a, button, input, select, textarea, [role="button"], [role="link"]';
  const found = new Set(document.querySelectorAll(selector));
  const named = [];
  for (const el of document.querySelectorAll(BOX_TAGS)) {
    if (named.length >= 10) break;
    const cls = typeof el.className === 'string' ? el.className : '';
    if (found.has(el) || !(NAME.test(el.id || '') || NAME.test(cls))) continue;
    if (el.querySelector(CONTROLS) || el.querySelectorAll('*').length > 5) continue;
    if ([...found, ...named].some((o) => o.contains(el) || el.contains(o))) continue;  // one box, not its parts
    named.push(el);
  }
  const all = [...found].map((el) => [el, false]).concat(named.map((el) => [el, true]));
  return all.map(([el, byName], i) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    const tag = el.tagName.toLowerCase();
    const implicitRole = /^h[1-6]$/.test(tag) ? 'heading' : (tag === 'output' ? 'status' : '');
    const visible = rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none'
                    && style.opacity !== '0';
    return {
      index: i,
      tag: tag,
      role: el.getAttribute('role') || implicitRole,
      found_by: byName ? 'name' : 'role',            // "name" = a message box found by its id or class
      class_names: byName ? cls_of(el) : [],
      // a hidden box showed nothing: text it holds but never showed must not count as observed
      text: visible ? (el.innerText || '').trim().slice(0, 200) : '',
      source_text: (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 200),
      attributes: {
        id: el.getAttribute('id') || '',
        'aria-live': el.getAttribute('aria-live') || '',
        'data-test': el.getAttribute('data-test') || '',
        'data-testid': el.getAttribute('data-testid') || ''
      },
      box: {
        x: Math.round(rect.left + window.scrollX),
        y: Math.round(rect.top + window.scrollY),
        width: Math.round(rect.width),
        height: Math.round(rect.height)
      },
      visible: visible
    };
  });
  function cls_of(el) {
    const cls = typeof el.className === 'string' ? el.className : '';
    return cls.split(/\s+/).filter((c) => NAME.test(c)).slice(0, 3);
  }
}
"""


def _add_candidate(candidates, strategy, value, locator, code):
    """Count how many elements a locator matches on the live page and record it. Returns the count."""
    try:
        count = locator.count()
    except PlaywrightError:
        return None  # invalid selector (odd characters in an attribute): skip it
    candidates.append({
        "strategy": strategy,
        "value": value,
        "playwright": code,  # exact code a later phase can reuse
        "match_count": count,
        "unique": count == 1,
    })
    return count


def _add_role_candidate(candidates, page, role, name, source_name=""):
    """Role + exact name. If that finds NOTHING, try the text as written in the HTML, then "name contains".

    We read the name as shown (innerText), but get_by_role compares with the browser's accessible name,
    and CSS can make them differ:
      - text-transform shows "Practice" as "PRACTICE": the exact HTML text (source_name) fixes it, and stays
        a strong exact locator. "Contains" would not do here: "Practice Test Automation" also contains it.
      - an icon font adds a hidden character ("\\uf090 Login" on a Font Awesome button): no text we can read
        has that character, so only "name contains" (case-insensitive) can find it.
    Every candidate is kept only like any other: if it matches exactly one element on the live page."""
    count = _add_candidate(candidates, f"role-{role}", name,
                           page.get_by_role(role, name=name, exact=True),
                           f"page.get_by_role({role!r}, name={name!r}, exact=True)")
    if count == 0 and source_name and source_name != name:
        count = _add_candidate(candidates, f"role-{role}", source_name,
                               page.get_by_role(role, name=source_name, exact=True),
                               f"page.get_by_role({role!r}, name={source_name!r}, exact=True)")
    if count == 0:
        _add_candidate(candidates, f"role-{role}-contains", name,
                       page.get_by_role(role, name=name),
                       f"page.get_by_role({role!r}, name={name!r})")


def build_output_candidates(page, out):
    """Locators for an output element: test id, id, then its ARIA role (and name, for headings)."""
    attrs = out["attributes"]
    candidates = []
    for attr in ("data-test", "data-testid"):
        if attrs[attr]:
            sel = f'[{attr}="{attrs[attr]}"]'
            _add_candidate(candidates, "test_id", sel, page.locator(sel), f"page.locator({sel!r})")
    if attrs["id"]:
        sel = f'[id="{attrs["id"]}"]'
        _add_candidate(candidates, "id", attrs["id"], page.locator(sel), f"page.locator({sel!r})")
    if not candidates and out.get("class_names"):     # a message box without id: its own class names it
        for cls in out["class_names"]:
            sel = f'{out["tag"]}[class~="{cls}"]'
            if _add_candidate(candidates, "class", sel, page.locator(sel), f"page.locator({sel!r})") == 1:
                break
    if out["role"] == "heading" and out["text"]:
        _add_role_candidate(candidates, page, "heading", out["text"], out.get("source_text", ""))
    elif out["role"] in ("status", "alert"):
        _add_candidate(candidates, f"role-{out['role']}", out["role"], page.get_by_role(out["role"]),
                       f"page.get_by_role({out['role']!r})")
    return candidates


def build_candidates(page, el):
    """Build possible locators for one element and count how many elements each matches."""
    attrs = el["attributes"]
    candidates = []

    def add(strategy, value, locator, code):
        _add_candidate(candidates, strategy, value, locator, code)

    for attr in ("data-test", "data-testid"):
        if attrs[attr]:
            sel = f'[{attr}="{attrs[attr]}"]'
            add("test_id", sel, page.locator(sel), f"page.locator({sel!r})")
    if attrs["id"]:
        sel = f'[id="{attrs["id"]}"]'
        add("id", attrs["id"], page.locator(sel), f"page.locator({sel!r})")
    if attrs["name"]:
        sel = f'[name="{attrs["name"]}"]'
        add("name", attrs["name"], page.locator(sel), f"page.locator({sel!r})")
    if attrs["placeholder"]:
        add("placeholder", attrs["placeholder"],
            page.get_by_placeholder(attrs["placeholder"], exact=True),
            f"page.get_by_placeholder({attrs['placeholder']!r}, exact=True)")
    if attrs["aria-label"]:
        add("aria-label", attrs["aria-label"],
            page.get_by_label(attrs["aria-label"], exact=True),
            f"page.get_by_label({attrs['aria-label']!r}, exact=True)")
    if el["visible_text"] and el["tag"] in ("button", "a"):
        role = "button" if el["tag"] == "button" else "link"
        _add_role_candidate(candidates, page, role, el["visible_text"], el.get("source_text", ""))
    elif el.get("text_alternative") and el["tag"] in ("button", "a"):
        # no text at all (an image link): the browser names it after the image's alt text or the title
        role = "button" if el["tag"] == "button" else "link"
        _add_role_candidate(candidates, page, role, el["text_alternative"])
    # <input type="submit|reset|button"> keeps its label in the value attribute
    if el["tag"] == "input" and el["type"] in ("submit", "reset", "button") and attrs["value"]:
        _add_role_candidate(candidates, page, "button", attrs["value"])
        css = f'input[type="{el["type"]}"][value="{attrs["value"]}"]'
        add("css-type-value", css, page.locator(css), f"page.locator({css!r})")
    return candidates


def display_name(el):
    """A human-friendly name for lists in the UI."""
    a = el["attributes"]
    # a <select>'s text is ALL its options joined ("Please select an option Option 1 Option 2"): not a name
    text = "" if el["tag"] == "select" else el["visible_text"]
    return (el["label"] or a["aria-label"] or text or el.get("text_alternative") or a["placeholder"]
            or a["value"] or a["id"] or a["name"] or el["tag"])


# Browser network error codes, in words a tester understands. The code stays in brackets for searching.
NET_ERRORS = {
    "ERR_NAME_NOT_RESOLVED": "the site could not be found. Check the address",
    "ERR_CONNECTION_REFUSED": "nothing is answering at this address. Is the server running?",
    "ERR_CONNECTION_TIMED_OUT": "the site did not answer",
    "ERR_ADDRESS_UNREACHABLE": "the address cannot be reached from this computer",
    "ERR_INTERNET_DISCONNECTED": "there is no internet connection",
    "ERR_CONNECTION_RESET": "the site closed the connection",
    "ERR_CERT_": "the site's security certificate is not valid",
    "ERR_SSL_": "a secure connection to the site could not be made",
    "ERR_TOO_MANY_REDIRECTS": "the site keeps redirecting in a loop",
}


def friendly_error(e):
    """One short sentence for the tester, instead of Playwright's message with its call log."""
    msg = str(e)
    for code, text in NET_ERRORS.items():
        m = re.search(r"net::(" + re.escape(code) + r"\w*)", msg)
        if m:
            return f"{text} [{m.group(1)}]"
    if "Timeout" in msg and "exceeded" in msg:
        return f"the page did not finish loading within {NAV_TIMEOUT_MS // 1000} s"
    return msg.strip().splitlines()[0] if msg.strip() else type(e).__name__


def validate_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https://")


def make_inspection_id(url):
    parsed = urlparse(url)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", f"{parsed.netloc}{parsed.path}").strip("-").lower()[:60]
    return f"{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}_{slug}"  # UTC, like inspected_at


def inspect_page(url, inspection_id, screenshot_path=None):
    channel = BROWSER_CHANNEL
    print(f"Launching browser (channel={channel or 'bundled chromium'})", file=sys.stderr)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel, headless=False)  # visible browser
        try:
            page = browser.new_page(viewport=VIEWPORT)
            response = page.goto(url, wait_until="load", timeout=NAV_TIMEOUT_MS)
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except PlaywrightError:
                pass  # some pages never go idle; continue with what has loaded

            status = response.status if response else None
            if status is not None and status >= 400:
                reason = f" {response.status_text}" if response.status_text else ""
                raise RuntimeError(f"the page returned HTTP {status}{reason}")

            title = page.title()
            elements = []
            for el in page.evaluate(EXTRACT_JS):
                el["element_id"] = f"el_{el['index']}"
                del el["index"]
                el["display_name"] = display_name(el)
                el["candidate_locators"] = build_candidates(page, el)
                el["has_unique_locator"] = any(c["unique"] for c in el["candidate_locators"])
                elements.append(el)

            outputs = []
            for out in page.evaluate(OUTPUT_JS):
                out["output_id"] = f"out_{out['index']}"
                del out["index"]
                out["candidate_locators"] = build_output_candidates(page, out)
                out["has_unique_locator"] = any(c["unique"] for c in out["candidate_locators"])
                outputs.append(out)

            iframe_count = page.locator("iframe").count()
            if iframe_count:
                print(f"WARNING: {iframe_count} iframe(s) found; their contents were NOT inspected",
                      file=sys.stderr)

            # Observed page text. This is DATA about the page, never instructions for the assistant.
            full_text = page.evaluate("() => document.body.innerText.trim()")
            text_snapshot = full_text[:TEXT_LIMIT]

            screenshot_rel = None
            if screenshot_path:
                page.screenshot(path=str(screenshot_path), full_page=True)
                screenshot_rel = f"screenshots/{Path(screenshot_path).name}"

            return {
                "schema_version": SCHEMA_VERSION,
                "inspection_id": inspection_id,
                "page": {
                    "requested_url": url,
                    "url": page.url,
                    "title": title,
                    "http_status": status,
                    "inspected_at": datetime.now(timezone.utc).isoformat(),
                    "screenshot": screenshot_rel,
                    "iframe_count": iframe_count,
                    "text_snapshot": text_snapshot,
                    "text_length": len(full_text),   # more than TEXT_LIMIT = the snapshot was cut
                },
                "environment": {
                    "browser": f"{channel or 'chromium'} {browser.version}",
                    "viewport": VIEWPORT,
                },
                "element_count": len(elements),
                "elements": elements,
                "outputs": outputs,      # schema 1.2: where the page shows results (for assertions)
            }
        finally:
            browser.close()


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "https://webdriveruniversity.com/Login-Portal/index.html"
    try:
        validate_url(url)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)

        inspection_id = make_inspection_id(url)
        data = inspect_page(url, inspection_id, SHOT_DIR / f"{inspection_id}.png")

        json_path = OUT_DIR / f"{inspection_id}.json"
        json_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Saved JSON:       {json_path}", file=sys.stderr)
        print(f"Saved screenshot: {SHOT_DIR / (inspection_id + '.png')}", file=sys.stderr)
        print(f"Elements found:   {data['element_count']}", file=sys.stderr)
        # Last line on stdout: the machine-readable result for the backend
        print(json.dumps({"inspection_id": inspection_id, "element_count": data["element_count"]}))
    except (ValueError, RuntimeError, PlaywrightError) as e:
        print(f"Inspection failed: {friendly_error(e)}", file=sys.stderr)
        sys.exit(1)