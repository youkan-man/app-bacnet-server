"""No saved peer/IP entry: real broadcast -> I-Am -> read/write, and live editing."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright, expect
from workbench.models import default_profile
from browser_helpers import go, row_action

OUT=Path('artifacts');OUT.mkdir(exist_ok=True)
def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]

def screenshot(page,name):
    page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),name
    assert page.locator('#role').evaluate('(e)=>e.getBoundingClientRect().height<=parseFloat(getComputedStyle(e).lineHeight)+1'),name
    if page.locator('#readResult').is_visible() and page.locator('#readResult').inner_text()=='26.75':
        assert page.locator('#readResult').bounding_box()['height']<=100,name


def main():
    processes=[];logs=[];errors=[];requests=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);udp=port(socket.SOCK_DGRAM);http=[port(),port()]
        try:
            for i,role in enumerate(('server','client')):
                profile=default_profile(role)
                profile.network.address=f'127.0.0.2/8:{udp}' if role=='server' else f'0.0.0.0:{udp}'
                profile.device.accept_network_writes=role=='server'
                path=root/(role+'.json');path.write_text(profile.model_dump_json())
                env={**os.environ,'BACNET_ROLE':role,'BACNET_AUTOSTART':str(role=='server').lower(),
                     'WORKBENCH_PROFILE':str(path),'WORKBENCH_STATE_DIR':str(root/role),
                     'WORKBENCH_HOST':'127.0.0.1','WORKBENCH_PORT':str(http[i])}
                log=open(OUT/('discovery-'+role+'.log'),'w');logs.append(log)
                processes.append(subprocess.Popen([sys.executable,'-m','workbench'],env=env,stdout=log,stderr=subprocess.STDOUT))
            urls=[f'http://127.0.0.1:{p}' for p in http]
            for url in urls:
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/health',timeout=1);break
                    except Exception:time.sleep(.1)
                else:raise RuntimeError('HTTP startup failed')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv('BROWSER_EXECUTABLE_PATH') or None)
                context=browser.new_context(viewport={'width':1440,'height':1000},locale='ja-JP')
                page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:requests.append((r.url,r.method,r.post_data)))
                page.goto(urls[1]);page.wait_for_selector('body[data-ready="true"]')
                expect(page.locator('#pageTitle')).to_have_text('機器を探す')
                expect(page.locator('#discoveryScope')).to_have_value('broadcast')
                assert context.request.get(urls[1]+'/api/connections').json()['items']==[]
                page.locator('#discoverButton').click()
                expect(page.locator('#workspaceDialog')).to_be_visible()
                expect(page.locator('#remoteConnectionFields')).not_to_be_visible()
                page.locator('#networkInterface').select_option('lo|127.0.0.1')
                expect(page.locator('#networkHost')).to_have_value('127.0.0.1')
                expect(page.locator('#networkUDPPort')).to_have_value(str(udp))
                screenshot(page,'discovery-local-setup')
                with page.expect_response(lambda r:r.url.endswith('/api/discover')) as found:
                    page.locator('#networkApply').click()
                assert found.value.status==200,found.value.text()
                assert found.value.request.post_data_json['address']=='*'
                expect(page.locator('#workspaceDialog')).not_to_be_visible()
                expect(page.locator('#deviceRows')).to_contain_text('100001')
                assert context.request.get(urls[1]+'/api/connections').json()['items']==[]
                screenshot(page,'discovery-results-desktop')
                row=page.locator('#deviceRows tr').filter(has_text='100001')
                before=page.url
                row.focus();page.keyboard.press('Shift+F10')
                expect(page.locator('#rowMenu')).to_be_visible()
                page.keyboard.press('End');page.keyboard.press('Enter')
                expect(page.locator('#workspaceDialog')).to_be_visible()
                expect(page.locator('#readResult')).to_contain_text('Workbench Server')
                assert page.url==before
                for _ in range(12):
                    page.keyboard.press('Tab')
                    assert page.evaluate('document.activeElement.closest("#workspaceDialog")!==null')
                page.keyboard.press('Escape');expect(page.locator('#workspaceDialog')).not_to_be_visible()
                expect(row.locator('[data-row-menu]')).to_be_focused()
                row.click(button='right');expect(page.locator('#rowMenu')).to_be_visible()
                screenshot(page,'discovery-context-menu')
                page.keyboard.press('Escape')
                row.locator('[data-device]').click();expect(page.locator('#objectRows')).to_contain_text('22.4')
                before=page.url
                obj=page.locator('#objectRows tr').filter(has=page.locator('[data-inspect="analog-output,1"]'))
                obj.focus();page.keyboard.press('Shift+F10');page.keyboard.press('Home');page.keyboard.press('Enter')
                expect(page.locator('#workspaceDialog')).to_be_visible();assert page.url==before
                expect(page.locator('#armToggle,#dialogArm')).to_have_count(0)
                expect(page.locator('#writeButton')).to_be_enabled()
                page.locator('#writeValue').fill('26.75')
                with page.expect_response(lambda r:r.url.endswith('/api/write')) as written:page.locator('#writeButton').click()
                assert written.value.status==200,written.value.text()
                expect(page.locator('#readResult')).to_have_text('26.75')
                screenshot(page,'property-modal-desktop')
                page.set_viewport_size({'width':390,'height':844});screenshot(page,'property-modal-mobile')
                page.keyboard.press('Escape');expect(page.locator('#workspaceDialog')).not_to_be_visible()
                assert page.url==before
                page.set_viewport_size({'width':1440,'height':1000})
                # Runtime stays up while adding a persistent object and a second Device.
                server=context.new_page();server.on('pageerror',lambda e:errors.append(str(e)))
                server.goto(urls[0]);server.wait_for_selector('body[data-ready="true"]')
                go(server,'objects');server.locator('#pointNew').click()
                expect(server.locator('#pointSave')).to_be_enabled()
                server.locator('#pointName').fill('公開中に追加した値');server.locator('#pointValue').fill('12.5')
                server.locator('#pointName').focus()
                with server.expect_response(lambda r:r.url.endswith('/objects') and r.request.method=='PUT') as saved:
                    server.keyboard.press('Control+Enter')
                assert saved.value.status==200,saved.value.text()
                expect(server.locator('#workspaceDialog')).not_to_be_visible()
                expect(server.locator('#phase')).to_have_text('公開中')
                expect(server.locator('#objectRows')).to_contain_text('公開中に追加した値')
                expect(server.locator('#objectRows')).to_contain_text('26.75')
                screenshot(server,'live-object-addition')
                go(server,'hosting');server.locator('#hostNew').click()
                server.locator('#hostCreateName').fill('公開中に追加した機器')
                with server.expect_response(lambda r:r.url.endswith('/api/hosting') and r.request.method=='POST') as host:
                    server.locator('#hostCreateSubmit').click()
                assert host.value.status==200,host.value.text()
                expect(server.locator('[data-host-row="default"]')).to_contain_text('公開中')
                new_row=server.locator('[data-host-row="'+host.value.json()['id']+'"]')
                with server.expect_response(lambda r:r.url.endswith('/start') and r.request.method=='POST') as published:
                    row_action(server,new_row,'公開')
                assert published.value.status==200,published.value.text()
                expect(new_row).to_contain_text('公開中')
                expect(server.locator('[data-host-row="default"]')).to_contain_text('公開中')
                screenshot(server,'live-device-addition')
                assert not errors,errors
                assert not any('/write-arm' in url for url,method,body in requests)
                assert not any('destinationAddress' in (body or '') for url,method,body in requests)
                (OUT/'discovery-first-browser.json').write_text(json.dumps({'status':'passed','real_broadcast':True,
                    'no_remote_ip_entry':True,'no_saved_peers_before_discovery':True,'keyboard_menu_and_dialog':True,
                    'no_write_lease':True,'live_additions':True,'second_device_published':True,'screenshots':7,'browser_errors':errors},indent=2))
                print('Discovery-first, keyboard/modal, lease-free writes and live additions passed.')
                browser.close()
        finally:
            for process in processes:process.terminate()
            for process in processes:
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait()
            for log in logs:log.close()
if __name__=='__main__':main()
