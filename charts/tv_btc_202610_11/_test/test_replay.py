"""End-to-end test for the TradingView-style bar replay controls."""

import asyncio
import pathlib

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()
SCREENSHOT = ROOT / "preview_replay.png"
MOBILE_SCREENSHOT = ROOT / "preview_replay_mobile.png"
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
            "() => window.TV_1h?.BTCUSDT?.t?.length === 1464", timeout=10000)
        await page.wait_for_timeout(1200)

        assert await page.locator("#btnReplay").is_visible()
        assert await page.locator("#replayBar").is_hidden()
        await page.click("#btnReplay")
        await page.wait_for_timeout(500)

        assert await page.locator("#replayBar").is_visible()
        assert "回放" in await page.locator("#title").inner_text()
        initial_status = await page.locator("#replayStatus").inner_text()
        assert "/1464 根" in initial_status, initial_status
        assert await page.evaluate(CHART_PX_JS) > 100

        await page.fill("#replayStart", "2026-11-01T00:00")
        await page.click("#btnReplaySet")
        await page.wait_for_timeout(350)
        start_status = await page.locator("#replayStatus").inner_text()
        assert "11/01 00:00" in start_status, start_status

        await page.click("#btnReplayNext")
        await page.wait_for_timeout(300)
        next_status = await page.locator("#replayStatus").inner_text()
        assert next_status != start_status, (start_status, next_status)
        assert "11/01 01:00" in next_status, next_status

        await page.select_option("#replaySpeed", "10")
        await page.click("#btnReplayPlay")
        assert await page.locator("#btnReplayPlay").inner_text() == "暂停"
        await page.wait_for_timeout(900)
        played_status = await page.locator("#replayStatus").inner_text()
        assert played_status != next_status, (next_status, played_status)
        await page.click("#btnReplayPlay")
        assert await page.locator("#btnReplayPlay").inner_text() == "播放"

        await page.fill("#replayStart", "2026-12-01T07:00")
        await page.click("#btnReplaySet")
        await page.wait_for_timeout(300)
        end_status = await page.locator("#replayStatus").inner_text()
        assert "12/01 07:00" in end_status, end_status
        assert "1464/1464 根" in end_status, end_status
        assert await page.locator("#btnReplayNext").is_disabled()
        assert await page.locator("#btnReplayPlay").is_disabled()
        await page.screenshot(path=str(SCREENSHOT), full_page=True)

        await page.click("#btnReplayExit")
        await page.wait_for_timeout(350)
        assert await page.locator("#replayBar").is_hidden()
        assert "回放" not in await page.locator("#title").inner_text()

        mobile = await context.new_page()
        await mobile.set_viewport_size({"width": 390, "height": 844})
        await mobile.goto(URL, wait_until="load")
        await mobile.wait_for_function(
            "() => window.TV_1h?.BTCUSDT?.t?.length === 1464", timeout=10000)
        await mobile.wait_for_timeout(800)
        await mobile.click("#btnReplay")
        await mobile.wait_for_timeout(400)
        assert await mobile.locator("#replayBar").is_visible()
        assert await mobile.evaluate(CHART_PX_JS) > 100
        await mobile.screenshot(path=str(MOBILE_SCREENSHOT), full_page=True)
        await browser.close()

    assert not errors, errors
    assert not failures, failures
    print("PASS replay enter:", initial_status)
    print("PASS set start/step:", start_status, "->", next_status)
    print("PASS playback:", played_status)
    print("PASS replay end:", end_status)
    print("PASS exit restores full chart")
    print("PASS desktop/mobile screenshots")
    print("PASS browser errors/request failures: none")


asyncio.run(main())
