"""Tests for TradingView-style buy/sell trade markers."""

import asyncio
import pathlib

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()
SCREENSHOT = ROOT / "preview_trade_markers.png"
OVERLAY_PX_JS = """() => {
    const c = document.getElementById('overlay');
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return true;
    return false;
}"""


async def main():
    errors = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page(viewport={"width": 1600, "height": 900})
        page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: errors.append("console: " + m.text)
                if m.type == "error" else None)

        await page.goto(URL, wait_until="load")
        await page.wait_for_function(
            "() => window.TV_1h?.BTCUSDT?.t?.length === 1464", timeout=10000)
        await page.wait_for_timeout(1200)

        box = await page.locator("#chart").bounding_box()
        bx, by, width, height = box["x"], box["y"], box["width"], box["height"]

        await page.fill("#tpPct", "5")
        await page.locator("#tpPct").blur()
        await page.fill("#slPct", "2.5")
        await page.locator("#slPct").blur()

        await page.click("#toolBar button:nth-child(12)")
        assert await page.locator("#toolBar button:nth-child(12)").inner_text() == "买点"
        await page.mouse.click(bx + width * 0.40, by + height * 0.45)
        await page.wait_for_timeout(300)
        assert await page.evaluate(OVERLAY_PX_JS)
        buy_option = (await page.locator("#drawSel option").all_text_contents())[1]
        assert "TP +5.00%" in buy_option and "SL -2.50%" in buy_option, buy_option

        await page.select_option("#drawSel", "0")
        assert await page.input_value("#tpPct") == "5.00"
        await page.fill("#tpPct", "8")
        await page.locator("#tpPct").blur()
        await page.wait_for_timeout(250)
        buy_option = (await page.locator("#drawSel option").all_text_contents())[1]
        assert "TP +8.00%" in buy_option, buy_option

        await page.click("#toolBar button:nth-child(13)")
        assert await page.locator("#toolBar button:nth-child(13)").inner_text() == "卖点"
        await page.mouse.click(bx + width * 0.65, by + height * 0.35)
        await page.wait_for_timeout(300)

        options = await page.locator("#drawSel option").all_text_contents()
        assert len(options) == 3, options
        assert "买点" in options[1], options
        assert "卖点" in options[2], options
        assert "TP +8.00%" in options[2] and "SL -2.50%" in options[2], options[2]
        await page.screenshot(path=str(SCREENSHOT), full_page=True)

        await page.click("#toolBar button:nth-child(1)")
        await page.mouse.move(bx + width * 0.43, by + height * 0.332)
        await page.mouse.down()
        await page.mouse.move(bx + width * 0.43, by + height * 0.300, steps=8)
        await page.mouse.up()
        await page.wait_for_timeout(300)
        adjusted_option = (await page.locator("#drawSel option").all_text_contents())[1]
        assert "TP +8.00%" not in adjusted_option, adjusted_option

        await page.mouse.move(bx + width * 0.40, by + height * 0.45)
        await page.mouse.down()
        await page.mouse.move(bx + width * 0.45, by + height * 0.50, steps=10)
        await page.mouse.up()
        await page.wait_for_timeout(300)
        moved_options = await page.locator("#drawSel option").all_text_contents()
        assert moved_options[1] != adjusted_option, (adjusted_option, moved_options[1])

        await page.select_option("#drawSel", "1")
        await page.click("#btnDelete")
        await page.wait_for_timeout(300)
        assert await page.evaluate(OVERLAY_PX_JS)
        remaining = await page.locator("#drawSel option").all_text_contents()
        assert len(remaining) == 2 and "买点" in remaining[1], remaining

        await page.click("#btnClear")
        await page.wait_for_timeout(200)
        assert not await page.evaluate(OVERLAY_PX_JS)
        await browser.close()

    assert not errors, errors
    print("PASS buy/sell placement")
    print("PASS TP/SL defaults and selected-position settings")
    print("PASS TP level drag edit")
    print("PASS marker drag edit")
    print("PASS delete sell marker only")
    print("PASS screenshot:", SCREENSHOT)
    print("PASS browser errors: none")


asyncio.run(main())
