"""No client control is accepted without a recorded user goal and design decision."""
from pathlib import Path
from html.parser import HTMLParser
import json
import re

ROOT=Path(__file__).resolve().parents[1]
EXCLUDED={'view-hosting','view-host-new','view-host-edit','view-point-edit'}
VOID={'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}

class ClientControls(HTMLParser):
    def __init__(self):
        super().__init__();self.stack=[];self.controls=[];self.navigation=[];self.buttons={}
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        # HTML option end tags may be omitted in the legacy template.
        if tag=='option' and self.stack and self.stack[-1][0]=='option':self.stack.pop()
        ancestors=[a for _,a in self.stack]+[attrs]
        excluded=any(a.get('data-app')=='server' or a.get('id') in EXCLUDED for a in ancestors)
        if tag in ('button','input','select','textarea','a') and not excluded:
            if attrs.get('data-view'):self.navigation.append(attrs['data-view'])
            else:
                assert attrs.get('id'),f'Client control must have a stable reviewed ID: {tag} {attrs}'
                self.controls.append(attrs['id'])
                if tag=='button':self.buttons[attrs['id']]=attrs
        if tag not in VOID:self.stack.append((tag,attrs))
    def handle_endtag(self,tag):
        for n in range(len(self.stack)-1,-1,-1):
            if self.stack[n][0]==tag:self.stack=self.stack[:n];break


def inventory():return json.loads((ROOT/'docs/client-operation-inventory.json').read_text())

def test_every_client_control_has_one_reasoned_review_record():
    page=ClientControls();page.feed((ROOT/'workbench/static/index.html').read_text())
    manifest=inventory();records=manifest['static_controls']
    actual={r['id'] for r in records}
    assert len(page.controls)==len(set(page.controls))
    assert len(records)==len(actual)
    assert actual==set(page.controls),{'unreviewed':set(page.controls)-actual,'removed':actual-set(page.controls)}
    for record in records:
        for key in ('scope','intent','rationale','effect','outcome'):
            assert record[key].strip(),(record['id'],key)
        assert record['intent']!=record['label'],record['id']  # A label alone is not a rationale.
    assert set(page.navigation)=={r['view'] for r in manifest['navigation']}
    assert len(page.navigation)==len(manifest['navigation'])


def test_dynamic_and_keyboard_operations_are_documented_and_implemented():
    manifest=inventory();source='\n'.join(p.read_text() for p in (ROOT/'workbench/static').glob('*.js'))
    for item in manifest['dynamic_controls']:
        for field in ('intent','rationale','scope','effect','verification'):assert item[field].strip()
        selector=item['selector']
        token=selector.removeprefix('[').removesuffix(']')
        if token=='id^="weekly"':assert '"weekly"+i' in source
        else:assert token in source,item['id']
    assert len(manifest['keyboard'])==7
    doc=(ROOT/'docs/CLIENT-OPERATION-REVIEW.md').read_text()
    for item in manifest['static_controls']:assert '`'+item['id']+'`' in doc
    assert '第三者' in doc and '自己レビュー' in doc


def test_pagination_is_not_an_implicit_request_submission():
    page=ClientControls();page.feed((ROOT/'workbench/static/index.html').read_text())
    assert page.buttons['objectPrev'].get('type')=='button'
    assert page.buttons['objectNext'].get('type')=='button'


def test_replaced_hidden_defaults_and_dead_breadcrumb_are_absent():
    html=(ROOT/'workbench/static/index.html').read_text()
    assert 'id="pageBack"' not in html
    assert '>23.0</textarea>' not in html
    assert '次の16件' not in html
    source=(ROOT/'workbench/static/app.js').read_text()
    assert 'lifetime:120,confirmed:true' not in source
    assert '"通信停止"' in source and '"通信開始"' in source
