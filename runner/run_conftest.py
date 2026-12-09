# Fixed pytest setup copied into every run folder as conftest.py. Written by us, never by the model.
# It limits the browser to the approved testing target: any request to another origin is blocked
# and recorded, so a generated test (or the page itself) cannot reach other sites.
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

CONFIG = json.loads(Path(__file__).with_name("run_config.json").read_text(encoding="utf-8"))
ALLOWED_ORIGIN = CONFIG["allowed_origin"]
BLOCKED = []


def _origin(url):
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}".lower()


@pytest.fixture(autouse=True)
def only_the_approved_target(context):
    def handle(route):
        url = route.request.url
        if url.startswith(("data:", "blob:", "about:")) or _origin(url) == ALLOWED_ORIGIN:
            route.continue_()
        else:
            BLOCKED.append(url[:300])
            route.abort()
    context.route("**/*", handle)
    # A missing element fails after this long instead of Playwright's 30 s default.
    context.set_default_timeout(CONFIG.get("action_timeout_ms", 10_000))
    yield


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args):
    return {**browser_context_args, "viewport": CONFIG["viewport"]}   # same viewport as the scan


def pytest_sessionfinish(session, exitstatus):
    Path(__file__).with_name("blocked_requests.json").write_text(json.dumps(BLOCKED[:200], indent=1),
                                                                  encoding="utf-8")
