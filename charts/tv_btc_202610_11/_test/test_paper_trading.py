"""End-to-end tests for the replay-driven paper trading simulator."""

import asyncio
import pathlib

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()
SCREENSHOT = ROOT / "preview_paper_trading.png"
MOBILE_SCREENSHOT = ROOT / "preview_paper_mobile.png"
OVERLAY_PX_JS = """() => {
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


async def set_replay_start(page, value):
    await page.fill("#replayStart", value)
    await page.click("#btnReplaySet")
    await page.wait_for_timeout(300)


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
        await page.wait_for_timeout(1000)

        assert await page.locator("#paperPanel").is_hidden()
        await page.click("#btnPaper")
        await page.wait_for_timeout(450)
        assert await page.locator("#paperPanel").is_visible()
        assert await page.locator("#replayBar").is_visible()
        assert "100,000.00" in await page.locator("#paperEquity").inner_text()

        # Market long, frozen margin, unrealized PnL and manual close.
        await page.click("#btnPaperBuy")
        await page.wait_for_timeout(300)
        assert "90,000.00" in await page.locator("#paperBalance").inner_text()
        positions = await page.locator("#paperPositions").inner_text()
        assert "多" in positions and "TP" in positions and "SL" in positions, positions
        assert await page.evaluate(OVERLAY_PX_JS)
        await page.click("#btnPaperCloseLong")
        await page.wait_for_timeout(300)
        assert "100,000.00" in await page.locator("#paperBalance").inner_text()
        assert "暂无持仓" in await page.locator("#paperPositions").inner_text()
        assert "手动平仓" in await page.locator("#paperHistory").inner_text()

        # Insufficient balance validation.
        await page.fill("#paperAmount", "200000")
        await page.click("#btnPaperBuy")
        await page.wait_for_timeout(200)
        assert "可用余额不足" in await page.locator("#paperStatus").inner_text()
        assert "暂无持仓" in await page.locator("#paperPositions").inner_text()

        # Tight TP/SL should trigger while stepping replay bars.
        await page.fill("#paperAmount", "10000")
        await set_replay_start(page, "2026-11-01T00:00")
        await page.fill("#paperTpPct", "0.1")
        await page.fill("#paperSlPct", "0.1")
        await page.click("#btnPaperBuy")
        await page.wait_for_timeout(250)
        for _ in range(12):
            if "暂无持仓" in await page.locator("#paperPositions").inner_text():
                break
            await page.click("#btnReplayNext")
            await page.wait_for_timeout(120)
        history = await page.locator("#paperHistory").inner_text()
        assert "止盈" in history or "止损" in history, history
        assert "暂无持仓" in await page.locator("#paperPositions").inner_text()

        # Short position + reset.
        await page.click("#btnPaperReset")
        await page.wait_for_timeout(250)
        await page.click("#btnPaperSell")
        await page.wait_for_timeout(250)
        assert "空" in await page.locator("#paperPositions").inner_text()
        await page.click("#btnPaperCloseShort")
        await page.wait_for_timeout(250)
        assert "手动平仓" in await page.locator("#paperHistory").inner_text()

        # Playback loop must also trigger TP/SL.
        await page.click("#btnPaperReset")
        await page.wait_for_timeout(250)
        await page.fill("#paperTpPct", "0.1")
        await page.fill("#paperSlPct", "0.1")
        await page.click("#btnPaperBuy")
        await page.select_option("#replaySpeed", "10")
        await page.click("#btnReplayPlay")
        await page.wait_for_timeout(1000)
        if await page.locator("#btnReplayPlay").inner_text() == "暂停":
            await page.click("#btnReplayPlay")
        history = await page.locator("#paperHistory").inner_text()
        assert "止盈" in history or "止损" in history, history

        # Leave an open position visible for the final desktop screenshot.
        await page.click("#btnPaperReset")
        await page.wait_for_timeout(250)
        await page.fill("#paperTpPct", "4")
        await page.fill("#paperSlPct", "2")
        await page.click("#btnPaperBuy")
        await page.wait_for_timeout(350)
        await page.screenshot(path=str(SCREENSHOT), full_page=True)

        mobile = await context.new_page()
        await mobile.set_viewport_size({"width": 390, "height": 844})
        await mobile.goto(URL, wait_until="load")
        await mobile.wait_for_function(
            "() => window.TV_1h?.BTCUSDT?.t?.length === 1464", timeout=10000)
        await mobile.wait_for_timeout(700)
        await mobile.click("#btnPaper")
        await mobile.wait_for_timeout(350)
        await mobile.click("#btnPaperBuy")
        await mobile.wait_for_timeout(300)
        assert await mobile.locator("#paperPanel").is_visible()
        assert await mobile.evaluate(CHART_PX_JS) > 100
        await mobile.screenshot(path=str(MOBILE_SCREENSHOT), full_page=True)
        await browser.close()

    assert not errors, errors
    assert not failures, failures
    print("PASS panel auto-enters replay and resets to 100,000 USDT")
    print("PASS market buy, frozen margin, manual close")
    print("PASS insufficient balance validation")
    print("PASS long TP/SL trigger by replay step")
    print("PASS short open and manual close")
    print("PASS TP/SL trigger by replay playback")
    print("PASS desktop/mobile screenshots")
    print("PASS browser errors/request failures: none")


asyncio.run(main())
