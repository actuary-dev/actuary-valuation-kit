"""Record the demo in the README: a question, the approval, the answer and the results screen.

    uv run --project agentic --with playwright==1.66.1 --with pillow python scripts/record_demo.py

It starts AVK on an invented book in a temporary folder, uses the Studio in an installed Chrome
or Edge, and writes docs/images/demo.gif and docs/images/studio-results.png. No language model is
connected and nothing outside the temporary folder is read. Waiting times are cut.
"""

import argparse
import io
import tempfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import Locator, Page, sync_playwright

from avk.start import free_port, prepare_demo, studio

IMAGES = Path(__file__).resolve().parents[1] / "docs" / "images"
QUESTION = "What if deaths are 15% higher?"
SIZE = (1200, 750)
SHOWN = (960, 600)
MINUTES = 60_000
OVERLAY = """([text, box]) => {
  document.querySelectorAll('.demo-overlay').forEach((node) => node.remove());
  const add = (style, content) => {
    const node = document.createElement('div');
    node.className = 'demo-overlay'; node.textContent = content;
    node.style.cssText = 'position:fixed;z-index:9999;pointer-events:none;' + style;
    document.body.append(node);
  };
  if (text) add('left:34px;bottom:24px;background:#c25e00;color:#fff;font:600 22px system-ui;' +
    'padding:12px 24px;border-radius:999px;white-space:nowrap', text);
  if (box) add(`left:${box.x - 6}px;top:${box.y - 6}px;width:${box.width + 12}px;` +
    `height:${box.height + 12}px;border:4px solid #c25e00;border-radius:14px;` +
    'box-sizing:border-box', '');
}"""


class Film:
    def __init__(self, page: Page) -> None:
        self.page = page
        self.frames: list[Image.Image] = []
        self.times: list[int] = []

    def shot(self, seconds: float, caption: str, target: Locator | None = None) -> None:
        self.page.evaluate(OVERLAY, [caption, target.bounding_box() if target else None])
        image = Image.open(io.BytesIO(self.page.screenshot())).convert("RGB")
        self.frames.append(image.resize(SHOWN, Image.Resampling.LANCZOS))
        self.times.append(round(seconds * 1000))

    def press(self, target: Locator, caption: str) -> None:
        """Show what is about to be pressed, then press it."""
        self.shot(1.6, caption, target)
        target.click()

    def answered(self) -> None:
        stop = self.page.get_by_role("button", name="Stop answering")
        stop.wait_for(timeout=MINUTES)
        stop.wait_for(state="detached", timeout=3 * MINUTES)
        self.page.wait_for_timeout(800)

    def save(self, path: Path) -> None:
        """One palette for the whole film, so that still parts stay still and the file small."""
        sheet = Image.new("RGB", (SHOWN[0], SHOWN[1] * len(self.frames)))
        for number, frame in enumerate(self.frames):
            sheet.paste(frame, (0, SHOWN[1] * number))
        palette = sheet.quantize(256, method=Image.Quantize.MAXCOVERAGE, dither=Image.Dither.NONE)
        first, *rest = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in self.frames]
        first.save(
            path, save_all=True, append_images=rest, duration=self.times, loop=0, optimize=True
        )


def record(page: Page, home: str, key: str, out: Path) -> None:
    film = Film(page)
    page.goto(f"{home}/#key={key}")
    box = page.get_by_role("textbox").first
    box.wait_for()
    page.wait_for_timeout(1500)
    film.shot(1.8, "An invented book of 1,000 policies is ready")
    for end in (*range(6, len(QUESTION), 6), len(QUESTION)):
        box.fill(QUESTION[:end])
        film.shot(0.25, "Ask in plain words")
    box.press("Enter")
    film.answered()
    film.shot(1.6, "AVK shows what it will run")
    film.press(page.get_by_role("button", name="Run it"), "Nothing runs until you approve")
    film.answered()
    profit = page.get_by_text("fell by").last
    profit.scroll_into_view_if_needed()
    film.shot(4.5, "Every figure comes from the run")
    film.press(page.get_by_role("button", name="Which policies changed most?"), "Go deeper")
    film.answered()
    film.shot(4, "Down to the policy")
    page.goto(f"{home}/results")
    page.get_by_text("Each case against the base").wait_for()
    page.wait_for_timeout(1500)
    film.shot(4, "All results, tables and charts are in the Studio")
    film.save(out / "demo.gif")
    page.evaluate(OVERLAY, ["", None])
    page.set_viewport_size({"width": 1440, "height": 1090})
    page.wait_for_timeout(1000)
    still = Image.open(io.BytesIO(page.screenshot())).convert("RGB")
    still.quantize(192, dither=Image.Dither.NONE).save(out / "studio-results.png", optimize=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Record the demo in the README.")
    parser.add_argument("--out", type=Path, default=IMAGES)
    parser.add_argument("--browser", default="chrome", help="chrome or msedge")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="avk-demo-", ignore_cleanup_errors=True) as folder:
        with sync_playwright() as player:
            browser = player.chromium.launch(channel=args.browser)
            page = browser.new_page(viewport={"width": SIZE[0], "height": SIZE[1]})
            home = Path(folder) / "avk-studio"
            with studio(home, free_port(None), assistant=True, say=print) as (_, client):
                prepare_demo(client, 1000, print)
                record(page, client.base, client.key(), args.out)
            browser.close()
    film = args.out / "demo.gif"
    print(f"{film}: {film.stat().st_size / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
