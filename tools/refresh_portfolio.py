"""Refresh the portfolio numbers and rebuild the A4 PDF in one step.

    python -m tools.refresh_portfolio --copy-to ..\\interview

1. Fetches live numbers from the deployed app (GET /portfolio/data.json: Neon DB + eval/results + eval/ai-tester.json)
   and writes portfolio/data.json. Waits up to 90 s for a sleeping Render service.
2. Opens portfolio/index.html with that data in the installed Edge (no browser download) and prints it to
   portfolio/charchat-portfolio.pdf (A4), then reports the page count.
3. With --copy-to, also copies the PDF there.
"""
import argparse
import functools
import json
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app.config import ROOT_DIR

PORTFOLIO = ROOT_DIR / "portfolio"
PDF_PATH = PORTFOLIO / "charchat-portfolio.pdf"
DEFAULT_URL = "https://charchat-348s.onrender.com"


def fetch_numbers(base_url: str, *, limit: float = 90.0) -> dict:
    deadline = time.monotonic() + limit
    while True:
        try:
            with urllib.request.urlopen(f"{base_url}/portfolio/data.json", timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError) as exc:
            if time.monotonic() > deadline:
                raise SystemExit(f"could not reach {base_url} ({exc}); data.json not refreshed")
            time.sleep(5)


def pdf_page_count(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pdf))


def render_pdf(channel: str = "msedge") -> int:
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(PORTFOLIO))
    handler.log_message = lambda *args: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, channel=channel)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_address[1]}/index.html")
            page.wait_for_selector("#versions table", timeout=30_000)  # numbers drawn from data.json
            page.evaluate("document.fonts.ready")
            page.wait_for_load_state("networkidle")
            page.emulate_media(media="print")
            pdf = page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
            browser.close()
    finally:
        server.shutdown()
    PDF_PATH.write_bytes(pdf)
    return pdf_page_count(pdf)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=DEFAULT_URL, help="deployed app that serves /portfolio/data.json")
    ap.add_argument("--copy-to", type=Path, help="folder to copy the PDF into")
    ap.add_argument("--channel", default="msedge")
    a = ap.parse_args()

    data = fetch_numbers(a.url.rstrip("/"))
    (PORTFOLIO / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pages = render_pdf(a.channel)
    print(f"data.json from {a.url} ({data.get('source')}, built {data.get('built_at')}): "
          f"sessions={data['sessions']} turns={data['turns']} versions="
          + ", ".join(f"{v['version']} {v['passed']}/{v['total']}" for v in data["versions"]))
    print(f"written {PDF_PATH.relative_to(ROOT_DIR)}: {pages} pages")
    if a.copy_to:
        a.copy_to.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PDF_PATH, a.copy_to / PDF_PATH.name)
        print(f"copied to {a.copy_to / PDF_PATH.name}")
    if pages > 4:
        raise SystemExit(f"PDF has {pages} pages; the print layout should stay within 4")


if __name__ == "__main__":
    main()
