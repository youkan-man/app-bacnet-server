"""Acceptance of the reviewed client journeys against independent real BACnet peers.

No mocked API/BACnet responses. The separate JS unit tests isolate late-response
ordering; this test records actual requests, target identity and navigation.
"""
import json
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import date

from playwright.sync_api import sync_playwright, expect
from browser_helpers import go, row_action
from workbench.models import default_profile, Profile

OUT=Path('artifacts');OUT.mkdir(exist_ok=True)

def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]

def main():
    children=[];logs=[];checks=[];images=[];errors=[];requests=[]
    with tempfile.TemporaryDirectory(prefix='client-review-') as tmp:
        root=Path(tmp);udp=port(socket.SOCK_DGRAM);http=[port(),port()]
        try:
            for i,role in enumerate(('server','client')):
                raw=default_profile(role).model_dump(mode='json')
                raw['network'].update(address=f'127.0.0.{2 if i==0 else 1}/8:{udp}',allow_broadcast=True)
                if role=='server':
                    raw['objects'] += [{'identifier':f'analog-value,{100+n}','name':f'Review value {n:03d}',
                        'properties':{'present-value':float(n),'units':'no-units'}} for n in range(106)]
                    raw.update(calendars=[{'instance':2,'name':'Review calendar','dates':[date.today().isoformat()]}],
                        schedules=[{'instance':2,'name':'Review schedule','default':18.,'weekly':[[] for _ in range(7)]}],
                        files=[{'instance':2,'name':'Review file','initial_text':'review-client-file-data','read_only':False}],
                        trends=[{'instance':2,'name':'Review trend','source_object':'analog-input,1','buffer_size':100}])
                path=root/(role+'.json');path.write_text(Profile.model_validate(raw).model_dump_json())
                env={**os.environ,'BACNET_ROLE':role,'BACNET_AUTOSTART':'true','WORKBENCH_PROFILE':str(path),
                    'WORKBENCH_STATE_DIR':str(root/role),'WORKBENCH_HOST':'127.0.0.1','WORKBENCH_PORT':str(http[i])}
                log=open(OUT/f'client-review-{role}.log','w');logs.append(log)
                children.append(subprocess.Popen([sys.executable,'-m','workbench'],env=env,stdout=log,stderr=subprocess.STDOUT))
            urls=[f'http://127.0.0.1:{p}' for p in http]
            for url in urls:
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/ready',timeout=1);break
                    except Exception:time.sleep(.1)
                else:raise RuntimeError('readiness failed')
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv('BROWSER_EXECUTABLE_PATH') or None)
                context=browser.new_context(viewport={'width':1440,'height':1000},locale='ja-JP',accept_downloads=True)
                page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:requests.append({'url':r.url,'method':r.method,'body':r.post_data_json if r.method=='POST' and r.post_data else None}))
                def count(path):return sum(r['url'].endswith(path) and r['method']=='POST' for r in requests)
                def check(name):checks.append(name)
                def shot(name):
                    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),name
                    page.screenshot(path=str(OUT/f'client-review-{name}.png'),full_page=True)
                    images.append({'file':f'client-review-{name}.png','viewport':page.viewport_size,'route':page.url})
                page.goto(urls[1]);page.wait_for_selector('body[data-ready="true"]')
                expect(page.locator('#runtimeToggle')).to_have_text('通信停止')
                expect(page.locator('#connectionsNavLabel')).to_have_text('保存した機器')
                go(page,'files');expect(page.locator('#fileRead')).to_be_disabled()
                expect(page.locator('#clientTaskRecover')).to_have_text('機器を選ぶ')
                shot('unselected-recovery');before=count('/api/files/read')
                page.locator('#clientTaskRecover').click();expect(page.locator('#view-devices')).to_be_visible()
                go(page,'events');go(page,'devices')
                assert page.evaluate('clientWorkflow.pendingTask') is None
                check('leaving recovery abandons the previous return task')
                go(page,'files')
                page.locator('#clientTaskRecover').click();expect(page.locator('#view-devices')).to_be_visible()
                page.locator('#discoverButton').click();expect(page.locator('#deviceRows')).to_contain_text('100001')
                row=page.locator('#deviceRows tr').filter(has_text='100001')
                expect(row.locator('[data-device]')).to_have_text('選択して戻る')
                row.locator('[data-device]').click();expect(page.locator('#view-files')).to_be_visible()
                expect(page.locator('#clientTaskIdentity')).to_contain_text('127.0.0.2')
                assert count('/api/files/read')==before
                check('missing-target recovery resumes original task without remote read')
                selected=page.locator('#activeTarget').input_value()
                discovered=count('/api/discover')
                page.locator('#runtimeToggle').click();expect(page.locator('#clientTaskRecover')).to_have_text('通信開始')
                page.locator('#clientTaskRecover').click();expect(page.locator('#clientTaskRecover')).not_to_be_visible()
                expect(page.locator('#view-files')).to_be_visible()
                expect(page.locator('#activeTarget')).to_have_value(selected)
                assert count('/api/discover')==discovered and count('/api/files/read')==before
                check('stopped communication resumes in place without rediscovery or reads')
                go(page,'objects');page.locator('#browseButton').click()
                expect(page.locator('#objectRows')).to_contain_text('Temperature setpoint')
                reads=count('/api/read');page.locator('#objectNext').click()
                expect(page.locator('#objectCount')).to_contain_text('101–')
                assert count('/api/read')==reads
                assert page.evaluate('state.page')==1
                page.locator('#objectPrev').click();expect(page.locator('#objectCount')).to_contain_text('1–100')
                check('pagination is not a browseForm submission')
                page.locator('#objectFilter').fill('analog-output,1')
                page.locator('[data-inspect="analog-output,1"]').click()
                expect(page.locator('#dialogTarget')).to_contain_text('Device 100001')
                expect(page.locator('#dialogTarget')).to_contain_text('127.0.0.2')
                assert page.locator('#dialogTarget').inner_text().count('Device 100001')==1
                shot('property-target-desktop')
                page.set_viewport_size({'width':390,'height':844});shot('property-target-mobile')
                page.set_viewport_size({'width':1440,'height':1000})
                reads=count('/api/read');page.locator('#dialogClose').focus();page.keyboard.press('Control+Enter')
                assert count('/api/read')==reads
                expect(page.locator('#workspaceDialog')).to_be_visible()
                page.locator('#readButton').click();expect(page.locator('#readResult')).to_have_text(re.compile(r'^21(?:\.0)?$'))
                page.locator('#writeValue').fill('28.25')
                page.locator('#propertyId').fill('object-name')
                expect(page.locator('#writeValue')).to_have_value('')
                expect(page.locator('#readResult')).to_have_text('未取得')
                assert count('/api/write')==0
                check('modal target is visible; changing property clears inherited write value')
                page.locator('#propertyId').fill('present-value')
                page.locator('#readButton').click();expect(page.locator('#readResult')).to_have_text(re.compile(r'^21(?:\.0)?$'))
                cov_before=count('/api/subscriptions');page.locator('#watchSelected').click()
                expect(page.locator('#workspaceDialog')).not_to_be_visible()
                expect(page.locator('#view-subscriptions')).to_be_visible()
                expect(page.locator('#covObject')).to_have_value('analog-output,1')
                assert count('/api/subscriptions')==cov_before
                page.locator('#covLifetime').fill('0');page.locator('#subscribeButton').click()
                expect(page.locator('#subscriptionRows')).to_contain_text('無期限')
                expect(page.locator('#subscriptionRows')).to_contain_text('監視中')
                shot('cov-explicit-start');page.locator('[data-cancel]').click()
                expect(page.locator('#subscriptionRows')).to_contain_text('停止')
                page.locator('#clientTaskReturn').click()
                expect(page.locator('#objectFilter')).to_have_value('analog-output,1')
                expect(page.locator('[data-inspect="analog-output,1"]')).to_be_focused()
                check('COV route only prepares form; explicit start and real indefinite cancellation')
                def object_task(identifier,label,view,field,value):
                    go(page,'objects');page.locator('#objectFilter').fill(identifier)
                    item=page.locator('#objectRows tr').filter(has=page.locator('[data-inspect="'+identifier+'"]'))
                    row_action(page,item,label);expect(page.locator('#view-'+view)).to_be_visible()
                    expect(page.locator('#'+field)).to_have_value(value)
                    expect(page.locator('#clientTaskReturn')).to_be_visible()
                object_task('file,2','ファイルを開く','files','fileObject','file,2')
                page.locator('#fileCount').fill('5');page.locator('#fileRead').click()
                expect(page.locator('#fileResult')).to_have_text('revie')
                expect(page.locator('#fileNext')).to_be_enabled();expect(page.locator('#fileExport')).to_be_enabled()
                with page.expect_download() as download:page.locator('#fileExport').click()
                document=json.loads(Path(download.value.path()).read_text())
                assert document['source']['object_id']=='file,2' and document['source']['address'].startswith('127.0.0.2')
                page.locator('#fileObject').fill('file,99')
                expect(page.locator('#fileResult')).to_have_text('未取得')
                expect(page.locator('#fileNext')).to_be_disabled();expect(page.locator('#fileExport')).to_be_disabled()
                check('file object handoff, export provenance, stale cursor invalidation')
                object_task('trend-log,2','ログを読む','history','historyObject','trend-log,2')
                page.locator('#historyRead').click();expect(page.locator('#historyExport')).to_be_enabled()
                page.locator('#historyObject').fill('trend-log,99')
                expect(page.locator('#historyNext')).to_be_disabled();expect(page.locator('#historyExport')).to_be_disabled()
                expect(page.locator('#historyRows tr')).to_have_count(0)
                check('trend object handoff and invalidation')
                object_task('schedule,2','スケジュールを編集','planner','plannerInstance','2')
                page.locator('#plannerRead').click();expect(page.locator('#plannerName')).to_have_value('Review schedule')
                page.locator('#plannerInstance').fill('99')
                expect(page.locator('#plannerResult')).to_contain_text('対象を変更')
                writes=count('/api/schedule/write');page.locator('#plannerWrite').click()
                expect(page.locator('#noticeText')).to_contain_text('上書きできません')
                assert count('/api/schedule/write')==writes
                check('schedule handoff and no stale-definition write to a changed instance')
                object_task('calendar,2','日付を編集','planner','plannerKind','calendar')
                page.locator('#plannerRead').click();expect(page.locator('#plannerName')).to_have_value('Review calendar')
                shot('object-specific-calendar')
                for view in ('profile','backup','certificates','events','diagnostics','vendor'):
                    go(page,view);expect(page.locator('#clientTaskIdentity')).to_contain_text('このクライアント')
                check('local maintenance is not presented as remote device configuration')
                page.goto(urls[1]+'#hosting/new');page.wait_for_selector('body[data-ready="true"]')
                expect(page.locator('#view-devices')).to_be_visible()
                expect(page.locator('#workspaceDialog')).not_to_be_visible()
                check('client cannot open server-only editors through direct URLs')
                assert not errors,errors
                (OUT/'client-operation-review-results.json').write_text(json.dumps({'status':'passed','checks':checks,'screenshots':images,'browser_errors':errors,'api_mocking':False},ensure_ascii=False,indent=2))
                print('Client operation review passed:',len(checks),'journey assertions,',len(images),'screenshots.')
                browser.close()
        finally:
            for process in children:process.terminate()
            for process in children:
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait()
            for log in logs:log.close()
if __name__=='__main__':main()
