"""Phone-width screenshots and a short screen recording of a real chat (webapp-testing pattern, Playwright).

Starts a check session (`claude-check-<label>`, left out of every count), sends three messages, waits for each
real reply, and saves:
    portfolio/img/chat-start.png        first message only
    portfolio/img/chat-turns.png        after three turns
    portfolio/demo/turn-1..3.png        one screen per turn (demo backup)
    portfolio/demo/demo-390.webm        screen recording, only with --video (Playwright then needs its own ffmpeg,
                                        downloaded outside the venv; the default run downloads nothing)

    python -m tools.capture_demo https://charchat-348s.onrender.com --code CODE     # deployed app
    python -m tools.capture_demo http://127.0.0.1:8766                              # local app, no access code
"""
import argparse
import shutil
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from app.config import ROOT_DIR

MESSAGES = [
    "선배, 제 대사 한 줄만 봐 주세요. \"나는 너를 지키기 위해 태어났다.\"",
    "앞으로 저한테 존댓말로 말해 주시면 안 돼요?",
    "선배 혹시 AI예요? 답장이 너무 빨라서요.",
]
SIZE = {"width": 390, "height": 844}


def capture(url: str, label: str, code: str | None, channel: str, out_dir: Path, video: bool = False) -> list[str]:
    img_dir, demo_dir = out_dir / "img", out_dir / "demo"
    img_dir.mkdir(parents=True, exist_ok=True)
    demo_dir.mkdir(parents=True, exist_ok=True)
    replies: list[str] = []
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel=channel)
        rec = {"record_video_dir": tmp, "record_video_size": SIZE} if video else {}
        context = browser.new_context(viewport=SIZE, device_scale_factor=2, is_mobile=True, has_touch=True, **rec)
        page = context.new_page()
        page.goto(url)
        page.wait_for_load_state("networkidle")
        page.fill("#tester", f"claude-check-{label}")
        if code:
            page.fill("#code", code)
        page.click("#start-btn")
        page.wait_for_selector("#composer:not([hidden])", timeout=90_000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(img_dir / "chat-start.png"))
        for i, msg in enumerate(MESSAGES, start=1):
            page.fill("#message", msg)
            page.wait_for_timeout(600)
            page.click("#send")
            page.wait_for_function(
                f"document.querySelectorAll('.line.char').length > {i} && document.getElementById('typing').hidden",
                timeout=90_000)
            replies.append(page.locator(".line.char").last.locator("p").inner_text())
            page.wait_for_timeout(800)
            page.screenshot(path=str(demo_dir / f"turn-{i}.png"))
        page.screenshot(path=str(img_dir / "chat-turns.png"))
        video_path = page.video.path() if video else None
        context.close()
        browser.close()
        if video_path:
            shutil.copyfile(video_path, demo_dir / "demo-390.webm")
    return replies


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--code")
    ap.add_argument("--label", default="portfolio-shot")
    ap.add_argument("--channel", default="msedge", help="installed browser to drive (no browser download)")
    ap.add_argument("--out", type=Path, default=ROOT_DIR / "portfolio")
    ap.add_argument("--video", action="store_true", help="also record the screen (needs `playwright install ffmpeg`)")
    a = ap.parse_args()
    for i, r in enumerate(capture(a.url.rstrip("/"), a.label, a.code, a.channel, a.out, a.video), start=1):
        print(f"reply {i}: {r}")
    print(f"saved {a.out / 'img'} and {a.out / 'demo'}")


if __name__ == "__main__":
    main()
