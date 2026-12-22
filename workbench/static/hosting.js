"use strict";
const hostingUI={editing:null,pointOriginal:null,nextInstance:100002};
function configuredCount(profile){return 2+["objects","schedules","calendars","trends","files","alarms"].reduce((n,k)=>n+(profile[k]?.length||0),0);}
async function refreshHosts(){
  if(!isServer())return;
  const response=await api("/api/hosting");contextState.hosts=response.items;hostingUI.nextInstance=response.next_instance;
  renderHostSelector();renderHosts();renderContext();
}
function renderHosts(){
  const items=contextState.hosts,term=$("hostFilter").value.toLowerCase();
  $("hostTotal").textContent=items.length;$("hostRunning").textContent=items.filter(x=>x.status.transport_ready).length;
  $("hostPoints").textContent=items.reduce((n,x)=>n+configuredCount(x.profile),0);
  const failures=items.filter(x=>x.status.phase==="error"||(x.status.phase==="running"&&!x.status.transport_ready));
  $("hostProblems").textContent=failures.length?failures.length+"台で通信エラー":"";
  const rows=items.filter(x=>(x.profile.device.name+" "+x.profile.device.instance).toLowerCase().includes(term));
  $("hostCount").textContent=rows.length+"台";
  $("hostRows").replaceChildren(...rows.map(h=>{
    const p=h.profile,status=h.status,running=status.phase==="running";
    const label=status.transport_ready?"公開中":running?"通信異常":status.phase==="error"?"起動エラー":"停止中";
    return node("tr",{"data-host-row":h.id,"aria-selected":String(h.id===state.hostId)},
      node("td",{},node("strong",{},p.device.name),...(status.last_error?[node("div",{class:"error-text"},status.last_error)]:[])),
      node("td",{class:"mono"},p.device.instance),node("td",{},node("span",{class:"badge "+(status.transport_ready?"ok":status.phase==="error"?"error":"")},label)),
      node("td",{class:"mono"},p.network.transport.toUpperCase()+" · "+p.network.address),
      node("td",{},configuredCount(p)),node("td",{},h.start_on_boot?"自動公開":"手動"),
      node("td",{class:"row-actions"},node("button",{"data-host-select":h.id},"管理"),
        node("button",{"data-host-toggle":h.id,class:running?"quiet":"primary"},running?"停止":"公開"),
        node("button",{"data-host-edit":h.id,class:"quiet"},"設定"),
        ...(!h.primary?[node("button",{"data-host-delete":h.id,class:"quiet danger"},"削除")]:[])));
  }));
}
$("hostFilter").addEventListener("input",renderHosts);
$("hostReload").addEventListener("click",()=>perform($("hostReload"),"取得中…",refreshHosts));
function openNewHost(push=true){
  $("hostCreateForm").hidden=false;$("hostCreateInstance").value=hostingUI.nextInstance;
  showView("host-new",push,"hosting/new");
  keyValues($("hostTemplateSummary"),[["通信方式",transportLabel(state.status.network.transport)],["接続元",state.status.network.address]]);
  $("hostCreateName").focus({preventScroll:true});
}
$("hostNew").addEventListener("click",()=>openNewHost());
$("hostCreateClose").addEventListener("click",()=>showView("hosting"));
$("hostCreateForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("hostCreateSubmit"),"作成中…",async()=>{
    const h=await api("/api/hosting","POST",{name:$("hostCreateName").value.trim(),instance:Number($("hostCreateInstance").value),template_id:state.hostId,start_on_boot:$("hostCreateAuto").checked});
    $("hostCreateForm").hidden=true;$("hostCreateName").value="";
    await refreshHosts();showView("hosting");notice(h.profile.device.name+" を作成しました。");
  });
});
function editHost(h,push=true){
  hostingUI.editing=h;$("hostEditForm").hidden=false;$("hostEditTitle").textContent=h.profile.device.name+" の設定";
  $("hostEditName").value=h.profile.device.name;$("hostEditInstance").value=h.profile.device.instance;
  $("hostEditDescription").value=h.profile.device.description;$("hostEditAccept").checked=h.profile.device.accept_network_writes;
  $("hostEditAuto").checked=h.start_on_boot;$("hostEditSave").disabled=h.status.phase==="running";
  $("hostEditState").textContent=h.status.phase==="running"?"公開停止後にデバイス構成を保存できます。":"Revision "+h.revision;
  showView("host-edit",push,"hosting/"+h.id+"/edit");$("pageTitle").textContent=h.profile.device.name+"の設定";$("hostEditName").focus({preventScroll:true});
}
$("hostEditClose").addEventListener("click",()=>{$("hostEditForm").hidden=true;hostingUI.editing=null;showView("hosting");});
$("hostEditForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("hostEditSave"),"保存中…",async()=>{
    const h=hostingUI.editing;if(!h)throw new Error("デバイスを選択してください。");
    const p=structuredClone(h.profile);Object.assign(p.device,{name:$("hostEditName").value.trim(),instance:Number($("hostEditInstance").value),description:$("hostEditDescription").value,accept_network_writes:$("hostEditAccept").checked});
    await api("/api/hosting/"+h.id,"PUT",{profile:p,expected_revision:h.revision,start_on_boot:$("hostEditAuto").checked});
    $("hostEditForm").hidden=true;hostingUI.editing=null;await refreshHosts();
    if(h.id===state.hostId){await loadProfile();await refreshStatus();}
    showView("hosting");notice("保存しました。");
  });
});
$("hostRows").addEventListener("click",async event=>{
  const select=event.target.closest("[data-host-select]"),toggle=event.target.closest("[data-host-toggle]"),edit=event.target.closest("[data-host-edit]"),del=event.target.closest("[data-host-delete]");
  const key=select?.dataset.hostSelect||toggle?.dataset.hostToggle||edit?.dataset.hostEdit||del?.dataset.hostDelete;
  const h=contextState.hosts.find(h=>h.id===key);if(!h)return;
  if(select){try{await selectHost(key);showView("objects");}catch(error){notice(error.message,true);}}
  if(edit)editHost(h);
  if(toggle)perform(toggle,h.status.phase==="running"?"停止中…":"公開中…",async()=>{
    await api("/api/hosting/"+key+(h.status.phase==="running"?"/stop":"/start"),"POST",{});
    await refreshHosts();if(key===state.hostId){await refreshStatus();await refreshObjects();}
  });
  if(del)perform(del,"削除中…",async()=>{
    // Fully switch away before removal, preserving each host's drafts and scope.
    if(key===state.hostId)await switchHostContext("default");
    await api("/api/hosting/"+key+"?expected_revision="+h.revision,"DELETE");await refreshHosts();
    notice("一覧から削除しました。データは保管されています。");
  });
});
function pointKindDefaults(){
  const kind=$("pointType").value,binary=kind.startsWith("binary"),multi=kind.startsWith("multi");
  $("pointValue").value=binary?'"inactive"':multi?"1":"0";
  $("pointUnits").disabled=binary||multi;$("pointUnits").value="no-units";
  $("pointCommandable").checked=kind.includes("output");
  $("pointExtra").value=JSON.stringify(multi?{"number-of-states":3,"state-text":["Off","Low","High"]}:kind.startsWith("analog")?{"cov-increment":0.1}:{});
}
function newPoint(push=true){
  hostingUI.pointOriginal=null;$("pointForm").hidden=false;$("pointFormTitle").textContent="オブジェクトを追加";
  $("pointType").value="analog-value";$("pointName").value="";
  const used=new Set(state.profile.objects.filter(p=>p.identifier.startsWith("analog-value,")).map(p=>Number(p.identifier.split(",")[1])));
  let instance=1;while(used.has(instance))instance++;$("pointInstance").value=instance;
  pointKindDefaults();showView("point-edit",push,"objects/new");$("pageTitle").textContent="オブジェクトを追加";$("pointName").focus({preventScroll:true});
}
function editPoint(identifier,push=true){
  const point=state.profile.objects.find(p=>p.identifier===identifier);if(!point)return;
  hostingUI.pointOriginal=identifier;$("pointForm").hidden=false;$("pointFormTitle").textContent="オブジェクトを編集";
  const [kind,instance]=identifier.split(",");
  if(![...$("pointType").options].some(o=>o.value===kind))$("pointType").append(node("option",{value:kind},kind));
  $("pointType").value=kind;$("pointInstance").value=instance;$("pointName").value=point.name;
  $("pointValue").value=JSON.stringify(point.properties["present-value"]??0);$("pointCommandable").checked=point.commandable;
  $("pointUnits").value=point.properties.units||"no-units";$("pointUnits").disabled=!kind.startsWith("analog");
  const extra={...point.properties};for(const key of ["present-value","relinquish-default","units"])delete extra[key];
  $("pointExtra").value=JSON.stringify(extra,null,2);showView("point-edit",push,"objects/"+encodeURIComponent(identifier)+"/edit");$("pageTitle").textContent=point.name+"の設定";$("pointName").focus({preventScroll:true});
}
$("pointType").addEventListener("change",pointKindDefaults);
$("pointNew").addEventListener("click",()=>newPoint());$("pointClose").addEventListener("click",()=>{$("pointForm").hidden=true;showView("objects");});
$("pointForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("pointSave"),"保存中…",async()=>{
    const properties=JSON.parse($("pointExtra").value);properties["present-value"]=JSON.parse($("pointValue").value);
    if(!$("pointUnits").disabled)properties.units=$("pointUnits").value;
    if($("pointCommandable").checked)properties["relinquish-default"]=properties["present-value"];
    const point={identifier:$("pointType").value+","+$("pointInstance").value,name:$("pointName").value.trim(),commandable:$("pointCommandable").checked,properties};
    await api(hostingPath()+"/objects","PUT",{expected_revision:state.revision,point,original_identifier:hostingUI.pointOriginal});
    await loadProfile();await refreshObjects();await refreshHosts();$("pointForm").hidden=true;
    showView("objects");notice(point.name+" を保存しました。");
  });
});
$("objectRows").addEventListener("click",event=>{
  const edit=event.target.closest("[data-point-edit]"),del=event.target.closest("[data-point-delete]");
  if(edit)editPoint(edit.dataset.pointEdit);
  if(del)perform(del,"削除中…",async()=>{
    await api(hostingPath()+"/objects/"+encodeURIComponent(del.dataset.pointDelete)+"?expected_revision="+state.revision,"DELETE");
    await loadProfile();await refreshObjects();await refreshHosts();
  });
});
$("localValueForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("localValueSave"),"更新中…",async()=>{
    if(!state.selected)throw new Error("オブジェクトを選択してください。");
    const result=await api(hostingPath()+"/value","PUT",{object_id:state.selected.identifier,value:JSON.parse($("localValue").value),priority:$("localPriority").disabled?null:Number($("localPriority").value)});
    $("readResult").textContent=JSON.stringify(result.value,null,2);await refreshObjects();notice("現在値を更新しました。");
  });
});
document.addEventListener("workbench-ready",()=>{if(isServer())refreshHosts().catch(error=>notice(error.message,true));});
