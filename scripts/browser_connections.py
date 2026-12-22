"""Real LAN HTTP + two independent BACnet devices; no browser/network mocks."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright,expect
from workbench.models import default_profile
from workbench.networking import interfaces

ARTIFACTS=Path("artifacts");ARTIFACTS.mkdir(exist_ok=True)
def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as s:
        s.bind(("127.0.0.1",0));return s.getsockname()[1]
def confirm(page):
    expect(page.locator("#confirmDialog")).to_be_visible()
    page.locator("#confirmCheck").check();page.locator("#confirmAccept").click()
def shot(page,name):
    page.evaluate("window.scrollTo(0,0)")
    page.screenshot(path=str(ARTIFACTS/(name+".png")),full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"),name

def main():
    processes=[];logs=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);http=[port() for _ in range(3)];udp=[port(socket.SOCK_DGRAM) for _ in range(4)]
        lan=next((i["address"] for i in interfaces() if i["family"]=="ipv4" and not i["loopback"]),None)
        if not lan:raise RuntimeError("A non-loopback IPv4 interface is required for this CI test")
        try:
            for i,role in enumerate(("server","server","client")):
                p=default_profile(role);p.device.instance=201+i;p.network.address=f"127.0.0.1:{udp[i]}"
                if role=="server":p.objects[0].properties["present-value"]=21.25+i*10;p.device.accept_network_writes=True
                path=root/f"{i}.json";path.write_text(p.model_dump_json())
                runenv={**os.environ,"WORKBENCH_HOST":"0.0.0.0","WORKBENCH_ALLOWED_HOSTS":"*",
                    "WORKBENCH_PORT":str(http[i]),"WORKBENCH_PROFILE":str(path),"WORKBENCH_STATE_DIR":str(root/f"state{i}"),
                    "BACNET_AUTOSTART":"true","BACNET_ROLE":role}
                log=open(ARTIFACTS/f"connections-{i}.log","w");logs.append(log)
                processes.append(subprocess.Popen([sys.executable,"-m","workbench"],env=runenv,stdout=log,stderr=subprocess.STDOUT))
            url=f"http://{lan}:{http[2]}"
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for _ in range(100):
                try:opener.open(url+"/ready",timeout=1);break
                except Exception:time.sleep(.1)
            else:raise RuntimeError("LAN HTTP readiness failed")
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE_PATH") or None)
                context=browser.new_context(viewport={"width":1440,"height":1000},locale="ja-JP")
                page=context.new_page();errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(url);page.wait_for_selector('body[data-ready="true"]')
                assert not context.cookies()
                page.locator('[data-view="connections"]').click()
                expect(page.locator("#httpBind")).to_have_text("0.0.0.0:"+str(http[2]))
                for i in range(2):
                    page.locator("#destinationName").fill("本館" if i==0 else "別棟")
                    page.locator("#destinationAddress").fill(f"localhost:{udp[i]}")
                    page.locator("#destinationInstance").fill(str(201+i))
                    page.locator("#destinationSave").click()
                    expect(page.locator("#destinationRows")).to_contain_text("本館" if i==0 else "別棟")
                shot(page,"connections-destinations-desktop")
                for i,name in enumerate(("本館","別棟")):
                    page.locator("#destinationRows tr").filter(has_text=name).get_by_role("button",name="使用",exact=True).click()
                    expect(page.locator("#noticeText")).to_contain_text("切り替え")
                    page.locator('[data-view="objects"]').click()
                    page.locator("#browseButton").click()
                    expect(page.locator("#objectRows")).to_contain_text(str(21.25+i*10))
                    page.locator('[data-view="connections"]').click()
                original_origin=page.url.split("#")[0]
                page.locator("#networkAddress").fill(f"127.0.0.2:{udp[3]}")
                page.locator("#networkTimeout").fill("0.5")
                page.locator("#networkApply").click()
                with page.expect_response(lambda r:r.url.endswith("/api/network") and r.request.method=="PUT") as changed:
                    confirm(page)
                assert changed.value.status==200,changed.value.text()
                expect(page.locator("#noticeText")).to_contain_text("Web公開先は変更していません")
                assert page.url.split("#")[0]==original_origin
                shot(page,"connections-rebind-desktop")
                page.locator("#networkAddress").fill(f"198.51.100.254:{udp[3]}")
                page.locator("#networkApply").click()
                with page.expect_response(lambda r:r.url.endswith("/api/network") and r.request.method=="PUT") as failed:
                    confirm(page)
                assert failed.value.status==422
                expect(page.locator("#noticeText")).to_contain_text("restored")
                page.locator("#networkReload").click();confirm(page)
                expect(page.locator("#networkAddress")).to_have_value(f"127.0.0.2:{udp[3]}")
                page.locator("#destinationRows tr").filter(has_text="別棟").get_by_role("button",name="使用",exact=True).click()
                page.locator('[data-view="objects"]').click();page.locator("#browseButton").click()
                expect(page.locator("#objectRows")).to_contain_text("31.25")
                page.locator('[data-view="connections"]').click()
                page.set_viewport_size({"width":390,"height":844});shot(page,"connections-mobile")
                other=context.new_page();other.goto(url+"#connections");other.wait_for_selector('body[data-ready="true"]')
                expect(other.locator("#destinationRows")).to_contain_text("本館")
                assert not errors,errors
                (ARTIFACTS/"connections-browser-results.json").write_text(json.dumps({
                    "status":"passed","http_host":lan,"http_bind":"0.0.0.0","targets":2,"transport":"actual UDP",
                    "rebind_without_http_restart":True,"failed_bind_rollback":True,"screenshots":3,"browser_errors":errors,
                },indent=2))
                print("Dynamic connections browser passed: LAN HTTP, DNS, two real targets, hot rebind and rollback.")
                browser.close()
        finally:
            for p in processes:p.terminate()
            for p in processes:
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            for log in logs:log.close()
if __name__=="__main__":main()
