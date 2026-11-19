import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "storage" / "inspections"
SHOT_DIR = ROOT / "storage" / "screenshots"

# JavaScript that runs INSIDE the page. It only reads data, it never clicks or types.
EXTRACT_JS = """
() => {
  const selector = 'a, button, input, select, textarea, [role="button"], [onclick]';
  const nodes = Array.from(document.querySelectorAll(selector));
  return nodes.map((el, i) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    let label = '';
    if (el.id) {
      const l = document.querySelector('label[for="' + el.id + '"]');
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
        value: el.getAttribute('value') || '',
        role: el.getAttribute('role') || '',
        'aria-label': el.getAttribute('aria-label') || '',
        'data-test': el.getAttribute('data-test') || '',
        'data-testid': el.getAttribute('data-testid') || ''
      },
      visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none',
      enabled: !el.disabled
    };
  });
}
"""


def build_candidates(page, el):
    """Build possible locators for one element and count how many elements each matches."""
    attrs = el["attributes"]
    candidates = []

    def add(strategy, value, locator):
        count = locator.count()
        candidates.append({
            "strategy": strategy,
            "value": value,
            "match_count": count,
            "unique": count == 1,
        })

    if attrs["data-test"]:
        add("test_id", f'[data-test="{attrs["data-test"]}"]',
            page.locator(f'[data-test="{attrs["data-test"]}"]'))
    if attrs["data-testid"]:
        add("test_id", f'[data-testid="{attrs["data-testid"]}"]',
            page.locator(f'[data-testid="{attrs["data-testid"]}"]'))
    if attrs["id"]:
        add("id", attrs["id"], page.locator(f'[id="{attrs["id"]}"]'))
    if attrs["name"]:
        add("name", attrs["name"], page.locator(f'[name="{attrs["name"]}"]'))
    if attrs["placeholder"]:
        add("placeholder", attrs["placeholder"], page.get_by_placeholder(attrs["placeholder"], exact=True))
    if attrs["aria-label"]:
        add("aria-label", attrs["aria-label"], page.get_by_label(attrs["aria-label"], exact=True))
    if el["visible_text"] and el["tag"] in ("button", "a"):
        role = "button" if el["tag"] == "button" else "link"
        add(f"role-{role}", el["visible_text"],
            page.get_by_role(role, name=el["visible_text"], exact=True))
    # <input type="submit|reset|button"> keeps its label in the value attribute
    if el["tag"] == "input" and el["type"] in ("submit", "reset", "button") and attrs["value"]:
        add("role-button", attrs["value"],
            page.get_by_role("button", name=attrs["value"], exact=True))
        css = f'input[type="{el["type"]}"][value="{attrs["value"]}"]'
        add("css-type-value", css, page.locator(css))
    return candidates


def make_inspection_id(url):
    parsed = urlparse(url)
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", f"{parsed.netloc}{parsed.path}").strip("-").lower()[:60]
    return f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{slug}"


def inspect_page(url, inspection_id, screenshot_path=None):
    channel = os.getenv("BROWSER_CHANNEL") or None
    print(f"Launching browser (channel={channel or 'bundled chromium'})", file=sys.stderr)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel=channel, headless=False)  # visible browser
        page = browser.new_page()
        page.goto(url, wait_until="load")
        title = page.title()

        raw_elements = page.evaluate(EXTRACT_JS)
        elements = []
        for el in raw_elements:
            el["element_id"] = f"el_{el['index']}"
            el["candidate_locators"] = build_candidates(page, el)
            del el["index"]
            elements.append(el)

        screenshot_rel = None
        if screenshot_path:
            page.screenshot(path=str(screenshot_path), full_page=True)
            screenshot_rel = f"screenshots/{Path(screenshot_path).name}"

        result = {
            "inspection_id": inspection_id,
            "page": {
                "url": page.url,
                "title": title,
                "inspected_at": datetime.now(timezone.utc).isoformat(),
                "screenshot": screenshot_rel,
            },
            "element_count": len(elements),
            "elements": elements,
        }
        browser.close()
        return result


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "https://webdriveruniversity.com/Login-Portal/index.html"

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    SHOT_DIR.mkdir(parents=True, exist_ok=True)

    inspection_id = make_inspection_id(url)
    data = inspect_page(url, inspection_id, SHOT_DIR / f"{inspection_id}.png")

    json_path = OUT_DIR / f"{inspection_id}.json"
    json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Saved JSON:       {json_path}")
    print(f"Saved screenshot: {SHOT_DIR / (inspection_id + '.png')}")
    print(f"Elements found:   {data['element_count']}")
    print(json.dumps({"inspection_id": inspection_id, "element_count": data["element_count"]}))