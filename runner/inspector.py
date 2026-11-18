import os
import json
from datetime import datetime, timezone
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

load_dotenv()

# JavaScript that runs INSIDE the page. It only reads data, it never clicks or types.
EXTRACT_JS = """
() => {
  const selector = 'a, button, input, select, textarea, [role="button"], [onclick]';
  const nodes = Array.from(document.querySelectorAll(selector));
  return nodes.map((el, i) => {
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    // Find an associated <label> if there is one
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
        'aria-label': el.getAttribute('aria-label') || ''
      },
      visible: rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none',
      enabled: !el.disabled
    };
  });
}
"""


def build_candidates(page, el):
    """Build possible locators for one element and check how many elements each matches."""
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
        add(f"role-{role}", el["visible_text"], page.get_by_role(role, name=el["visible_text"], exact=True))

        # <input type="submit|reset|button"> keeps its label in the value attribute
    if el["tag"] == "input" and el["type"] in ("submit", "reset", "button") and attrs["value"]:
        add("role-button", attrs["value"],
            page.get_by_role("button", name=attrs["value"], exact=True))
        add("css-type-value", f'input[type="{el["type"]}"][value="{attrs["value"]}"]',
            page.locator(f'input[type="{el["type"]}"][value="{attrs["value"]}"]'))
        
    return candidates


def inspect_page(url):
    channel = os.getenv("BROWSER_CHANNEL") or None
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

        result = {
            "source_url": page.url,
            "page_title": title,
            "inspected_at": datetime.now(timezone.utc).isoformat(),
            "element_count": len(elements),
            "elements": elements,
        }
        browser.close()
        return result


if __name__ == "__main__":
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else "https://webdriveruniversity.com/Login-Portal/index.html"
    data = inspect_page(url)
    print(json.dumps(data, indent=2))