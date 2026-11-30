"""Browser smoke check of the chat screen (webapp-testing pattern, Playwright).

Starts a session as tester `claude-check-<label>`, sends one message, flags the reply once, and checks that a
360 px wide screen has no horizontal scroll. The session is a check session: reports leave it out.

    python -m tools.ui_check http://127.0.0.1:8765 --label task3 [--code CODE] [--shots DIR]
"""
import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def run(url: str, label: str, code: str | None, shots: Path, channel: str) -> int:
    shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel=channel)
        page = browser.new_page(viewport={"width": 360, "height": 740})
        page.goto(url)
        page.wait_for_load_state("networkidle")
        page.fill("#tester", f"claude-check-{label}")
        if code:
            page.fill("#code", code)
        page.click("#start-btn")
        page.wait_for_selector("#composer:not([hidden])", timeout=90_000)
        page.fill("#message", "안녕, 오늘 뭐 했어?")
        page.click("#send")
        page.wait_for_function("document.querySelectorAll('.line.char').length > 0 && "
                               "document.getElementById('typing').hidden", timeout=90_000)
        reply = page.locator(".line.char").last.locator("p").inner_text()
        page.screenshot(path=str(shots / "chat-360.png"), full_page=True)
        page.locator(".line.char .flag-btn").last.click()
        page.click(".flag-panel button[data-kind='tone']")
        page.fill(".flag-panel .flag-note", "점검용 표시")
        page.click(".flag-panel .flag-save")
        page.wait_for_selector(".flag-done", timeout=30_000)
        page.screenshot(path=str(shots / "flagged-360.png"), full_page=True)
        overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        build_note = page.locator("footer.note").inner_text()
        browser.close()
    print(f"reply: {reply}")
    print(f"flag saved: yes")
    print(f"horizontal overflow at 360px: {overflow}px")
    print(f"footer: {build_note}")
    return 0 if overflow <= 0 else 1


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--label", required=True)
    ap.add_argument("--code")
    ap.add_argument("--shots", type=Path, default=Path("tools/.shots"))
    ap.add_argument("--channel", default="msedge", help="installed browser to drive (no browser download)")
    a = ap.parse_args()
    sys.exit(run(a.url.rstrip("/"), a.label, a.code, a.shots, a.channel))


if __name__ == "__main__":
    main()
