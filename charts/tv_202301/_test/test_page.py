"""临时验证脚本：用无头 Edge 实测 tv_202301/index.html 的交互与划线工具"""
import asyncio
import pathlib

from playwright.async_api import async_playwright

URL = pathlib.Path("charts/tv_202301/index.html").resolve().as_uri()
OUT = pathlib.Path("charts/tv_202301/_test")
OUT.mkdir(exist_ok=True)

PX_JS = """() => {
    const c = document.getElementById('overlay');
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    for (let i = 3; i < d.length; i += 4) if (d[i] !== 0) return true;
    return false;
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
        await page.wait_for_timeout(2500)
        box = await page.locator("#chart").bounding_box()
        W, H = box["width"], box["height"]
        bx, by = box["x"], box["y"]
        results = []

        async def draw_tool(btn_idx, x0f, y0f, x1f, y1f, label):
            await page.click(f"#toolBar button:nth-child({btn_idx})")
            await page.mouse.move(bx + W * x0f, by + H * y0f)
            await page.mouse.down()
            await page.mouse.move(bx + W * x1f, by + H * y1f, steps=10)
            await page.mouse.up()
            await page.wait_for_timeout(300)
            ok = await page.evaluate(PX_JS)
            results.append((label, ok))
            await page.click("#btnUndo")
            await page.wait_for_timeout(200)

        # 趋势线（无限延长）
        await draw_tool(2, 0.20, 0.70, 0.45, 0.40, "趋势线(无限)")
        # 倾斜线段
        await draw_tool(3, 0.20, 0.70, 0.45, 0.40, "倾斜线段")
        # 水平线段
        await draw_tool(6, 0.20, 0.55, 0.60, 0.55, "水平线段")
        # 50%回调
        await draw_tool(10, 0.20, 0.65, 0.60, 0.35, "50%回调")
        # 斐波那契扩展 三次单击
        await page.click("#toolBar button:nth-child(9)")
        for fx, fy in [(0.12, 0.60), (0.32, 0.30), (0.50, 0.45)]:
            await page.mouse.click(bx + W * fx, by + H * fy)
            await page.wait_for_timeout(200)
        await page.wait_for_timeout(300)
        ok = await page.evaluate(PX_JS)
        results.append(("斐波那契扩展三击", ok))
        await page.click("#btnUndo")
        await page.wait_for_timeout(200)
        # AB=CD 三次单击
        await page.click("#toolBar button:nth-child(11)")
        for fx, fy in [(0.15, 0.65), (0.35, 0.35), (0.55, 0.50)]:
            await page.mouse.click(bx + W * fx, by + H * fy)
            await page.wait_for_timeout(200)
        await page.wait_for_timeout(300)
        ok = await page.evaluate(PX_JS)
        results.append(("AB=CD三击", ok))
        await page.screenshot(path=str(OUT / "06_newtools.png"))
        # 右键删除 AB 腿（中点附近）
        await page.click("#toolBar button:nth-child(1)")  # 光标
        await page.mouse.click(bx + W * 0.25, by + H * 0.50, button="right")
        await page.wait_for_timeout(200)
        # 清空后 overlay 应为空
        if await page.locator("#btnClear").is_enabled():
            await page.click("#btnClear")
            await page.wait_for_timeout(200)
        empty = not await page.evaluate(PX_JS)
        results.append(("清空后为空", empty))
        # 对比视图往返
        await page.click("#viewBar button:nth-child(2)")
        await page.wait_for_timeout(3000)
        await page.click("#viewBar button:nth-child(1)")
        await page.wait_for_timeout(1500)
        await page.screenshot(path=str(OUT / "07_after_roundtrip.png"))

        for label, ok in results:
            print(("PASS " if ok else "FAIL ") + label)
        print("ERRORS:", errors[:8] if errors else "none")
        await browser.close()


asyncio.run(main())
