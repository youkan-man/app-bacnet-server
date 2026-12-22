"""Account-free browser workflows against a live BACnet server (no API mocks)."""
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
from playwright.sync_api import sync_playwright,expect
from workbench.models import default_profile,Profile

ARTIFACTS=Path('artifacts');ARTIFACTS.mkdir(exist_ok=True)


def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,kind) as sock:sock.bind(('127.0.0.1',0));return sock.getsockname()[1]


def shot(page,name):
    page.evaluate('window.scrollTo(0,0)')
    page.screenshot(path=str(ARTIFACTS/(name+'.png')),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'),name


def confirm(page):
    expect(page.locator('#confirmDialog')).to_be_visible()
    page.locator('#confirmCheck').check();page.locator('#confirmAccept').click()


def main():
    with tempfile.TemporaryDirectory(prefix='bacnet-ops-browser-') as temporary:
        root=Path(temporary);http,udp=port(),port(socket.SOCK_DGRAM)
        profile=default_profile('server').model_dump(mode='json')
        profile['device']['accept_network_writes']=True;profile['network']['address']=f'127.0.0.1:{udp}'
        profile.update(
            calendars=[{'instance':1,'name':'休日カレンダー','dates':[date.today().isoformat()]}],
            schedules=[{'instance':1,'name':'平日運転','default':18.,'weekly':[[{'time':'08:00','value':21.},{'time':'18:00','value':None}]]+[[] for _ in range(6)]}],
            files=[{'instance':1,'name':'試験文書','initial_text':'hello BACnet','read_only':False}],
            trends=[{'instance':1,'name':'室温履歴','source_object':'analog-input,1','buffer_size':100}],
            alarms=[{'instance':10,'name':'高温アラーム','initial_value':35.}])
        (root/'profile.json').write_text(Profile.model_validate(profile).model_dump_json())
        env={**os.environ,'WORKBENCH_HOST':'127.0.0.1','WORKBENCH_PORT':str(http),
             'WORKBENCH_PROFILE':str(root/'profile.json'),'WORKBENCH_STATE_DIR':str(root/'state'),'BACNET_AUTOSTART':'true','BACNET_ROLE':'server'}
        url=f'http://127.0.0.1:{http}'
        with open(ARTIFACTS/'operations-browser.log','w') as output:
            process=subprocess.Popen([sys.executable,'-m','workbench'],env=env,stdout=output,stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:urllib.request.urlopen(url+'/health',timeout=1);break
                    except Exception:time.sleep(.1)
                else:raise RuntimeError('HTTP did not start')
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(executable_path=os.getenv('BROWSER_EXECUTABLE_PATH') or None)
                    context=browser.new_context(viewport={'width':1440,'height':1000},locale='ja-JP',accept_downloads=True)
                    page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    requests=[]
                    page.on('request',lambda request:requests.append(request.url))
                    page.goto(url);page.wait_for_selector('body[data-ready="true"]')
                    expect(page.locator('#loginScreen,#loginForm,#logoutButton,[data-role]')).to_have_count(0)
                    expect(page.locator('input[type=password]')).to_have_count(0)
                    assert not context.cookies()
                    shot(page,'direct-console-desktop')
                    page.locator('#armToggle').click();confirm(page)
                    page.locator('[data-view="alarms"]').click();page.locator('#alarmRead').click()
                    expect(page.locator('#alarmRows')).to_contain_text('high-limit')
                    shot(page,'operations-alarms-desktop')
                    page.locator('[data-alarm="analog-value,10"][data-transition="0"]').click();confirm(page)
                    expect(page.locator('[data-alarm="analog-value,10"][data-transition="0"]')).to_have_text('確認済')
                    page.locator('[data-view="planner"]').click();page.locator('#plannerRead').click()
                    expect(page.locator('#weekly0')).to_have_value('08:00:00 = 21\n18:00:00 = null')
                    expect(page.locator('#plannerName')).to_have_value('平日運転')
                    page.locator('#weekly0').fill('08:00 = 23.5\n18:00 = null')
                    page.locator('#plannerWrite').click();confirm(page)
                    expect(page.locator('#plannerResult')).to_contain_text('acknowledged')
                    page.locator('#plannerRead').click();expect(page.locator('#weekly0')).to_have_value(__import__('re').compile(r'23\.5'))
                    shot(page,'operations-schedule-desktop')
                    page.locator('#plannerKind').select_option('calendar');page.locator('#plannerRead').click()
                    expect(page.locator('#calendarDates')).to_have_value(date.today().isoformat())
                    expect(page.locator('#plannerName')).to_have_value('休日カレンダー')
                    shot(page,'operations-calendar-desktop')
                    page.locator('#plannerInstance').fill('999');page.locator('#plannerRead').click()
                    expect(page.locator('#noticeText')).to_contain_text('unknown-object')
                    expect(page.locator('#calendarDates')).to_have_value(date.today().isoformat())
                    page.locator('#plannerWrite').click()
                    expect(page.locator('#noticeText')).to_contain_text('上書きできません')
                    expect(page.locator('#confirmDialog')).not_to_be_visible()
                    page.locator('#plannerInstance').fill('1');page.locator('#plannerRead').click()
                    expect(page.locator('#noticeText')).to_contain_text('編集フォームへ反映')
                    page.locator('[data-view="files"]').click();page.locator('#fileRead').click()
                    expect(page.locator('#fileResult')).to_have_text('hello BACnet')
                    page.locator('#fileWriteData').fill('updated data');page.locator('#fileWrite').click();confirm(page)
                    expect(page.locator('#fileResult')).to_have_text('updated data')
                    shot(page,'operations-file-desktop')
                    page.locator('[data-view="history"]').click();page.locator('#historyRead').click()
                    expect(page.locator('#historyRows')).to_contain_text('22.399')
                    shot(page,'operations-trend-desktop')
                    page.locator('[data-view="security"]').click();page.locator('#auditVerify').click()
                    expect(page.locator('#integrityResult')).to_contain_text('valid')
                    page.locator('#certificateRefresh').click();expect(page.locator('#certificateMetadata')).to_contain_text('false')
                    shot(page,'operations-security-desktop')
                    with page.expect_response(lambda response: response.url.endswith('/api/backup/export')) as exporting:
                        with page.expect_download() as downloading:page.locator('#snapshotExport').click()
                    snapshot_path=root/'snapshot.json';downloading.value.save_as(snapshot_path)
                    # Download must be byte-for-byte identical, including JSON number spellings.
                    assert snapshot_path.read_bytes()==exporting.value.body()
                    snapshot=json.loads(snapshot_path.read_text());assert 'PRIVATE KEY' not in snapshot_path.read_text()
                    assert isinstance(snapshot['profile']['schedules'][0]['default'],float)
                    page.locator('#runtimeToggle').click();confirm(page)
                    expect(page.locator('#phase')).to_have_text('停止中')
                    page.locator('#snapshotFile').set_input_files(snapshot_path)
                    expect(page.locator('#noticeText')).to_contain_text('復元ファイルを読み込みました')
                    page.locator('#snapshotRestore').click()
                    with page.expect_response(lambda response: response.url.endswith('/api/backup/restore')) as restoring:
                        confirm(page)
                    assert restoring.value.status==200,restoring.value.text()
                    expect(page.locator('#integrityResult')).to_contain_text('restored')
                    assert json.loads(page.locator('#integrityResult').inner_text())['restored'] is True
                    page.locator('[data-view="planner"]').click();page.locator('#plannerKind').select_option('schedule')
                    page.locator('#plannerLoad').click()
                    expect(page.locator('#plannerName')).to_have_value('平日運転')
                    page.set_viewport_size({'width':390,'height':844});shot(page,'operations-schedule-mobile')
                    # A new browser with no cookies has identical access, not a viewer role.
                    second_context=browser.new_context(viewport={'width':390,'height':844},locale='ja-JP')
                    second=second_context.new_page();second.on('pageerror',lambda e:errors.append(str(e)))
                    second.on('request',lambda request:requests.append(request.url))
                    second.goto(url);second.wait_for_selector('body[data-ready="true"]')
                    expect(second.locator('#loginScreen,#loginForm,#logoutButton,[data-role]')).to_have_count(0)
                    expect(second.locator('#runtimeToggle')).to_be_enabled()
                    expect(second.locator('[data-view="security"]')).to_be_visible()
                    second.locator('[data-view="profile"]').click()
                    expect(second.locator('#profileSave')).to_be_enabled()
                    second.locator('#profileValidate').click()
                    expect(second.locator('#noticeText')).to_contain_text('入力形式は有効')
                    second.locator('#profileSave').click()
                    expect(second.locator('#noticeText')).to_contain_text('プロファイルを保存')
                    second.locator('#runtimeToggle').click()
                    expect(second.locator('#phase')).to_contain_text('通信中')
                    expect(second.locator('#armToggle')).to_be_enabled()
                    second.locator('#armToggle').click();confirm(second)
                    expect(second.locator('#armToggle')).to_contain_text('書込をロック')
                    # Both browsers see the same transient write-confirmation state.
                    page.bring_to_front()
                    expect(page.locator('#armToggle')).to_contain_text('書込をロック',timeout=10000)
                    second.bring_to_front()
                    second.locator('#armToggle').click()
                    page.bring_to_front()
                    expect(page.locator('#armToggle')).to_have_text('書込ロック解除',timeout=10000)
                    second.bring_to_front()
                    second.locator('[data-view="security"]').click()
                    second.locator('#auditVerify').click()
                    expect(second.locator('#integrityResult')).to_contain_text('"valid": true')
                    expect(second.locator('#certificateCsr')).to_be_visible()
                    shot(second,'direct-maintenance-mobile')
                    assert not context.cookies() and not second_context.cookies()
                    assert not any('/api/auth/' in url for url in requests),requests
                    second_context.close()
                    assert not errors,errors
                    (ARTIFACTS/'operations-browser-results.json').write_text(json.dumps({'status':'passed','screenshots':9,
                        'checks':['direct-console','all-pages-no-account','two-browser-shared-write-state','no-auth-requests-or-cookies','alarm-ack','schedule-read-write','calendar-read','partial-read-blocks-overwrite','file-read-write',
                                  'trend-read-range','snapshot-export-restore','audit-integrity','certificate-status'],
                        'wire':'actual BACnet UDP; no API response mocks'},indent=2))
                    print('Account-free operational browser workflows passed.')
                    browser.close()
            finally:
                process.terminate()
                try:process.wait(5)
                except subprocess.TimeoutExpired:process.kill();process.wait()


if __name__=='__main__':main()
