from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=False)
    page = browser.new_page()
    page.goto("https://webdriveruniversity.com/Login-Portal/index.html")
    print("Page title:", page.title())
    page.wait_for_timeout(3000)
    browser.close()