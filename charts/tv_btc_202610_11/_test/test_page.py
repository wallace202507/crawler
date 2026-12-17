"""Headless smoke test for the BTC 2026-10/11 interactive chart."""

import asyncio
import pathlib

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()
SCREENSHOT = ROOT / "preview.png"
MOBILE_SCREENSHOT = ROOT / "preview_mobile.png"
NO_VOLUME_SCREENSHOT = ROOT / "preview_no_volume.png"
PX_JS = """() => {
    const c = document.getElementById('overlay');
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return true;
    return false;
}"""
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
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": 1600, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type == "error" else None)

        await page.goto(URL)
        await page.wait_for_timeout(1800)

        title = await page.locator("#title").inner_text()
        stats = await page.evaluate("""() => {
            const d = window.TV_1h && window.TV_1h.BTCUSDT;
            return d ? {
                bars: d.t.length,
                first: d.t[0],
                last: d.t[d.t.length - 1],
                emaBars: d.e.length,
                firstClose: d.c[0],
                lastClose: d.c[d.c.length - 1],
            } : null;
        }""")
        assert stats and stats["bars"] == 1464, stats
        assert stats["emaBars"] == stats["bars"], stats
        assert "BTC" in title and "2026年10月" in title, title
        assert await page.evaluate("() => window.TV_META.emaLineWidth") == 1
        assert await page.evaluate(CHART_PX_JS) > 100
        assert not await page.evaluate(PX_JS)
        assert await page.locator("#btnVolume").get_attribute("aria-pressed") == "true"
        chart_pixels_with_volume = await page.evaluate(CHART_PX_JS)
        await page.click("#btnVolume")
        await page.wait_for_timeout(350)
        assert await page.locator("#btnVolume").get_attribute("aria-pressed") == "false"
        assert await page.evaluate(CHART_PX_JS) < chart_pixels_with_volume
        assert "量 " not in await page.locator("#legend").inner_text()
        await page.screenshot(path=str(NO_VOLUME_SCREENSHOT), full_page=True)
        await page.click("#btnVolume")
        await page.wait_for_timeout(350)
        assert await page.locator("#btnVolume").get_attribute("aria-pressed") == "true"
        assert "量 " in await page.locator("#legend").inner_text()

        box = await page.locator("#chart").bounding_box()
        bx, by, width, height = box["x"], box["y"], box["width"], box["height"]
        await page.click("#toolBar button:nth-child(6)")
        await page.mouse.move(bx + width * 0.25, by + height * 0.55)
        await page.mouse.down()
        await page.mouse.move(bx + width * 0.70, by + height * 0.55, steps=12)
        await page.mouse.up()
        await page.wait_for_timeout(300)
        assert await page.evaluate(PX_JS)

        await page.mouse.move(bx + width * 0.25, by + height * 0.65)
        await page.mouse.down()
        await page.mouse.move(bx + width * 0.70, by + height * 0.65, steps=12)
        await page.mouse.up()
        await page.wait_for_timeout(300)

        options = await page.locator("#drawSel option").all_text_contents()
        assert len(options) == 3, options
        assert "水平线段" in options[1] and "水平线段" in options[2], options
        await page.select_option("#drawSel", "0")
        assert await page.locator("#btnDelete").is_enabled()
        await page.click("#btnDelete")
        await page.wait_for_timeout(300)
        assert await page.evaluate(PX_JS)
        assert len(await page.locator("#drawSel option").all_text_contents()) == 2

        await page.select_option("#drawSel", "0")
        await page.click("#btnDelete")
        await page.wait_for_timeout(300)
        assert not await page.evaluate(PX_JS)
        assert await page.locator("#drawSel").is_disabled()
        await page.screenshot(path=str(SCREENSHOT), full_page=True)

        mobile = await browser.new_page(viewport={"width": 390, "height": 844})
        await mobile.goto(URL)
        await mobile.wait_for_timeout(1800)
        mobile_stats = await mobile.evaluate("""() => {
            const d = window.TV_1h && window.TV_1h.BTCUSDT;
            const box = document.getElementById('chart').getBoundingClientRect();
            return d ? { bars: d.t.length, width: box.width, height: box.height } : null;
        }""")
        assert mobile_stats and mobile_stats["bars"] == 1464, mobile_stats
        assert mobile_stats["width"] > 300 and mobile_stats["height"] > 400, mobile_stats
        assert await mobile.evaluate(CHART_PX_JS) > 100
        await mobile.screenshot(path=str(MOBILE_SCREENSHOT), full_page=True)
        await browser.close()

    assert not errors, errors
    print(f"PASS title: {title}")
    print(f"PASS bars/EMA: {stats['bars']}/{stats['emaBars']}")
    print(f"PASS range: {stats['first']} -> {stats['last']}")
    print(f"PASS price: {stats['firstClose']} -> {stats['lastClose']}")
    print(f"PASS volume toggle screenshot: {NO_VOLUME_SCREENSHOT}")
    print(f"PASS screenshot: {SCREENSHOT}")
    print(f"PASS mobile screenshot: {MOBILE_SCREENSHOT}")


asyncio.run(main())
