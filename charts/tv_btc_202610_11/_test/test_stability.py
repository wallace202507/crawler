"""Repeated-load and resize stability test for the BTC chart."""

import asyncio
import pathlib
import time

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()
SCREENSHOT = ROOT / "preview_stability.png"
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
OVERLAY_PX_JS = """() => {
    const c = document.getElementById('overlay');
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return true;
    return false;
}"""


async def assert_chart(page):
    stats = await page.evaluate("""() => {
        const d = window.TV_1h && window.TV_1h.BTCUSDT;
        if (!d) return null;
        let gaps = 0;
        for (let i = 1; i < d.t.length; i++) {
            if (d.t[i] - d.t[i - 1] !== 3600) gaps++;
        }
        return {
            bars: d.t.length,
            emaBars: d.e.length,
            gaps,
            finiteEma: d.e.every(Number.isFinite),
            canvases: document.querySelectorAll('#chart canvas').length,
        };
    }""")
    assert stats, "chart data did not load"
    assert stats["bars"] == 1464, stats
    assert stats["emaBars"] == 1464, stats
    assert stats["gaps"] == 0, stats
    assert stats["finiteEma"] is True, stats
    assert stats["canvases"] >= 1, stats
    assert await page.evaluate(CHART_PX_JS) > 100, "chart canvas is blank"
    return stats


async def main():
    errors = []
    failures = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type == "error" else None)
        page.on("requestfailed", lambda r: failures.append(
            r.url + " :: " + str(r.failure)))

        timings = []
        final_stats = None
        for reload_idx in range(4):
            started = time.perf_counter()
            if reload_idx == 0:
                await page.goto(URL, wait_until="load")
            else:
                await page.reload(wait_until="load")
            await page.wait_for_function(
                "() => window.TV_1h?.BTCUSDT?.t?.length === 1464",
                timeout=10000,
            )
            timings.append(round((time.perf_counter() - started) * 1000))
            await page.wait_for_timeout(1200 + reload_idx * 400)
            final_stats = await assert_chart(page)

        for width, height in ((1000, 700), (390, 844), (1600, 900)):
            await page.set_viewport_size({"width": width, "height": height})
            await page.wait_for_timeout(800)
            await assert_chart(page)

        box = await page.locator("#chart").bounding_box()
        await page.click("#toolBar button:nth-child(6)")
        await page.mouse.move(box["x"] + box["width"] * 0.2,
                              box["y"] + box["height"] * 0.55)
        await page.mouse.down()
        await page.mouse.move(box["x"] + box["width"] * 0.75,
                              box["y"] + box["height"] * 0.55, steps=12)
        await page.mouse.up()
        await page.wait_for_timeout(300)
        assert await page.evaluate(OVERLAY_PX_JS), "drawing did not render"
        await page.click("#btnClear")
        await page.wait_for_timeout(200)
        assert not await page.evaluate(OVERLAY_PX_JS), "drawing did not clear"

        await page.screenshot(path=str(SCREENSHOT), full_page=True)
        await browser.close()

    assert not errors, errors
    assert not failures, failures
    print("PASS reloads:", len(timings))
    print("PASS load ms:", timings)
    print("PASS bars/EMA/gaps:", final_stats["bars"], final_stats["emaBars"],
          final_stats["gaps"])
    print("PASS resizes: 1000x700, 390x844, 1600x900")
    print("PASS drawing render/clear")
    print("PASS browser errors/request failures: none")
    print("PASS screenshot:", SCREENSHOT)


asyncio.run(main())
