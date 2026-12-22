"use strict";
// HTTP bind, local BACnet interface and remote destination have independent owners.
const networkUI={document:null,revision:0,interfaces:[],destinations:[],editing:null,dirty:false};
function splitList(value){return value.split(",").map(x=>x.trim()).filter(Boolean);}
function networkKind(){
  const kind=$("networkTransport").value;
  $("ipNetworkFields").hidden=!(kind==="ipv4"||kind==="ipv6");
  $("scNetworkFields").hidden=kind!=="sc";$("serialNetworkFields").hidden=kind!=="mstp";
  $("networkMode").disabled=kind!=="ipv4";
  $("networkBBMD").disabled=kind!=="ipv4";$("networkPeers").disabled=kind!=="ipv4";$("networkTTL").disabled=kind!=="ipv4";
  $("networkInterface").disabled=!(kind==="ipv4"||kind==="ipv6");
  $("bindLabel").textContent=kind==="sc"?"自局VMAC（0x + 12桁）":kind==="mstp"?"自局MAC（0–127）":kind==="ipv6"?"ローカル [IPv6]:UDPポート":"ローカル IPv4/プレフィックス:UDPポート";
  $("networkInterface").replaceChildren(node("option",{value:"manual"},"手入力"),
    ...networkUI.interfaces.filter(x=>x.family===kind).map(x=>node("option",{value:x.name+"|"+x.address},
      x.name+" — "+x.address+"/"+x.prefix+(x.loopback?" (loopback)":""))));
}
function fillNetwork(data){
  networkUI.document=data.network;networkUI.revision=data.revision;networkUI.interfaces=data.interfaces;
  $("httpBind").textContent=data.http.host+":"+data.http.port;$("httpOrigin").textContent=location.origin;
  $("networkRevision").textContent="Revision "+data.revision;
  const n=data.network;$("networkTransport").value=n.transport;networkKind();
  $("networkAddress").value=n.address;$("networkNumber").value=n.network_number;
  $("networkTimeout").value=n.timeout_seconds;$("networkBroadcast").checked=n.allow_broadcast;
  $("networkMode").value=n.mode;$("networkBBMD").value=n.bbmd_address||"";
  $("networkTTL").value=n.foreign_ttl;$("networkPeers").value=n.bbmd_peers.join(", ");
  $("networkRestrict").checked=n.allowed_networks.length>0;$("networkCIDRs").value=n.allowed_networks.join(", ");
  $("networkCIDRs").disabled=!$("networkRestrict").checked;
  $("networkStart").checked=data.status.phase==="running";
  const sc=n.secure_connect||{};
  $("networkHub").value=sc.primary_hub||"";$("networkFailover").value=sc.failover_hub||"";$("networkUUID").value=sc.device_uuid||"";
  const m=n.mstp||{};
  $("networkSerial").value=m.device||"/dev/bacnet-mstp";$("networkBaud").value=m.baud||38400;
  $("networkMaster").value=m.max_master??127;$("networkFrames").value=m.max_info_frames??1;
  networkUI.dirty=false;
}
async function loadNetwork(force=false){
  const data=await api("/api/network");
  $("httpBind").textContent=data.http.host+":"+data.http.port;$("httpOrigin").textContent=location.origin;
  if(force||!networkUI.dirty)fillNetwork(data);
  await loadDestinations();
}
$("networkForm").addEventListener("input",()=>{networkUI.dirty=true;});
$("networkTransport").addEventListener("change",()=>{
  networkKind();networkUI.dirty=true;
  const kind=$("networkTransport").value;
  $("networkAddress").value=kind==="ipv4"?"0.0.0.0:47808":kind==="ipv6"?"[::1]:47808":kind==="mstp"?"1":"0x020000000001";
  $("networkMode").value="normal";$("networkRestrict").checked=false;$("networkCIDRs").value="";$("networkCIDRs").disabled=true;
  if(kind==="sc"&&!$("networkUUID").value && crypto.randomUUID)$("networkUUID").value=crypto.randomUUID();
});
$("networkInterface").addEventListener("change",()=>{
  const value=$("networkInterface").value;if(value==="manual")return;
  const item=networkUI.interfaces.find(x=>x.name+"|"+x.address===value);
  if(!item)return;
  const current=$("networkAddress").value,port=(current.match(/:(\d+)$/)||[])[1]||"47808";
  $("networkAddress").value=item.family==="ipv6"?"["+item.address+"]:"+port:item.address+"/"+item.prefix+":"+port;
  networkUI.dirty=true;
});
$("networkRestrict").addEventListener("change",()=>{$("networkCIDRs").disabled=!$("networkRestrict").checked;});
$("networkReload").addEventListener("click",()=>perform($("networkReload"),"取得中…",async()=>{
  if(networkUI.dirty&&!await confirmOperation("通信設定の編集を破棄","保存済みの通信設定を再取得します。","再取得"))return;
  await loadNetwork(true);
}));
$("networkForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("networkApply"),"再接続中…",async()=>{
    if(!networkUI.document)throw new Error("通信設定を再取得してください。");
    const n=structuredClone(networkUI.document),kind=$("networkTransport").value;
    Object.assign(n,{transport:kind,address:$("networkAddress").value.trim(),network_number:Number($("networkNumber").value),
      timeout_seconds:Number($("networkTimeout").value),allow_broadcast:$("networkBroadcast").checked,
      allowed_networks:$("networkRestrict").checked?splitList($("networkCIDRs").value):[],
      mode:kind==="ipv4"?$("networkMode").value:"normal",
      bbmd_address:kind==="ipv4"?$("networkBBMD").value.trim()||null:null,
      bbmd_peers:kind==="ipv4"?splitList($("networkPeers").value):[],foreign_ttl:Number($("networkTTL").value)});
    if($("networkRestrict").checked&&!n.allowed_networks.length)throw new Error("CIDR制限を使う場合は許可CIDRを入力してください。");
    n.secure_connect=kind==="sc"?{...(n.secure_connect||{}),primary_hub:$("networkHub").value.trim(),
      failover_hub:$("networkFailover").value.trim()||null,device_uuid:$("networkUUID").value.trim()}:null;
    n.mstp=kind==="mstp"?{device:$("networkSerial").value.trim(),baud:Number($("networkBaud").value),
      max_master:Number($("networkMaster").value),max_info_frames:Number($("networkFrames").value)}:null;
    if(kind==="ipv6"&&$("networkInterface").value!=="manual")n.ipv6_interface=$("networkInterface").value.split("|")[0];
    if(!await confirmOperation("BACnet通信設定を適用",{
      "Web公開先":"変更しません","方式":kind,"ローカル接続":n.address,
      "通信":"BACnetだけを停止・再接続します。現在のCOV監視は終了し、書込みはロックされます。",
      "失敗時":"保存済み設定に戻し、元の通信が動いていた場合は再接続します。"},"適用"))return;
    try{
      const result=await api("/api/network","PUT",{network:n,expected_revision:networkUI.revision,start:$("networkStart").checked,confirm:"APPLY NETWORK"});
      state.status=result.status;state.devices=[];state.objects=[];state.objectGeneration++;state.readGeneration++;state.selected=null;
      $("inspector").hidden=true;$("objectLayout").classList.remove("inspecting");renderDevices();renderObjects();controls();
      if(!state.profileDirty)await loadProfile();
      await loadNetwork(true);
      notice("BACnet通信設定を適用しました。Web公開先は変更していません。");
    }catch(error){await refreshStatus();throw error;}
  });
});
async function loadDestinations(){
  networkUI.destinations=(await api("/api/connections")).items;
  $("destinationRows").replaceChildren(...networkUI.destinations.map(d=>node("tr",{},
    node("td",{},d.name),node("td",{},d.transport),node("td",{},d.address),node("td",{},d.instance??"—"),
    node("td",{},node("button",{"data-use-destination":d.id},"使用"),
      node("button",{"data-edit-destination":d.id},"編集"),node("button",{"data-delete-destination":d.id},"削除")))));
  $("destinationsEmpty").hidden=networkUI.destinations.length>0;
}
function clearDestination(){
  networkUI.editing=null;$("destinationName").value="";$("destinationAddress").value="";$("destinationInstance").value="";
  $("destinationSave").textContent="接続先を保存";
}
$("destinationNew").addEventListener("click",clearDestination);
$("destinationReload").addEventListener("click",()=>perform($("destinationReload"),"取得中…",loadDestinations));
$("destinationForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("destinationSave"),"保存中…",async()=>{
    const d={name:$("destinationName").value.trim(),transport:$("destinationTransport").value,
      address:$("destinationAddress").value.trim(),instance:$("destinationInstance").value===""?null:Number($("destinationInstance").value)};
    const old=networkUI.editing;
    if(old)await api("/api/connections/"+old.id,"PUT",{expected_revision:old.revision,destination:d});
    else await api("/api/connections","POST",d);
    clearDestination();await loadDestinations();notice("接続先を保存しました。通信は停止していません。");
  });
});
function useDestination(d){
  if(document.querySelector("[data-busy]"))throw new Error("実行中の操作が終わってから接続先を切り替えてください。");
  if(state.status.network.transport!==d.transport)throw new Error("通信方式が異なります。先にBACnet側の通信設定を適用してください。");
  for(const id of ["discoveryAddress","browseAddress","covAddress","serviceAddress","alarmAddress","plannerAddress","historyAddress","fileAddress"]){
    if($(id))$(id).value=d.address;
  }
  if(d.instance!==null)$("browseInstance").value=d.instance;
  $("objectSource").value="remote";state.objects=[];state.devices=[];state.objectGeneration++;state.readGeneration++;
  state.selected=null;$("inspector").hidden=true;$("objectLayout").classList.remove("inspecting");
  renderObjects();renderDevices();$("browseAddress").disabled=false;$("browseInstance").disabled=false;
  if(typeof operations!=="undefined"){
    operations.alarms=[];operations.alarmCursor=null;operations.history=null;operations.file=null;operations.plannerUnsupported=true;
    for(const id of ["alarmRows","historyRows"])if($(id))$(id).replaceChildren();
  }
  notice("接続先を "+d.name+"（"+d.address+"）へ切り替えました。既存のCOV監視は元の接続先で継続します。");
}
$("destinationRows").addEventListener("click",event=>{
  const use=event.target.closest("[data-use-destination]"),edit=event.target.closest("[data-edit-destination]"),del=event.target.closest("[data-delete-destination]");
  const id=use?.dataset.useDestination||edit?.dataset.editDestination||del?.dataset.deleteDestination;
  const d=networkUI.destinations.find(x=>x.id===id);if(!d)return;
  if(use){try{useDestination(d);}catch(error){notice(error.message,true);}}
  if(edit){
    networkUI.editing=d;$("destinationName").value=d.name;$("destinationTransport").value=d.transport;
    $("destinationAddress").value=d.address;$("destinationInstance").value=d.instance??"";$("destinationSave").textContent="接続先を更新";
  }
  if(del)perform(del,"削除中…",async()=>{
    if(!await confirmOperation("保存した接続先を削除",d.name+" / "+d.address,"削除"))return;
    await api("/api/connections/"+d.id+"?expected_revision="+d.revision,"DELETE");await loadDestinations();
    if(networkUI.editing?.id===d.id)clearDestination();
  });
});
document.addEventListener("workbench-ready",()=>{loadNetwork().catch(e=>notice(e.message,true));});
window.addEventListener("beforeunload",event=>{if(networkUI.dirty){event.preventDefault();event.returnValue="";}});
