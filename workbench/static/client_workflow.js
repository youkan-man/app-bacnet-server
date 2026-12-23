"use strict";
// Entry points express a task; they never issue a write as a navigation side effect.
const clientWorkflow={pendingTask:null,origin:null};
const remoteTaskViews=new Set(["objects","subscriptions","alarms","planner","history","files","services"]);
const remoteTaskButtons=["browseButton","readButton","rpmButton","writeButton","subscribeButton","alarmRead","plannerRead","plannerWrite","historyRead","fileRead","fileWrite","sendService"];
function clientTargetText(){
  const target=contextState.target;
  if(!target)return "対象機器が未選択です";
  const device=target.instance==null?"":"Device "+target.instance;
  return "対象: "+[target.name,device&&device!==target.name?device:"",target.address].filter(Boolean).join(" · ");
}
function renderClientWorkflow(){
  if(!state.status)return;
  const server=isServer(),view=dialogState.view?dialogState.base:state.view,target=contextState.target;
  const remote=remoteTaskViews.has(view),local=["profile","vendor","backup","certificates","diagnostics","events"].includes(view);
  $("clientTaskContext").hidden=server||(!remote&&!local);
  $("clientTaskRecover").hidden=true;$("clientTaskReturn").hidden=true;
  if(!server&&remote){
    const ready=state.status.phase==="running"&&state.status.transport_ready;
    $("clientTaskIdentity").textContent=clientTargetText()+(target&&!ready?" · 通信停止中":"");
    $("clientTaskRecover").hidden=Boolean(target&&ready);
    $("clientTaskRecover").textContent=target?"通信開始":"機器を選ぶ";
    $("clientTaskRecover").disabled=contextState.switching||Boolean($("clientTaskRecover").dataset.busy);
    const origin=clientWorkflow.origin;
    $("clientTaskReturn").hidden=!(origin&&origin.target===contextState.targetId&&origin.task===view);
  }else if(!server&&local){
    $("clientTaskIdentity").textContent=view==="events"?"このクライアントが実行・受信した履歴":view==="certificates"?"このクライアントのBACnet/SC証明書":"このクライアント自身の設定・データ";
  }
  // Configuration-only navigation remains available offline. Only actual remote
  // requests require a known target, a running transport and a free request owner.
  if(!server){
    const unavailable=!target||state.status.phase!=="running"||!state.status.transport_ready||contextState.switching;
    for(const id of remoteTaskButtons)$(id).disabled=unavailable||Boolean($(id).dataset.busy);
    const option=$("discoveryScope").querySelector('[value="selected"]');if(option)option.disabled=!target;
    if(!target&&$("discoveryScope").value==="selected")$("discoveryScope").value="broadcast";
  }
  $("dialogTarget").hidden=!dialogState.view;
  if(dialogState.view){
    const detail=dialogState.view==="object-detail";
    $("dialogTarget").textContent=detail?(server?"このサーバー · "+state.status.device.name:clientTargetText())+" · "+(state.selected?.identifier||""):
      dialogState.view==="connection-edit"?(server?"このサーバーの通信設定":networkUI.localOnly?"このクライアントの通信設定":"機器の登録情報と、このクライアントの通信設定"):
      dialogState.view==="event-detail"?"このアプリの操作記録":"このサーバーの機器・オブジェクト設定";
  }
  $("historyExport").disabled=!operations.history;$("fileExport").disabled=!operations.file;
}
$("clientTaskRecover").addEventListener("click",()=>{
  if(contextState.target){
    perform($("clientTaskRecover"),"開始中…",async()=>{
      state.status=await api("/api/runtime/start","POST",{});
      clientWorkflow.pendingTask=null;controls();
      if(!state.status.transport_ready)notice("通信を開始できませんでした。通信診断で状態を確認してください。",true);
    });return;
  }
  clientWorkflow.pendingTask=state.view;renderDevices();showView("devices");
});
async function continueAfterDeviceSelection(){
  const view=clientWorkflow.pendingTask||"objects";clientWorkflow.pendingTask=null;
  showView(view);renderClientWorkflow();
  if(view==="objects")await perform($("browseButton"),"取得中…",browseRemote);
}
function objectTaskActions(identifier){
  const kind=String(identifier||"").split(",")[0];
  if(kind==="schedule"||kind==="calendar")return [{view:"planner",label:kind==="schedule"?"スケジュールを編集":"日付を編集"}];
  if(kind==="trend-log")return [{view:"history",label:"ログを読む"}];
  if(kind==="file")return [{view:"files",label:"ファイルを開く"}];
  if(kind==="device"||kind==="network-port")return [];
  return [{view:"subscriptions",label:"COV監視を設定"}];
}
function openObjectTask(view,row){
  try{
    if(!row)throw new Error("オブジェクトを選択してください。");
    if(contextBusy())throw new Error("実行中の操作が完了してから開いてください。");
    const identifier=row.identifier,origin={task:view,target:contextState.targetId,identifier,page:state.page,filter:$("objectFilter").value,scroll:window.scrollY};
    // Finish modal drafts before changing form values; no request is sent here.
    if(dialogState.view)closeWorkspaceModal(true);
    showView(view);clientWorkflow.origin=origin;
    if(view==="subscriptions")$("covObject").value=identifier;
    if(view==="planner"){
      const [kind,instance]=identifier.split(",");$("plannerKind").value=kind;$("plannerInstance").value=instance;
      $("plannerKind").dispatchEvent(new Event("change"));
      $("plannerResult").textContent="未取得";operations.plannerUnsupported=true;
    }
    if(view==="history"){$("historyObject").value=identifier;invalidateResult("history");}
    if(view==="files"){$("fileObject").value=identifier;invalidateResult("file");}
    draftState.dirty.add(view);saveDraft(view);renderClientWorkflow();
    $(view==="subscriptions"?"covLifetime":view==="planner"?"plannerRead":view==="history"?"historyRead":"fileRead").focus({preventScroll:true});
  }catch(error){notice(error.message,true);}
}
$("clientTaskReturn").addEventListener("click",()=>{
  const origin=clientWorkflow.origin;if(!origin||origin.target!==contextState.targetId)return;
  showView("objects");$("objectFilter").value=origin.filter;state.page=origin.page;renderObjects();
  window.scrollTo({top:origin.scroll,behavior:"instant"});
  const button=[...$("objectRows").querySelectorAll("[data-inspect]")].find(b=>b.dataset.inspect===origin.identifier);
  (button||$("objectFilter")).focus({preventScroll:true});
});
const resultProvenance={file:0,history:0};
function resultReference(kind){
  return kind==="file"?{address:targetAddress(),object_id:$("fileObject").value.trim(),mode:$("fileMode").value,start:Number($("fileStart").value),count:Number($("fileCount").value)}:
    {address:targetAddress(),object_id:$("historyObject").value.trim(),mode:$("historyMode").value,first:Number($("historyFirst").value),count:Number($("historyCount").value),date:$("historyDate").value};
}
function invalidateResult(kind){
  resultProvenance[kind]++;operations[kind]=null;
  $(kind+"Next").disabled=true;$(kind+"Export").disabled=true;$(kind+"Summary").textContent="未取得";
  if(kind==="file")$("fileResult").textContent="未取得";
  else{$("historyRows").replaceChildren();$("historyEmpty").hidden=false;}
}
function resetResultProvenance(){invalidateResult("file");invalidateResult("history");clientWorkflow.origin=null;}
for(const [kind,ids] of [["file",["fileObject","fileMode","fileStart","fileCount"]],["history",["historyObject","historyMode","historyFirst","historyCount","historyDate"]]]){
  for(const id of ids)for(const event of ["input","change"])$(id).addEventListener(event,()=>invalidateResult(kind));
}

function primaryProperties(identifier){
  const kind=String(identifier).split(",")[0];
  const definition=state.catalog?.objects.find(o=>o.name===kind||String(o.code)===kind);
  const candidates=kind==="device"?["object-name","description","vendor-identifier","model-name"]:
    ["object-name","present-value","status-flags","priority-array"];
  return definition?candidates.filter(name=>definition.properties.some(p=>p.name===name)):candidates;
}
for(const id of ["plannerKind","plannerInstance"]){
  for(const event of ["input","change"])$(id).addEventListener(event,()=>{
    operations.plannerUnsupported=true;$("plannerResult").textContent="対象を変更しました。機器から取得してください。";
  });
}
