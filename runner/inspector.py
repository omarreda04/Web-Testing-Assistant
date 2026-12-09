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

SCHEMA_VERSION = "1.2"   # 1.2 adds "outputs"
VIEWPORT = {"width": 1280, "height": 720}  # fixed, so inspections are comparable
NAV_TIMEOUT_MS = 30_000
TEXT_LIMIT = 3000

# JavaScript that runs INSIDE the page. It only reads data, it never clicks or types.
EXTRACT_JS = r"""
() => {
  const selector = 'a, button, input:not([type="hidden"]), select, textarea, [role="button"], [onclick]';
  const nodes = Array.from(document.querySelectorAll(selector));
  return nodes.map((el, i) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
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
        x: Math.round(rect.left + window.scrollX),
        y: Math.round(rect.top + window.scrollY),
        width: Math.round(rect.width),
        height: Math.round(rect.height)
      },
      visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none',
      enabled: !el.disabled
    };
  });
}
"""


# JavaScript for OUTPUT elements: places where the page shows results (status lines, alerts,
# headings). They are not interactive, but test assertions need verified locators for them too.
OUTPUT_JS = r"""
() => {
  const selector = '[role="status"], [role="alert"], [aria-live], output, h1, h2, h3';
  return Array.from(document.querySelectorAll(selector)).map((el, i) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    const tag = el.tagName.toLowerCase();
    const implicitRole = /^h[1-6]$/.test(tag) ? 'heading' : (tag === 'output' ? 'status' : '');
    return {
      index: i,
      tag: tag,
      role: el.getAttribute('role') || implicitRole,
      text: (el.innerText || '').trim().slice(0, 200),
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
      visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none'
    };
  });
}
"""


def _add_candidate(candidates, strategy, value, locator, code):
    """Count how many elements a locator matches on the live page and record it."""
    try:
        count = locator.count()
    except PlaywrightError:
        return  # invalid selector (odd characters in an attribute): skip it
    candidates.append({
        "strategy": strategy,
        "value": value,
        "playwright": code,  # exact code a later phase can reuse
        "match_count": count,
        "unique": count == 1,
    })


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
    if out["role"] == "heading" and out["text"]:
        _add_candidate(candidates, "role-heading", out["text"],
                       page.get_by_role("heading", name=out["text"], exact=True),
                       f"page.get_by_role('heading', name={out['text']!r}, exact=True)")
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
        add(f"role-{role}", el["visible_text"],
            page.get_by_role(role, name=el["visible_text"], exact=True),
            f"page.get_by_role({role!r}, name={el['visible_text']!r}, exact=True)")
    # <input type="submit|reset|button"> keeps its label in the value attribute
    if el["tag"] == "input" and el["type"] in ("submit", "reset", "button") and attrs["value"]:
        add("role-button", attrs["value"],
            page.get_by_role("button", name=attrs["value"], exact=True),
            f"page.get_by_role('button', name={attrs['value']!r}, exact=True)")
        css = f'input[type="{el["type"]}"][value="{attrs["value"]}"]'
        add("css-type-value", css, page.locator(css), f"page.locator({css!r})")
    return candidates


def display_name(el):
    """A human-friendly name for lists in the UI."""
    a = el["attributes"]
    return (el["label"] or a["aria-label"] or el["visible_text"] or a["placeholder"]
            or a["value"] or a["id"] or a["name"] or el["tag"])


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
                raise RuntimeError(f"Page returned HTTP {status}")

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
            text_snapshot = page.evaluate("() => document.body.innerText.trim()")[:TEXT_LIMIT]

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
        print(f"Inspection failed: {e}", file=sys.stderr)
        sys.exit(1)