"""Smoke test for the downloaded BTC 2019-2022 4-hour chart."""

import asyncio
import pathlib

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()
SCREENSHOT = ROOT / "preview.png"
CHART_PX_JS = """() => {
    let best = 0;
    for (const c of document.querySelectorAll('#chart canvas')) {
        if (!c.width || !c.height) continue;
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        let colored = 0;
        for (let i = 0; i < d.length; i += 64) {
            if (d[i + 3] && (d[i] < 245 || d[i + 1] < 245 || d[i + 2] < 245)) colored++;
        }
        best = Math.max(best, colored);
    }
    return best;
}"""


async def main():
    errors = []
    failures = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        context = await browser.new_context(
            viewport={"width": 1600, "height": 900},
            timezone_id="Asia/Shanghai",
        )
        page = await context.new_page()
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type == "error" else None)
        page.on("requestfailed", lambda r: failures.append(
            r.url + " :: " + str(r.failure)))

        await page.goto(URL, wait_until="load")
        await page.wait_for_function(
            "() => window.TV_4h?.BTCUSDT?.t?.length === 8761",
            timeout=15000,
        )
        await page.wait_for_timeout(1500)
        title = await page.locator("#title").inner_text()
        assert "2019年01月" in title and "2022年12月" in title, title
        assert "4小时K线" in title, title
        assert await page.evaluate("() => window.TV_META.emaLineWidth") == 1
        assert await page.evaluate(CHART_PX_JS) > 100
        await page.screenshot(path=str(SCREENSHOT), full_page=True)
        await browser.close()

    assert not errors, errors
    assert not failures, failures
    print("PASS title:", title)
    print("PASS bars: 8761")
    print("PASS screenshot:", SCREENSHOT)
    print("PASS browser errors/request failures: none")


asyncio.run(main())
