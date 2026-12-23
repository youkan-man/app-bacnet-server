from browser_helpers import row_action
from browser_helpers import expect_no_write_gate
from browser_helpers import go, assert_light_theme
"""Real server hosting and client single-context workflows, with no API mocks."""
import json,os,re,socket,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from workbench.models import default_profile
from browser_helpers import select_target

OUT=Path('artifacts');OUT.mkdir(exist_ok=True)
def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def shot(page,name):
    page.evaluate('window.scrollTo(0,0)');page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),name

def main():
    children=[];logs=[]
    with tempfile.TemporaryDirectory(prefix='hosting-browser-') as tmp:
        root=Path(tmp);http=[port(),port()];udp=[port(socket.SOCK_DGRAM),port(socket.SOCK_DGRAM)]
        try:
            for i,role in enumerate(('server','client')):
                p=default_profile(role);p.network.address=f'127.0.0.1:{udp[i]}';p.device.accept_network_writes=role=='server'
                config=root/(role+'.json');config.write_text(p.model_dump_json())
                env={**os.environ,'BACNET_ROLE':role,'BACNET_AUTOSTART':'true','WORKBENCH_PROFILE':str(config),'WORKBENCH_STATE_DIR':str(root/role),'WORKBENCH_HOST':'127.0.0.1','WORKBENCH_PORT':str(http[i])}
                log=open(OUT/(role+'-hosting-browser.log'),'w');logs.append(log)
                children.append(subprocess.Popen([sys.executable,'-m','workbench'],env=env,stdout=log,stderr=subprocess.STDOUT))
            urls=[f'http://127.0.0.1:{p}' for p in http]
            for url in urls:
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/ready',timeout=1);break
                    except Exception:time.sleep(.1)
                else:raise RuntimeError('Runtime readiness failed')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv('BROWSER_EXECUTABLE_PATH') or None)
                ctx=browser.new_context(viewport={'width':1440,'height':1000},locale='ja-JP')
                server,client=ctx.new_page(),ctx.new_page();errors=[];dialogs=[];requests=[]
                for page in (server,client):
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('dialog',lambda d:(dialogs.append(d.message),d.dismiss()))
                    page.on('request',lambda r:requests.append((r.url,r.post_data)))
                server.goto(urls[0]);server.wait_for_selector('body[data-ready="true"]')
                expect(server.locator('#pageTitle')).to_have_text('公開デバイス')
                for view in ['devices','services']:expect(server.locator(f'[data-view="{view}"]')).not_to_be_visible()
                expect(server.locator('#workspaceDialog')).not_to_be_visible()
                hosts=[]
                for i,name in enumerate(('本館 AHU-01','別棟 AHU-02')):
                    go(server,"hosting");server.locator('#hostNew').click()
                    server.locator('#hostCreateName').fill(name);server.locator('#hostCreateInstance').fill(str(310001+i))
                    with server.expect_response(lambda r:r.url.endswith('/api/hosting') and r.request.method=='POST') as created:server.locator('#hostCreateSubmit').click()
                    assert created.value.status==200,created.value.text()
                    h=created.value.json();hosts.append(h)
                    row=server.locator('[data-host-row="'+h['id']+'"]');expect(row).to_contain_text(name)
                    row.get_by_role('button',name='管理',exact=True).click();expect(server.locator('#activeHost option:checked')).to_contain_text(name)
                    expect(server.locator('#activeHost')).to_have_value(h['id'])
                    expect(server.locator('#localInstance')).to_have_text(str(310001+i))
                    server.locator('#pointNew').click();server.locator('#pointName').fill('室温センサー '+str(i+1))
                    server.locator('#pointValue').fill(str(22.5+i*5));server.locator('#pointCommandable').check();server.locator('#pointUnits').fill('degrees-celsius')
                    server.locator('#pointSave').click();expect(server.locator('#objectRows')).to_contain_text('室温センサー')
                    server.locator('#runtimeToggle').click();expect(server.locator('#phase')).to_have_text('公開中')
                    expect(server.locator('#objectRows')).to_contain_text('analog-value,1')
                go(server,"hosting");expect(server.locator('#hostRunning')).to_have_text('3')
                shot(server,'hosting-devices-desktop')
                server.locator('[data-host-select="'+hosts[0]['id']+'"]').click();server.locator('[data-inspect="analog-value,1"]').click()
                expect(server.locator('#localValueSave')).to_be_enabled()
                expect(server.locator('#activeHost')).to_have_value(hosts[0]['id'])
                expect(server.locator('#activeHost option:checked')).to_contain_text('本館 AHU-01')
                expect(server.locator('#localInstance')).to_have_text('310001')
                shot(server,'hosting-object-desktop')
                client.goto(urls[1]);client.wait_for_selector('body[data-ready="true"]')
                expect(client.locator('[data-view="hosting"]')).not_to_be_visible()
                expect(client.locator('#pageTitle')).to_have_text('機器を探す')
                forbidden='#discoveryAddress,#browseAddress,#browseInstance,#covAddress,#serviceAddress,#alarmAddress,#plannerAddress,#historyAddress,#fileAddress'
                expect(client.locator(forbidden)).to_have_count(0)
                select_target(client,hosts[0]['profile']['network']['address'],310001,name='本館の接続先')
                first_id=client.locator('#activeTarget').input_value()
                client.locator('#discoverButton').click();expect(client.locator('#deviceRows')).to_contain_text('310001')
                client.locator('[data-device]').click();expect(client.locator('#objectRows')).to_contain_text('22.5')
                expect(client.locator('#activeTarget')).to_have_value(first_id)
                expect(client.locator('#activeTarget option:checked')).to_have_text('本館の接続先')
                client.locator('[data-inspect="analog-value,1"]').click();expect_no_write_gate(client)
                expect(client.locator('#writeButton')).to_be_enabled();client.locator('#writeValue').fill('24.75')
                with client.expect_response(lambda r:r.url.endswith('/api/write')) as written:client.locator('#writeButton').click()
                assert written.value.status==200,written.value.text()
                expect(client.locator('#readResult')).to_have_text('24.75')
                server.locator('#readButton').click();expect(server.locator('#readResult')).to_have_text('24.75')
                server.locator('#localPriority').fill('8');server.locator('#localValue').fill('26.25');server.locator('#localValueSave').click()
                expect(server.locator('#readResult')).to_have_text('26.25')
                client.locator('#readButton').click();expect(client.locator('#readResult')).to_have_text('26.25');shot(client,'client-single-target-desktop')
                select_target(client,hosts[1]['profile']['network']['address'],310002,name='別棟の接続先')
                second_id=client.locator('#activeTarget').input_value();assert first_id!=second_id
                go(client,"objects");client.locator('#browseButton').click();expect(client.locator('#objectRows')).to_contain_text('27.5')
                client.locator('#activeTarget').select_option(first_id);expect(client.locator('#activeTarget')).to_be_enabled();client.locator('#browseButton').click();expect(client.locator('#objectRows')).to_contain_text('26.25')
                address=hosts[0]['profile']['network']['address']
                for view,button in [('alarms','alarmRead'),('history','historyRead'),('files','fileRead'),('services','sendService')]:
                    go(client,view)
                    with client.expect_request(lambda r:r.method=='POST' and '/api/' in r.url) as request:client.locator('#'+button).click()
                    assert request.value.post_data_json['address']==address
                    expect(client.locator('#'+button)).to_be_enabled();expect(client.locator('#contextEndpoint')).to_contain_text(address)
                go(server,"profile");draft=server.locator('#profileEditor').input_value()+'\n'
                server.locator('#profileEditor').fill(draft);server.reload();server.wait_for_selector('body[data-ready="true"]')
                expect(server.locator('#profileEditor')).to_have_value(draft)
                go(server,"hosting")
                row=server.locator('[data-host-row="'+hosts[0]['id']+'"]');row_action(server,row,'停止')
                expect(row).to_contain_text('停止中');other=server.locator('[data-host-row="'+hosts[1]['id']+'"]');expect(other).to_contain_text('公開中')
                client.locator('#activeTarget').select_option(second_id);expect(client.locator('#activeTarget')).to_be_enabled();go(client,"objects");client.locator('#browseButton').click();expect(client.locator('#objectRows')).to_contain_text('27.5')
                separate=browser.new_context();third=separate.new_page();third.goto(urls[0]);third.wait_for_selector('body[data-ready="true"]')
                expect(third.locator('#activeHost')).to_have_value('default');separate.close()
                server.set_viewport_size({'width':390,'height':844});shot(server,'hosting-devices-mobile')
                client.set_viewport_size({'width':390,'height':844});shot(client,'client-single-target-mobile')
                assert_light_theme(client);shot(client,'client-single-target-mobile-light')
                row_action(server,row,'削除');expect(server.locator('#hostRows')).not_to_contain_text('本館 AHU-01')
                expect(server.locator('#activeHost')).to_have_value('default')
                expect(server.locator('#activeHost option:checked')).to_contain_text('Workbench Server')
                assert json.loads(server.locator('#profileEditor').input_value())['device']['instance']==100001
                assert not dialogs,dialogs
                assert not errors,errors
                assert not any('/api/auth/' in url for url,_ in requests)
                (OUT/'hosting-browser-results.json').write_text(json.dumps({'status':'passed','screenshots':6,'checks':['two-real-hosted-devices','server-specific-navigation','persistent-object-create','publish-stop-isolation','remote-property-write','local-present-value-update','shared-target-all-operations','target-switch','browser-local-host-context','selector-context-consistency','named-target-retained-after-discovery','selected-host-removal-context','draft-reload','direct-delete','no-dialogs','no-address-reentry','no-login'],'transport':'real BACnet UDP; no mocked API responses'},indent=2))
                print('Server hosting and single-context browser workflows passed.');browser.close()
        finally:
            for child in children:child.terminate()
            for child in children:
                try:child.wait(timeout=5)
                except subprocess.TimeoutExpired:child.kill();child.wait()
            for log in logs:log.close()
if __name__=='__main__':main()
