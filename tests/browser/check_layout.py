"""Run from the repo root with Playwright and a local Chromium or Chrome binary."""

import json
import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CARD = Path("custom_components/energy_insights/frontend/energy-insights-card.js")
ALL = ["costs", "stats", "prices", "history", "quality"]
WIDTHS = (300, 360, 400, 450, 480, 500, 520, 600, 880)


def check(page, output):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_content(Path(__file__).with_name("card.html").read_text())
    page.add_script_tag(path=CARD)
    for dark in (False, True):
        page.evaluate("card.setConfig({})")
        for width in WIDTHS:
            for status in (None, "incomplete", "estimated", "calculated"):
                opts = {
                    "width": width,
                    "dark": dark,
                    "status": status,
                    "sections": ALL,
                    "language": "en" if status == "calculated" else "sv",
                    "long": status == "calculated",
                    "mixed": status == "estimated",
                }
                problems = page.evaluate("o=>{render(o);return check(o)}", opts)
                if problems:
                    errors.append(f"{width} {dark} {status} {problems}")
            for language in ("sv", "en"):
                opts.update(status="estimated", advanced=True, language=language)
                problems = page.evaluate("o=>{render(o);return check(o)}", opts)
                if problems:
                    errors.append(f"{width} {dark} {language} b6 {problems}")
                meter = dict(opts, meter=True, sections=[*ALL,"meter"])
                problems = page.evaluate("o=>{render(o);return check(o)}", meter)
                if problems:
                    errors.append(f"{width} {dark} {language} meter {problems}")
                partial = dict(opts, partialArchive=True)
                problems = page.evaluate("o=>{render(o);return check(o)}", partial)
                if problems:
                    errors.append(f"{width} {dark} {language} partial {problems}")
                for status in ("incomplete", "estimated"):
                    recovery = dict(opts, status=status, recovery=True)
                    problems = page.evaluate("o=>{render(o);return check(o)}", recovery)
                    if problems:
                        errors.append(f"{width} {dark} {language} b10 {status} {problems}")
        theme = "dark" if dark else "light"
        for name, status, sections in [
            ("meter", "estimated", ["meter"]),
            ("overview", "incomplete", []),
            ("costs", "estimated", ["costs"]),
            ("history", "incomplete", ["history"]),
            ("quality", "incomplete", ["quality"]),
            ("prices", "calculated", ["prices"]),
            ("mixed", "estimated", ["history"]),
        ]:
            page.evaluate(
                "o=>render(o)",
                {
                    "width": 500,
                    "dark": dark,
                    "status": status,
                    "sections": sections,
                    "mixed": name == "mixed",
                    "meter": name == "meter",
                    "recovery": name == "quality",
                },
            )
            page.locator("energy-insights-card").screenshot(
                path=output / f"{theme}-{name}.png"
            )
        opts = {
            "width": 480,
            "dark": dark,
            "status": "estimated",
            "sections": ALL,
            "count": 18,
        }
        errors.extend(page.evaluate("o=>{render(o);return check(o)}", opts))
        assert page.evaluate("scrolls().every(el=>el.scrollLeft===0)")
        before = page.evaluate("scrolls().map((el,i)=>el.scrollLeft=-120-i*20)")
        page.evaluate("o=>render({...o,refresh:true})", opts)
        assert page.evaluate("scrolls().map(el=>el.scrollLeft)") == before
        assert page.evaluate("root().querySelectorAll('.accordion.open').length") == 5
        page.locator("g[data-month]").first.press("Enter")
        assert page.locator("output").first.text_content()
    assert not errors, json.dumps(errors, ensure_ascii=False, indent=2)
    print(
        "72 width/theme/mode combinations and 36 b6 combinations passed, 72 b10 combinations passed, 36 partial and 36 meter combinations passed, plus long history, scrolling and keyboard checks"
    )


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=shutil.which("google-chrome") or shutil.which("chromium")
        )
        check(
            browser.new_page(
                viewport={"width": 1100, "height": 1200}, timezone_id="Europe/Stockholm"
            ),
            Path(sys.argv[1]),
        )
        browser.close()
