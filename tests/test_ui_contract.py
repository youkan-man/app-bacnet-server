"""Prevent reintroducing blocking dialogs or per-page network entry."""
from pathlib import Path
from html.parser import HTMLParser
import re

ROOT=Path(__file__).resolve().parents[1]/"workbench"/"static"
class Structure(HTMLParser):
    def __init__(self):super().__init__();self.tags=[]
    def handle_starttag(self,tag,attrs):self.tags.append((tag,dict(attrs)))

def test_no_confirmation_dialog_implementation_remains():
    html=(ROOT/"index.html").read_text()
    parser=Structure();parser.feed(html)
    assert sum(tag=="dialog" and attrs.get("id")=="workspaceDialog" for tag,attrs in parser.tags)==1
    source="\n".join(p.read_text() for p in ROOT.glob("*.js"))
    for pattern in [r"\bconfirmOperation\b",r"\bconfirm\s*\(",r"\balert\s*\(",r"\bprompt\s*\(",r"beforeunload"]:
        assert not re.search(pattern,source),pattern

def test_target_fields_exist_only_in_connection_page():
    parser=Structure();parser.feed((ROOT/"index.html").read_text())
    ids={attrs.get("id") for _,attrs in parser.tags}
    assert {"activeTarget","activeHost","destinationAddress","networkAddress"}<=ids
    assert not {"discoveryAddress","browseAddress","browseInstance","objectSource","covAddress","serviceAddress",
                "alarmAddress","plannerAddress","historyAddress","fileAddress"}&ids
    assert 'function targetAddress()' in (ROOT/"context.js").read_text()

def test_server_navigation_has_real_device_management_and_is_distinct():
    parser=Structure();parser.feed((ROOT/"index.html").read_text())
    nav={a['data-view']:a.get('data-app') for _,a in parser.tags if 'data-view' in a}
    assert nav['hosting']=='server'
    for view in ('devices','subscriptions','services'):assert nav[view]=='client'
    ids={a.get('id') for _,a in parser.tags}
    assert {'hostCreateForm','hostRows','pointForm','localValueForm'}<=ids

def test_all_static_ids_are_unique():
    parser=Structure();parser.feed((ROOT/"index.html").read_text())
    ids=[a['id'] for _,a in parser.tags if 'id' in a]
    assert len(ids)==len(set(ids))

def test_context_switch_and_target_identity_regressions():
    import subprocess
    result=subprocess.run(['node','scripts/test_context.cjs'],cwd=ROOT.parent.parent,
                          capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stdout+result.stderr
    assert 'Context switching checks passed' in result.stdout


def test_navigation_groups_and_dedicated_editor_routes():
    import xml.etree.ElementTree as ET
    # The HTML parser records semantic structure without external test dependencies.
    class Parents(HTMLParser):
        def __init__(self):super().__init__();self.stack=[];self.parents={};self.groups=[]
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if "id" in a:self.parents[a["id"]]=list(self.stack)
            if "nav-group" in a.get("class",""):self.groups.append(a.get("aria-label"))
            if tag not in {"input","meta","link","br","hr","img","source","wbr"}:self.stack.append((tag,a.get("id")))
        def handle_endtag(self,tag):
            for i in range(len(self.stack)-1,-1,-1):
                if self.stack[i][0]==tag:self.stack=self.stack[:i];break
    page=Parents();page.feed((ROOT/"index.html").read_text())
    assert page.groups==["接続","データ操作","機器機能","保守","開発"]
    for form,view in [("hostCreateForm","host-new"),("hostEditForm","host-edit"),("pointForm","point-edit"),("networkForm","connection-edit"),("inspector","object-detail")]:
        assert ("section","view-"+view) in page.parents[form]
    ids=set(page.parents)
    assert not {"destinationForm","destinationSave","destinationTransport","networkStart","contextName","contextTransport","mstpEditor"}&ids
    assert ("form","networkForm") in page.parents["destinationAddress"]
    assert ("form","networkForm") in page.parents["networkAddress"]


def test_non_sticky_content_header_and_no_duplicate_network_forms():
    source=(ROOT/"index.html").read_text()
    assert 'class="topbar"' not in source
    assert 'class="contextbar"' not in source
    assert not (ROOT/"mstp.js").exists()
    assert '.page-heading{position:static' in (ROOT/"app.css").read_text()


def test_nic_selection_fills_address_and_preserves_port():
    import subprocess
    result=subprocess.run(['node','scripts/test_network_interfaces.cjs'],cwd=ROOT.parent.parent,
                          capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stdout+result.stderr
    assert 'NIC autofill checks passed' in result.stdout


def test_client_workflow_regressions():
    import subprocess
    result=subprocess.run(['node','scripts/test_client_workflow.cjs'],cwd=ROOT.parent.parent,
                          capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stdout+result.stderr
    assert 'Client workflow checks passed' in result.stdout
