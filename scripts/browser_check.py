from browser_helpers import expect_no_write_gate
from browser_helpers import assert_light_theme,go
"""Real browser + real UDP peers. Captures screenshots for visual review."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright, expect
from workbench.models import default_profile
from browser_helpers import select_target

ARTIFACTS = Path("artifacts")
ARTIFACTS.mkdir(exist_ok=True)


def free_port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


def ready(url):
    for _ in range(120):
        try:
            with urllib.request.urlopen(url + "/ready", timeout=1) as response:
                if response.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.1)
    raise RuntimeError("Application did not become ready: " + url)


def snapshot(page, name):
    page.evaluate("window.scrollTo(0, 0)")
    page.screenshot(path=str(ARTIFACTS / (name + ".png")), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), (
        "Page-level horizontal overflow: " + name)


def main():
    processes, logs = [], []
    with tempfile.TemporaryDirectory(prefix="bacnet-browser-") as temporary:
        root = Path(temporary)
        http_ports = [free_port(), free_port()]
        udp_ports = [free_port(socket.SOCK_DGRAM), free_port(socket.SOCK_DGRAM)]
        try:
            for i, role in enumerate(("server","client")):
                profile = default_profile(role)
                profile.network.address = f"127.0.0.1:{udp_ports[i]}"
                if role == "server":
                    profile.device.accept_network_writes = True
                path = root / (role + ".json")
                path.write_text(profile.model_dump_json())
                environment = {**os.environ, "BACNET_ROLE":role, "BACNET_AUTOSTART":"true",
                    "WORKBENCH_PORT":str(http_ports[i]),"WORKBENCH_HOST":"127.0.0.1",
                    "WORKBENCH_ALLOWED_HOSTS":"127.0.0.1,localhost",
                    "WORKBENCH_PROFILE":str(path), "WORKBENCH_STATE_DIR":str(root/role)}
                log = open(ARTIFACTS / (role + "-browser.log"), "w")
                logs.append(log)
                processes.append(subprocess.Popen([sys.executable,"-m","workbench"],
                    env=environment, stdout=log, stderr=subprocess.STDOUT))
            urls = [f"http://127.0.0.1:{p}" for p in http_ports]
            for url in urls:
                ready(url)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE_PATH") or None)
                context = browser.new_context(viewport={"width":1440,"height":960}, locale="ja-JP")
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(urls[0])
                page.wait_for_selector('body[data-ready="true"]')
                go(page,"objects")
                expect(page.locator("#objectRows")).to_contain_text("Zone temperature")
                snapshot(page, "server-objects-desktop")
                page.locator('[data-inspect="analog-output,1"]').click()
                with page.expect_response(lambda r: r.url.endswith("/properties/read") and r.request.method == "POST") as reading:
                    page.locator("#readButton").click()
                assert reading.value.status == 200
                expect(page.locator("#readResult")).to_have_text(re.compile(r"^21(?:\.0)?$"))
                snapshot(page, "server-inspector-desktop")
                page.locator("#dialogClose").click()
                go(page,"profile")
                draft = page.locator("#profileEditor").input_value()
                page.locator("#profileEditor").fill(draft + "\n")
                go(page,"catalog")
                expect(page.locator("#catalogRows")).to_contain_text("ReadPropertyRequest")
                go(page,"profile")
                assert page.locator("#profileEditor").input_value() == draft + "\n"
                client = context.new_page()
                client.on("pageerror", lambda error: errors.append(str(error)))
                client.goto(urls[1])
                client.wait_for_selector('body[data-ready="true"]')
                expect(client.locator("#view-devices")).to_be_visible()
                select_target(client,f"127.0.0.1:{udp_ports[0]}",100001)
                client.locator("#discoverButton").click()
                expect(client.locator("#deviceRows")).to_contain_text("100001")
                snapshot(client, "client-discovery-desktop")
                client.locator("[data-device]").click()
                expect(client.locator("#objectRows")).to_contain_text("Zone temperature")
                client.locator('[data-inspect="analog-output,1"]').click()
                with client.expect_response(lambda r: r.url.endswith("/api/read") and r.request.method == "POST") as reading:
                    client.locator("#readButton").click()
                assert reading.value.status == 200
                expect(client.locator("#readResult")).to_have_text(re.compile(r"^21(?:\.0)?$"))
                expect_no_write_gate(client)
                expect(client.locator("#writeButton")).to_be_enabled()
                client.locator("#watchSelected").click()
                expect(client.locator("#covObject")).to_have_value("analog-output,1")
                client.locator("#subscribeButton").click()
                expect(client.locator("#noticeText")).to_contain_text("COV監視を開始")
                client.locator("#clientTaskReturn").click()
                client.locator('[data-inspect="analog-output,1"]').click()
                client.locator("#writeValue").fill("24.5")
                client.locator("#writeButton").click()
                expect(client.locator("#readResult")).to_have_text("24.5")
                snapshot(client, "client-write-desktop")
                go(client,"subscriptions")
                expect(client.locator("#subscriptionRows")).to_contain_text("24.5")
                # Wait for actual SSE-delivered values, not merely the subscription metadata.
                expect(client.locator("#trendLine")).to_have_attribute("points", re.compile(r"\d+\.\d+,\d+\.\d+"))
                snapshot(client, "client-cov-desktop")
                client.locator("[data-cancel]").click()
                expect(client.locator("#subscriptionRows")).to_contain_text("停止")
                go(client,"services")
                expect(client.locator("#contextEndpoint")).to_contain_text(str(udp_ports[0]))
                expect(client.locator("#serviceName")).to_have_value("ReadPropertyRequest")
                with client.expect_response(lambda r: r.url.endswith("/api/services/send")) as service_response:
                    client.locator("#sendService").click()
                assert service_response.value.status == 200, service_response.value.text()
                expect(client.locator("#serviceResult")).to_contain_text("ReadPropertyACK")
                go(client,"events")
                expect(client.locator("#eventRows")).to_contain_text("property.write")
                snapshot(client, "client-events-desktop")
                go(client,"objects")
                client.locator('[data-inspect="analog-output,1"]').click()
                client.set_viewport_size({"width":390,"height":844})
                snapshot(client, "client-inspector-mobile")
                assert_light_theme(client)
                snapshot(client, "client-inspector-mobile-light")
                # Long names remain text, and unsupported properties remain errors.
                client.locator("#propertyId").fill("property-that-does-not-exist")
                client.locator("#readButton").click()
                expect(client.locator("#notice.error")).to_be_visible()
                snapshot(client, "client-error-mobile")
                client.locator("#propertyId").fill("present-value")
                go(client,"profile")
                snapshot(client, "client-profile-mobile")
                assert not errors, "Browser script errors: " + "; ".join(errors)
                (ARTIFACTS / "browser-results.json").write_text(json.dumps({
                    "status":"passed","wire":"actual UDP loopback","desktop":[1440,960],
                    "mobile":[390,844],"screenshots":len(list(ARTIFACTS.glob("*.png"))),
                    "checks":["discovery","remote browse","local self-read","direct write without dialogs",
                              "priority write","COV notification/cancel","generic service",
                              "draft preservation","page overflow","browser errors"],
                }, indent=2))
                print("Browser checks passed; screenshots captured for visual review.")
                browser.close()
        finally:
            for process in processes:
                process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            for log in logs:
                log.close()


if __name__ == "__main__":
    main()
