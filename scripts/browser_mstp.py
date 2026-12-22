"""Exercise the real native serial transport from the account-free browser UI."""
import asyncio
import json
import os
from pathlib import Path
import socket
import tempfile

import httpx
import uvicorn
from playwright.async_api import async_playwright, expect
from mstp_test_bus import SerialBus
from workbench.api import create_app
from workbench.models import Profile, default_profile
from workbench.settings import Settings
from workbench.store import Store

ARTIFACTS = Path("artifacts")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


async def main():
    ARTIFACTS.mkdir(exist_ok=True)
    helper=Path(os.environ.get("WORKBENCH_TEST_MSTP_HELPER","/usr/local/bin/bacnet-mstp-bridge"))
    if not helper.is_file():
        raise RuntimeError("Native helper is required for the MS/TP browser workflow")
    servers, tasks, stores = [], [], []
    with tempfile.TemporaryDirectory(prefix="mstp-browser-") as temp, SerialBus() as bus:
        try:
            urls=[]
            for i, role in enumerate(("server","client")):
                p=default_profile(role).model_dump()
                p["device"]["accept_network_writes"]=role=="server"
                p["network"].update(transport="mstp",address=str(i+1),allow_broadcast=True,
                    mstp={"device":bus.devices[i],"max_master":2,"max_info_frames":4})
                store=Store(Path(temp)/f"{role}.sqlite3",Profile.model_validate(p));stores.append(store)
                port=free_port();urls.append(f"http://127.0.0.1:{port}")
                app=create_app(Settings(role=role,port=port,mstp_helper=helper,autostart=True),store)
                server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning"))
                servers.append(server);tasks.append(asyncio.create_task(server.serve()))
            async with httpx.AsyncClient(timeout=1) as client:
                for url in urls:
                    for _ in range(100):
                        try:
                            if (await client.get(url+"/ready")).status_code==200:break
                        except httpx.HTTPError:pass
                        await asyncio.sleep(.05)
                    else:raise RuntimeError("MS/TP HTTP endpoint did not become ready")
            async with async_playwright() as p:
                browser=await p.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE") or None)
                context=await browser.new_context(viewport={"width":1440,"height":1000},locale="ja-JP")
                page=await context.new_page();errors=[]
                page.on("pageerror", lambda error:errors.append(str(error)))
                await page.goto(urls[1]);await page.wait_for_selector('body[data-ready="true"]')
                await expect(page.locator("#loginForm,#logoutButton")).to_have_count(0)
                await expect(page.locator("#wireMode")).to_have_text("BACnet MS/TP")
                await page.locator("#discoveryAddress").fill("1")
                await page.locator("#discoverButton").click()
                await expect(page.locator("#deviceRows")).to_contain_text("100001")
                await page.locator("[data-device]").click()
                await expect(page.locator("#objectRows")).to_contain_text("Temperature setpoint")
                await page.locator('[data-inspect="analog-output,1"]').click()
                await page.locator("#armToggle").click()
                await page.locator("#confirmCheck").check();await page.locator("#confirmAccept").click()
                await expect(page.locator("#writeButton")).to_be_enabled()
                await page.locator("#writeValue").fill("24.25")
                await page.locator("#writeButton").click()
                await page.locator("#confirmCheck").check();await page.locator("#confirmAccept").click()
                await expect(page.locator("#readResult")).to_have_text("24.25")
                await page.screenshot(path=str(ARTIFACTS/"mstp-write-desktop.png"),full_page=True)
                await page.locator('[data-view="profile"]').click()
                await page.locator("#mstpEditor summary").click()
                await expect(page.locator("#mstpMac")).to_have_value("2")
                await expect(page.locator("#mstpDevice")).to_have_value(bus.devices[1])
                await page.locator("#mstpStats").click()
                await expect(page.locator("#mstpResult")).to_contain_text("received_valid_frames")
                counters=json.loads(await page.locator("#mstpResult").inner_text())
                assert counters["counters"]["received_valid_frames"]>0
                await page.locator("#mstpMaxFrames").fill("2");await page.locator("#mstpApply").click()
                await expect(page.locator("#noticeText")).to_contain_text("MS/TP設定")
                assert json.loads(await page.locator("#profileEditor").input_value())["network"]["mstp"]["max_info_frames"]==2
                await page.locator("#runtimeToggle").click()
                await page.locator("#confirmCheck").check();await page.locator("#confirmAccept").click()
                await expect(page.locator("#profileSave")).to_be_enabled()
                await page.locator("#profileSave").click()
                await expect(page.locator("#noticeText")).to_contain_text("保存しました")
                await page.locator("#runtimeToggle").click()
                await expect(page.locator("#phase")).to_have_text("通信中")
                await page.locator("#mstpStats").click()
                await expect(page.locator("#mstpResult")).to_contain_text('"max_info_frames": 2')
                await page.screenshot(path=str(ARTIFACTS/"mstp-profile-desktop.png"),full_page=True)
                await page.set_viewport_size({"width":390,"height":844})
                await page.screenshot(path=str(ARTIFACTS/"mstp-profile-mobile.png"),full_page=True)
                assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
                # Failing native process must change readiness/controls, not fake success.
                runtime=servers[1].config.app.state.runtime
                layer=next(iter(runtime.app.link_layers.values()))
                layer.process.kill();await layer.process.wait()
                await expect(page.locator("#phase")).to_have_text("通信異常",timeout=6000)
                await expect(page.locator("#armToggle")).to_be_disabled()
                await page.screenshot(path=str(ARTIFACTS/"mstp-disconnected-mobile.png"),full_page=True)
                assert not errors,errors
                (ARTIFACTS/"mstp-browser-results.json").write_text(json.dumps({"status":"passed",
                    "transport":"native MS/TP via byte-only PTY wire","screenshots":4,
                    "frame_types":sorted({f['type'] for f in bus.frames}),"captured_frames":len(bus.frames),
                    "checks":["no-login","discovery","write-and-readback","serial-counters","form-save-restart","native-failure-readiness","mobile-overflow"]},indent=2))
                await browser.close()
                print("Native MS/TP browser workflows passed (PTY wire, no RS-485 hardware claim).")
        finally:
            for server in servers:server.should_exit=True
            if tasks:
                await asyncio.wait_for(asyncio.gather(*tasks,return_exceptions=True),10)
            for store in stores:store.close()


if __name__=="__main__":asyncio.run(main())
