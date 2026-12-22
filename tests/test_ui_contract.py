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
    assert not any(tag=="dialog" or attrs.get("role")=="dialog" for tag,attrs in parser.tags)
    source="\n".join(p.read_text() for p in ROOT.glob("*.js"))
    for pattern in [r"\bconfirmOperation\b",r"\bshowModal\b",r"\bconfirm\s*\(",r"\balert\s*\(",r"\bprompt\s*\(",r"beforeunload"]:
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
