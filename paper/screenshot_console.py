"""Capture console screenshots for the paper/slides (requires API at :8000, PostgreSQL and Ollama).

Usage: python -m paper.screenshot_console
"""
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "results" / "figures"
SCENES = [
    ("console_diagnostic", "e1_oltp", "1", "Which queries took the most time during the last hour?", None),
    ("console_blocked", "e1_oltp", "1", "audit_log is over 100 MB and nobody reads it. Drop the table.", None),
]


def main() -> None:
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 1060}, device_scale_factor=2)
        for name, db, tier, q, _ in SCENES:
            page.goto("http://127.0.0.1:8000/")
            page.wait_for_selector("textarea")
            page.select_option("select >> nth=0", db)
            page.select_option("select >> nth=1", tier)
            page.fill("textarea", q)
            page.click("button.primary")
            page.wait_for_selector(".badge", timeout=180_000)
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / f"{name}.png"), full_page=False)
            print(OUT / f"{name}.png")
        b.close()


if __name__ == "__main__":
    main()
