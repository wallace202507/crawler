"""Diagnose idle visual jitter and layout movement in the BTC chart."""

import asyncio
import pathlib

from playwright.async_api import async_playwright


ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = (ROOT / "index.html").as_uri()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="msedge", headless=True)
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=1.5,
        )
        page = await context.new_page()
        await page.add_init_script("""
            window.__overlayClearCount = 0;
            const originalClearRect = CanvasRenderingContext2D.prototype.clearRect;
            CanvasRenderingContext2D.prototype.clearRect = function (...args) {
                if (this.canvas && this.canvas.id === 'overlay') {
                    window.__overlayClearCount++;
                }
                return originalClearRect.apply(this, args);
            };
        """)
        await page.goto(URL, wait_until="load")
        await page.wait_for_function(
            "() => window.TV_1h?.BTCUSDT?.t?.length === 1464", timeout=10000)
        await page.wait_for_timeout(1500)

        await page.evaluate("""() => {
            window.__legendMutations = 0;
            new MutationObserver(() => window.__legendMutations++)
                .observe(document.getElementById('legend'),
                         {childList: true, subtree: true, characterData: true});
            window.__layoutShifts = 0;
            new PerformanceObserver((list) => {
                for (const item of list.getEntries()) {
                    if (!item.hadRecentInput) window.__layoutShifts += item.value;
                }
            }).observe({type: 'layout-shift', buffered: false});
            window.__overlayClearCount = 0;
        }""")

        rects_before = await page.evaluate("""() => {
            const ids = ['topbar', 'wrap', 'chart', 'overlay', 'legend'];
            const out = {};
            for (const id of ids) {
                const r = document.getElementById(id).getBoundingClientRect();
                out[id] = [r.x, r.y, r.width, r.height];
            }
            out.scrollY = window.scrollY;
            out.innerHeight = window.innerHeight;
            out.bodyScrollHeight = document.body.scrollHeight;
            out.devicePixelRatio = window.devicePixelRatio;
            return out;
        }""")
        await page.wait_for_timeout(2500)
        rects_after = await page.evaluate("""() => {
            const ids = ['topbar', 'wrap', 'chart', 'overlay', 'legend'];
            const out = {};
            for (const id of ids) {
                const r = document.getElementById(id).getBoundingClientRect();
                out[id] = [r.x, r.y, r.width, r.height];
            }
            out.scrollY = window.scrollY;
            out.innerHeight = window.innerHeight;
            out.bodyScrollHeight = document.body.scrollHeight;
            out.overlayClearCount = window.__overlayClearCount;
            out.legendMutations = window.__legendMutations;
            out.layoutShifts = window.__layoutShifts;
            return out;
        }""")

        deltas = {
            key: [round(a - b, 4) for a, b in zip(rects_before[key],
                                                   rects_after[key])]
            for key in ("topbar", "wrap", "chart", "overlay", "legend")
        }
        assert rects_after["overlayClearCount"] < 30, rects_after
        assert rects_after["legendMutations"] == 0, rects_after
        assert rects_after["layoutShifts"] < 0.01, rects_after
        assert all(all(abs(v) < 0.01 for v in delta) for delta in deltas.values()), deltas
        assert rects_after["bodyScrollHeight"] <= rects_after["innerHeight"], rects_after
        await browser.close()

    print("PASS device pixel ratio:", rects_before["devicePixelRatio"])
    print("PASS overlay clear count in 2.5s idle:", rects_after["overlayClearCount"])
    print("PASS legend mutations:", rects_after["legendMutations"])
    print("PASS layout shift score:", rects_after["layoutShifts"])
    print("PASS element rect deltas:", deltas)
    print("PASS no page scroll:", rects_after["bodyScrollHeight"],
          "<=", rects_after["innerHeight"])


asyncio.run(main())
