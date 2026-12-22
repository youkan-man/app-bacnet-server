"use strict";
// One selected target per browser. Every remote operation reads this same object.
// No per-page address copy, hidden address input, or server-global selection.
const contextState={target:null,targetId:"",hosts:[],epoch:0,switching:false,pendingHostId:null};
function stored(key){try{return localStorage.getItem(key)||"";}catch(_){return "";}}
function remember(key,value){try{localStorage.setItem(key,value);}catch(_){}}
function isServer(){return state.kind==="server";}
function hostingPath(){return "/api/hosting/"+encodeURIComponent(state.hostId||"default");}
function localAddress(){
  if(!state.status)throw new Error("通信状態を取得してください。");
  return state.status.network.address.replace(/\/\d+(?=:|$)/,"").replace(/^0\.0\.0\.0(?=:|$)/,"127.0.0.1");
}
function targetAddress(){
  if(isServer())return localAddress();
  const selected=contextState.target;
  if(!selected)throw new Error("「接続・ネットワーク」で接続先を追加・選択してください。");
  if(state.status.network.transport!==selected.transport)throw new Error("選択した接続先と通信方式が異なります。「接続・ネットワーク」で変更してください。");
  return selected.address;
}
function targetInstance(){
  if(isServer())return state.status.device.instance;
  if(contextState.target?.instance===null || contextState.target?.instance===undefined)throw new Error("先にデバイス探索で対象を選択してください。接続先にDevice IDを保存すると直接参照できます。");
  return contextState.target.instance;
}
function contextBusy(){return !!document.querySelector("[data-busy]")||contextState.switching;}
function renderContext(){
  const server=isServer(),target=contextState.target;
  $("activeHost").value=contextState.pendingHostId||state.hostId;
  $("targetContextLabel").hidden=server;$("hostContextLabel").hidden=!server;
  $("contextName").textContent=server?(state.status?.device.name||"—"):(target?.name||"接続先を選択してください");
  $("contextEndpoint").textContent=server?(state.status?.network.address||"—"):(target?target.address+(target.instance===null?"":" · Device "+target.instance):"接続・ネットワークで設定");
  $("contextTransport").textContent=(server?state.status?.network.transport:target?.transport)?.toUpperCase()||"未選択";
  if(contextState.switching){
    $("contextName").textContent="デバイスを切替中…";$("contextEndpoint").textContent="";
  }
  $("activeHost").disabled=contextBusy();$("activeTarget").disabled=contextBusy();
  if($("hostCreateNetwork"))$("hostCreateNetwork").textContent="通信設定: "+(state.status?.network.transport?.toUpperCase()||"")+" / "+(state.status?.network.address||"")+"（IPポートはデバイスごとに自動割当）";
}
function invalidateTargetData(){
  contextState.epoch++;state.objectGeneration++;state.readGeneration++;state.objects=[];state.devices=[];state.page=0;state.selected=null;
  $("inspector").hidden=true;$("objectLayout").classList.remove("inspecting");renderObjects();renderDevices();
  if(typeof operations!=="undefined"){
    operations.alarms=[];operations.alarmCursor=null;operations.history=null;operations.file=null;operations.plannerUnsupported=true;
    for(const id of ["alarmRows","historyRows"])$(id).replaceChildren();
    for(const id of ["fileResult","plannerResult"])$(id).textContent="未取得";
    for(const id of ["alarmNext","historyNext","fileNext"])$(id).disabled=true;
  }
}
function syncTargets(items){
  const previous=contextState.target;
  if(!contextState.targetId)contextState.targetId=stored("bacnet.target.id");
  contextState.target=items.find(d=>d.id===contextState.targetId)||null;
  if(!contextState.target && items.length===1){contextState.target=items[0];contextState.targetId=items[0].id;}
  if(!contextState.target){contextState.targetId="";}
  $("activeTarget").replaceChildren(node("option",{value:""},"接続先を選択"),...items.map(d=>node("option",{value:d.id},d.name+" · "+d.address)));
  $("activeTarget").value=contextState.targetId;
  remember("bacnet.target.id",contextState.targetId);
  if(previous && JSON.stringify(previous)!==JSON.stringify(contextState.target))invalidateTargetData();
  renderContext();
}
function selectTarget(d){
  if(contextBusy())throw new Error("実行中の操作が完了してから接続先を切り替えてください。");
  saveDrafts();contextState.target=d;contextState.targetId=d?.id||"";
  remember("bacnet.target.id",contextState.targetId);$("activeTarget").value=contextState.targetId;
  invalidateTargetData();resetDraftFields();renderContext();restoreDrafts();
}
$("activeTarget").addEventListener("change",()=>{
  try{selectTarget(networkUI.destinations.find(d=>d.id===$("activeTarget").value)||null);}
  catch(error){$("activeTarget").value=contextState.targetId;notice(error.message,true);}
});
function sameEndpoint(a,b,transport){
  const normalize=value=>String(value).toLowerCase().replace(transport==="ipv6"?/\]:47808$/:/:47808$/,transport==="ipv6"?"]":"");
  return normalize(a)===normalize(b);
}
async function useDiscoveredDevice(address,instance){
  if(contextBusy())throw new Error("実行中の操作を完了してください。");
  const candidates=[contextState.target,...networkUI.destinations].filter(Boolean);
  let destination=candidates.find(d=>d.transport===state.status.network.transport&&sameEndpoint(d.address,address,d.transport)&&(d.instance===instance||d.instance===null));
  if(destination&&destination.instance===null){
    const {id,revision,name,transport,address:originalAddress}=destination;
    destination=await api("/api/connections/"+id,"PUT",{expected_revision:revision,destination:{name,transport,address:originalAddress,instance}});
  }
  if(!destination){destination=await api("/api/connections","POST",{name:"Device "+instance,transport:state.status.network.transport,address,instance});}
  await loadDestinations();selectTarget(destination);
}
async function initializeContext(){
  const health=await api("/health");state.kind=health.role;state.hostId="default";
  document.body.dataset.app=state.kind;
  if(isServer()){
    const result=await api("/api/hosting");contextState.hosts=result.items;
    const id=stored("bacnet.host.id");state.hostId=result.items.some(x=>x.id===id)?id:"default";
    renderHostSelector();
  }
  for(const element of document.querySelectorAll("[data-app]"))if(element!==document.body)element.hidden=element.dataset.app!==state.kind;
  for(const id of ["plannerLoad","plannerSave"])$(id).hidden=!isServer();
}
function renderHostSelector(){
  $("activeHost").replaceChildren(...contextState.hosts.map(h=>node("option",{value:h.id},h.profile.device.name+" · "+h.profile.device.instance)));
  $("activeHost").value=state.hostId;
}
async function selectHost(id){
  if(contextBusy())throw new Error("実行中の操作が完了してからデバイスを切り替えてください。");
  return switchHostContext(id);
}
async function switchHostContext(id){
  if(id===state.hostId){renderContext();return;}
  if(!contextState.hosts.some(h=>h.id===id))throw new Error("対象デバイスを再取得してください。");
  saveDrafts();contextState.switching=true;contextState.pendingHostId=id;controls();
  try{
    // Fetch the entire context before publishing its identity. A failed read leaves
    // the old host, form contents and event stream intact. The override is read-only.
    const [status,profile,events,network]=await Promise.all([
      api("/api/status","GET",undefined,"json",id),api("/api/profile","GET",undefined,"json",id),
      api("/api/events","GET",undefined,"json",id),api("/api/network","GET",undefined,"json",id)
    ]);
    if(state.source){state.source.close();state.source=null;}
    state.hostId=id;remember("bacnet.host.id",id);
    invalidateTargetData();resetDraftFields();state.subscriptions=[];state.profileDirty=false;
    state.status=status;state.profile=profile.profile;state.revision=profile.revision;
    profileText(profile.profile);$("profileRevision").textContent="Revision "+profile.revision;
    fillNetwork(network);state.events=events.items;renderEvents();connectEvents(events.cursor);
    // Never leave an object editor from the previous host armed for the new one.
    hostingUI.pointOriginal=null;hostingUI.editing=null;
    $("pointForm").hidden=true;$("hostEditForm").hidden=true;$("notice").hidden=true;
    restoreDrafts();
    await refreshObjects();
  }finally{
    contextState.switching=false;contextState.pendingHostId=null;
    renderHostSelector();controls();renderContext();
  }
}
$("activeHost").addEventListener("change",()=>selectHost($("activeHost").value).catch(error=>{$("activeHost").value=state.hostId;notice(error.message,true);}));
