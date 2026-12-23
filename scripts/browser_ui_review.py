from browser_helpers import row_action
"""Full route/viewport review against real server and client HTTP/BACnet processes."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date
from playwright.sync_api import sync_playwright, expect
from browser_helpers import assert_light_theme,go,select_target
from workbench.models import default_profile, Profile

OUT=Path('artifacts');OUT.mkdir(exist_ok=True)

def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]


def main():
    processes=[];logs=[];captures=[];errors=[];dialogs=[]
    with tempfile.TemporaryDirectory(prefix='full-ui-') as tmp:
        root=Path(tmp);hp=[port(),port()];up=[port(socket.SOCK_DGRAM),port(socket.SOCK_DGRAM)]
        try:
            for i,role in enumerate(('server','client')):
                p=default_profile(role).model_dump();p['network']['address']=f'127.0.0.1:{up[i]}'
                if role=='server':
                    p['device'].update(name='本館 空調制御盤',accept_network_writes=True)
                    p.update(calendars=[{'instance':1,'name':'休日','dates':[date.today().isoformat()]}],
                        schedules=[{'instance':1,'name':'平日運転','default':18.0,'weekly':[[{'time':'08:00','value':21.0},{'time':'18:00','value':None}]]+[[] for _ in range(6)]}],
                        files=[{'instance':1,'name':'設備メモ','initial_text':'空調試験用ファイル','read_only':False}],
                        trends=[{'instance':1,'name':'室温履歴','source_object':'analog-input,1','buffer_size':100}],
                        alarms=[{'instance':10,'name':'温度警報','initial_value':35.0}])
                path=root/f'{role}.json';path.write_text(Profile.model_validate(p).model_dump_json())
                env={**os.environ,'BACNET_ROLE':role,'BACNET_AUTOSTART':'true','WORKBENCH_HOST':'127.0.0.1','WORKBENCH_PORT':str(hp[i]),'WORKBENCH_PROFILE':str(path),'WORKBENCH_STATE_DIR':str(root/role)}
                log=open(OUT/f'ui-review-{role}.log','w');logs.append(log)
                processes.append(subprocess.Popen([sys.executable,'-m','workbench'],env=env,stdout=log,stderr=subprocess.STDOUT))
            urls=[f'http://127.0.0.1:{v}' for v in hp]
            for url in urls:
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/ready',timeout=1);break
                    except Exception:time.sleep(.1)
                else:raise RuntimeError('UI runtime not ready')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv("BROWSER_EXECUTABLE_PATH") or None)
                for role,url in zip(('server','client'),urls):
                    context=browser.new_context(viewport={'width':1440,'height':1000},locale='ja-JP')
                    page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('dialog',lambda d:(dialogs.append(d.message),d.dismiss()))
                    page.goto(url);page.wait_for_selector('body[data-ready="true"]')
                    if role=='client':select_target(page,f'127.0.0.1:{up[0]}',100001,name='本館 空調制御盤')
                    assert page.locator('#navigation > .nav-group').count()==5
                    assert page.locator("dialog").count()==1 and page.locator("iframe").count()==0
                    views=page.locator('#navigation [data-view]:visible').evaluate_all('(nodes)=>nodes.map(n=>n.dataset.view)')
                    def capture(name,state='loaded'):
                        page.evaluate('window.scrollTo(0,0)')
                        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),name
                        assert page.locator('main > section.view:visible').count()==1,name
                        assert page.locator('.page-heading').evaluate("e=>getComputedStyle(e).position")=='static'
                        file=f'review-{role}-{name}.png'
                        page.screenshot(path=str(OUT/file),full_page=True)
                        captures.append({'file':file,'role':role,'route':page.url.split('#')[-1],'viewport':page.viewport_size,'state':state})
                    for view in views:
                        go(page,view)
                        if view=='objects':
                            page.locator('#browseButton').click();expect(page.locator('#objectRows')).to_contain_text('Zone temperature')
                        elif view=='devices':
                            page.locator('#discoverButton').click();expect(page.locator('#deviceRows')).to_contain_text('100001')
                        elif view=='alarms':
                            page.locator('#alarmRead').click();expect(page.locator('#alarmRows')).to_contain_text('high-limit')
                        elif view=='planner':
                            page.locator('#plannerRead').click();expect(page.locator('#plannerName')).to_have_value('平日運転')
                        elif view=='history':
                            page.locator('#historyRead').click();expect(page.locator('#historyRows tr')).not_to_have_count(0)
                        elif view=='files':
                            page.locator('#fileRead').click();expect(page.locator('#fileResult')).to_have_text('空調試験用ファイル')
                        elif view=='certificates':
                            expect(page.locator('#certificateMetadata')).to_contain_text('状態')
                        elif view=='connections' and role=='server':
                            expect(page.locator('#networkAddress')).to_have_value(f'127.0.0.1:{up[0]}')
                            # Server local settings are a primary task, not an editor
                            # under a nonexistent server connection list.
                            expect(page.locator('#pageBack')).not_to_be_visible()
                        capture(view+'-desktop')
                        page.set_viewport_size({'width':390,'height':844});capture(view+'-mobile')
                        page.set_viewport_size({'width':1440,'height':1000})
                    # Add/edit replace the list rectangle; browser Back restores search.
                    if role=='server':
                        go(page,'hosting');page.locator('#hostFilter').fill('本館')
                        before=page.locator('#hostFilter').input_value()
                        page.locator('#hostNew').click();expect(page.locator('#view-hosting')).to_be_visible()
                        expect(page.locator('#view-host-new')).to_be_visible();page.locator('#hostCreateName').fill('別棟・長い名前の空調制御デバイス')
                        capture('create-desktop','draft')
                        page.keyboard.press('Escape');expect(page.locator('#hostFilter')).to_have_value(before)
                        row_action(page,page.locator('[data-host-row="default"]'),'設定');expect(page.locator('#view-hosting')).to_be_visible()
                        capture('device-edit-desktop','populated')
                    else:
                        go(page,'connections');page.locator('[data-edit-destination]').click()
                        expect(page.locator('#view-connections')).to_be_visible()
                        expect(page.locator('#destinationName')).to_have_value('本館 空調制御盤')
                        expect(page.locator('#networkApply')).to_have_text('保存して接続')
                        assert page.locator('#destinationForm,#destinationSave,#networkStart').count()==0
                        expect(page.locator('#networkBBMDField')).not_to_be_visible()
                        page.locator('#networkMode').select_option('foreign');expect(page.locator('#networkBBMDField')).to_be_visible()
                        expect(page.locator('#networkPeersField')).not_to_be_visible()
                        page.locator('#networkMode').select_option('normal');capture('connection-edit-desktop')
                        page.set_viewport_size({'width':390,'height':844});capture('connection-edit-mobile')
                        page.set_viewport_size({'width':1440,'height':1000})
                    go(page,'objects');page.locator('#browseButton').click();expect(page.locator('#objectRows')).to_contain_text('Zone temperature')
                    page.locator('#objectFilter').fill('analog-output')
                    page.locator('[data-inspect="analog-output,1"]').click()
                    expect(page.locator('#view-objects')).to_be_visible()
                    page.locator('#readButton').click();expect(page.locator('#readResult')).to_contain_text('21')
                    capture('object-detail-desktop')
                    page.reload();page.wait_for_selector('body[data-ready="true"]');expect(page.locator('#view-object-detail')).to_be_visible()
                    page.locator('#dialogClose').click();expect(page.locator('#view-objects')).to_be_visible()
                    # Theme, small-screen menu, and enlarged text are actual operations.
                    page.set_viewport_size({'width':390,'height':844});assert_light_theme(page)
                    capture('objects-mobile-light');go(page,'events');capture('events-mobile-light')
                    page.locator('#menuToggle').click();expect(page.locator('#main')).not_to_be_visible()
                    page.screenshot(path=str(OUT/f'review-{role}-menu-mobile.png'),full_page=True)
                    captures.append({'file':f'review-{role}-menu-mobile.png','role':role,'route':'menu','viewport':page.viewport_size,'state':'open'})
                    page.locator('#menuToggle').click()
                    # A form notice does not move the action/result area.
                    go(page,'profile');button=page.locator('#profileValidate');before=button.bounding_box();button.click()
                    expect(page.locator('#noticeText')).to_contain_text('有効');after=button.bounding_box()
                    assert abs(before['y']-after['y'])<2,(before,after)
                    page.set_viewport_size({'width':1440,'height':1000});page.evaluate("document.documentElement.style.fontSize='20px'")
                    capture('profile-enlarged','20px root text')
                    context.close()
                assert not errors,errors
                assert not dialogs,dialogs
                (OUT/'full-ui-review-results.json').write_text(json.dumps({'status':'passed','captures':captures,'browser_errors':errors,'dialogs':dialogs,
                    'checks':['categorized-navigation','all-role-pages','normal-flow-header','in-place-editors','escape-focus-return','direct-detail-route','one-connection-form','conditional-transport-fields','stable-status-slot','native-modal','mobile-menu','light-only','enlarged-text']},ensure_ascii=False,indent=2))
                browser.close()
                print(f'Full UI route review passed: {len(captures)} real screenshots; no mocked API responses.')
        finally:
            for p in processes:p.terminate()
            for p in processes:
                try:p.wait(5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            for log in logs:log.close()

if __name__=='__main__':main()
