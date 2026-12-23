"use strict";
// A saved connection is one unit: remote identity + local BACnet transport.
const networkUI={document:null,revision:0,interfaces:[],destinations:[],editing:null,copySource:null,localOnly:false,editorGeneration:0,dirty:false,loaded:false};
function splitList(value){return value.split(",").map(x=>x.trim()).filter(Boolean);}
function toggleFields(id,visible){const box=$(id);box.hidden=!visible;for(const field of box.querySelectorAll('input,select'))field.disabled=!visible;}

function networkPort(address=$("networkAddress").value){
  const value=address.trim(),match=value.startsWith("[")?value.match(/\]:(.*)$/):value.match(/:([^:]*)$/);
  if(match)return match[1];
  // A saved IP with no port uses BACnet's default, even in the client role.
  if(value.startsWith("[")||/^\d+\.\d+\.\d+\.\d+(?:\/\d+)?$/.test(value))return "47808";
  return "47808";
}

function syncNetworkInputs(){
  const kind=$("networkTransport").value,address=$("networkAddress").value.trim();
  if(kind!=="ipv4"&&kind!=="ipv6")return;
  const match=kind==="ipv6"?address.match(/^\[([^\]]*)\](?::(.*))?$/):address.match(/^([^/:]*)(?:\/([^:]*))?(?::(.*))?$/);
  $("networkHost").value=match?match[1]:address;
  $("networkPrefix").value=kind==="ipv4"&&match?match[2]??"":"";
  if(address)$("networkUDPPort").value=networkPort(address);
  else if(!$("networkUDPPort").value)$("networkUDPPort").value="47808";
}
function matchEditedNetworkInterface(){
  const item=networkUI.interfaces.find(x=>x.family===$("networkTransport").value&&x.name+"|"+x.address===$("networkInterface").value);
  if(!item)return;
  const address=$("networkAddress").value.trim(),prefix=(address.match(/\/([^:]*)/)||[])[1];
  if(networkAddressHost(address)!==item.address.toLowerCase()||
    (item.family==="ipv4"&&prefix!==undefined&&prefix!==String(item.prefix)))$("networkInterface").value="manual";
}
function updateNetworkAddress(){
  const kind=$("networkTransport").value,host=$("networkHost").value.trim(),prefix=$("networkPrefix").value,port=$("networkUDPPort").value;
  if(kind!=="ipv4"&&kind!=="ipv6")return;
  $("networkAddress").value=kind==="ipv6"?"["+host.replace(/^\[([^\]]+)\]$/,"$1")+"]:"+port:host+(prefix!==""?"/"+prefix:"")+":"+port;
  matchEditedNetworkInterface();markNetworkDirty();
}
async function refreshNetworkInterfaces(){
  const generation=networkUI.editorGeneration,data=await api("/api/network");
  if(generation!==networkUI.editorGeneration||state.view!=="connection-edit")return;
  const previous=$("networkInterface").value,address=$("networkAddress").value,kind=$("networkTransport").value;
  const oldItem=networkUI.interfaces.find(x=>x.family===kind&&x.name+"|"+x.address===previous);
  networkUI.interfaces=data.interfaces||[];networkKind();
  if(previous!=="manual"&&(kind==="ipv4"||kind==="ipv6")){
    const current=networkUI.interfaces.find(x=>x.family===kind&&x.name+"|"+x.address===previous),available=Boolean(current);
    if(!available||(kind==="ipv4"&&address.includes("/")&&oldItem?.prefix!==current.prefix))applyNetworkInterface(previous);
    if(address!==$("networkAddress").value){markNetworkDirty();draftState.dirty.add("connection-edit");saveDraft("connection-edit");}
    if(!available){notice("選択中のNIC/IPが見つかりません。接続元を選び直してください。",true);return;}
  }
  // Inventory refresh must not adopt a newer revision or replace any draft fields.
  notice("NIC一覧を更新しました。");
}
function copyConnectionName(name){
  const names=new Set(networkUI.destinations.map(d=>d.name));
  for(let i=1;;i++){
    const suffix=i===1?" のコピー":" のコピー "+i,candidate=name.slice(0,128-suffix.length)+suffix;
    if(!names.has(candidate))return candidate;
  }
}
function readDestinationForm(network){
  const address=$("destinationAddress").value.trim();
  return {name:$("destinationName").value.trim()||address.slice(0,128),address,transport:network.transport,
    instance:$("destinationInstance").value===""?null:Number($("destinationInstance").value)};
}

function networkAddressHost(address,kind=$("networkTransport").value){
  return kind==="ipv6"?((address.match(/^\[([^\]]+)\]/)||[])[1]||"").split("%")[0].toLowerCase():address.split(/[/:]/)[0];
}
function networkInterfaceAddress(item,port){
  return item.family==="ipv6"?"["+item.address+"]:"+port:item.address+"/"+item.prefix+":"+port;
}
function applyNetworkInterface(key=$("networkInterface").value,preserveMatching=false){
  if(key==="manual")return false;
  const item=networkUI.interfaces.find(x=>x.family===$("networkTransport").value&&x.name+"|"+x.address===key);
  if(!item){$("networkInterface").value="manual";$("networkAddress").value="";syncNetworkInputs();return false;}
  $("networkInterface").value=key;
  const address=$("networkAddress").value,prefix=(address.match(/\/(\d+)/)||[])[1];
  if(!preserveMatching||networkAddressHost(address)!==item.address.toLowerCase()||
    (item.family==="ipv4"&&prefix!==undefined&&Number(prefix)!==item.prefix)){
    $("networkAddress").value=networkInterfaceAddress(item,address?networkPort():$("networkUDPPort").value||networkPort());
  }
  syncNetworkInputs();
  return true;
}
function matchNetworkInterface(name=null){
  const kind=$("networkTransport").value,address=$("networkAddress").value,host=networkAddressHost(address,kind);
  const prefix=kind==="ipv4"?(address.match(/\/(\d+)/)||[])[1]:null;
  const item=networkUI.interfaces.find(x=>x.family===kind&&x.address.toLowerCase()===host&&
    (!name||x.name===name)&&(prefix==null||Number(prefix)===x.prefix));
  $("networkInterface").value=item?item.name+"|"+item.address:"manual";
}
function chooseNetworkInterface(name=null){
  const items=networkUI.interfaces.filter(x=>x.family===$("networkTransport").value);
  const item=items.find(x=>x.name===name)||items.find(x=>!x.loopback)||items[0];
  if(!item){$("networkInterface").value="manual";$("networkAddress").value="";syncNetworkInputs();return false;}
  return applyNetworkInterface(item.name+"|"+item.address);
}
function markNetworkDirty(){
  networkUI.dirty=true;$("networkRevision").textContent="未保存 · r"+networkUI.revision;
}

function networkKind(){
  const kind=$("networkTransport").value,ip=kind==="ipv4"||kind==="ipv6",mode=$("networkMode").value;
  toggleFields("ipNetworkFields",ip);toggleFields("scNetworkFields",kind==="sc");toggleFields("serialNetworkFields",kind==="mstp");
  toggleFields("localTestField",kind==="ipv4"&&!isServer()&&networkUI.localOnly);
  toggleFields("interfaceField",ip);toggleFields("networkModeField",kind==="ipv4");
  toggleFields("networkHostField",ip);toggleFields("networkPrefixField",kind==="ipv4");toggleFields("networkUDPPortField",ip);toggleFields("networkAddressField",!ip);
  $("networkAddress").required=!ip;$("networkHost").required=ip;$("networkUDPPort").required=ip;
  $("networkHostLabel").textContent=kind==="ipv6"?"接続元IPv6":"接続元IPv4";
  $("networkInterfaceRefresh").disabled=!ip||Boolean($("networkInterfaceRefresh").dataset.busy);
  toggleFields("networkBBMDField",kind==="ipv4"&&mode==="foreign");toggleFields("networkTTLField",kind==="ipv4"&&mode==="foreign");
  toggleFields("networkPeersField",kind==="ipv4"&&mode==="bbmd");
  toggleFields("networkCIDRsField",ip&&$("networkRestrict").checked);
  $("networkRestrict").disabled=!ip;
  $("peerAddressLabel").textContent=kind==="mstp"?"接続先MAC（0–254）":kind==="sc"?"接続先VMAC":kind==="ipv6"?"接続先 IPv6 / DNS名":"接続先 IPv4 / DNS名";
  $("bindLabel").textContent=kind==="sc"?"自局VMAC":kind==="mstp"?"自局MAC（0–127）":kind==="ipv6"?"接続元 [IPv6]:ポート":"接続元 IPv4/プレフィックス:ポート";
  const previous=$("networkInterface").value;
  $("networkInterface").replaceChildren(node("option",{value:"manual"},"アドレスを指定"),
    ...networkUI.interfaces.filter(x=>x.family===kind).map(x=>node("option",{value:x.name+"|"+x.address},x.name+" · "+x.address+"/"+x.prefix)));
  if([...$("networkInterface").options].some(o=>o.value===previous))$("networkInterface").value=previous;
}
function fillNetwork(data){
  networkUI.document=data.network;networkUI.revision=data.revision;networkUI.interfaces=data.interfaces||networkUI.interfaces;
  if(data.http){$("httpBind").textContent=data.http.host+":"+data.http.port;$("httpOrigin").textContent=location.origin;}
  $("networkRevision").textContent="保存済み · r"+data.revision;
  const n=data.network;$("networkTransport").value=n.transport;$("networkMode").value=n.mode;
  $("networkAddress").value=n.address;$("networkNumber").value=n.network_number;$("networkTimeout").value=n.timeout_seconds;
  $("networkBroadcast").checked=n.allow_broadcast;$("networkBBMD").value=n.bbmd_address||"";$("networkTTL").value=n.foreign_ttl;
  $("networkPeers").value=n.bbmd_peers.join(", ");$("networkRestrict").checked=n.allowed_networks.length>0;$("networkCIDRs").value=n.allowed_networks.join(", ");
  const sc=n.secure_connect||{};$("networkHub").value=sc.primary_hub||"";$("networkFailover").value=sc.failover_hub||"";$("networkUUID").value=sc.device_uuid||"";
  const m=n.mstp||{};$("networkSerial").value=m.device||"/dev/bacnet-mstp";$("networkBaud").value=m.baud||38400;$("networkMaster").value=m.max_master??127;$("networkFrames").value=m.max_info_frames??1;
  $("networkInterface").value="manual";networkKind();
  matchNetworkInterface(n.transport==="ipv6"?n.ipv6_interface:null);syncNetworkInputs();networkUI.dirty=false;
}
async function loadNetwork(force=false){
  const data=await api("/api/network");
  if(force||(!networkUI.dirty&&state.view!=="connection-edit"))fillNetwork(data);
  networkUI.loaded=true;
  await loadDestinations();
  return data;
}
function readNetworkForm(){
  if(!networkUI.document)throw new Error("接続設定を再取得してください。");
  const n=structuredClone(networkUI.document),kind=$("networkTransport").value;
  Object.assign(n,{transport:kind,address:$("networkAddress").value.trim(),network_number:Number($("networkNumber").value),
    timeout_seconds:Number($("networkTimeout").value),allow_broadcast:$("networkBroadcast").checked,
    allowed_networks:$("networkRestrict").checked&&!$("networkRestrict").disabled?splitList($("networkCIDRs").value):[],
    mode:kind==="ipv4"?$("networkMode").value:"normal",bbmd_address:kind==="ipv4"&&$("networkMode").value==="foreign"?$("networkBBMD").value.trim()||null:null,
    bbmd_peers:kind==="ipv4"&&$("networkMode").value==="bbmd"?splitList($("networkPeers").value):[],foreign_ttl:Number($("networkTTL").value||60)});
  if($("networkRestrict").checked&&!$("networkRestrict").disabled&&!n.allowed_networks.length)throw new Error("許可CIDRを指定してください。");
  n.secure_connect=kind==="sc"?{...(n.secure_connect||{}),primary_hub:$("networkHub").value.trim(),failover_hub:$("networkFailover").value.trim()||null,device_uuid:$("networkUUID").value.trim()}:null;
  n.mstp=kind==="mstp"?{device:$("networkSerial").value.trim(),baud:Number($("networkBaud").value),max_master:Number($("networkMaster").value),max_info_frames:Number($("networkFrames").value)}:null;
  if(kind==="ipv6"&&$("networkInterface").value!=="manual")n.ipv6_interface=$("networkInterface").value.split("|")[0];
  return n;
}
async function openConnectionEditor(id=null,push=true,copy=false,localOnly=false){
  networkUI.editorGeneration++;saveDrafts();
  const data=await api("/api/network");
  const old=id?networkUI.destinations.find(d=>d.id===id):null;
  if(id&&!old)throw new Error("接続が削除されています。一覧を更新してください。");
  if(copy&&isServer())throw new Error("接続の複製はクライアントで使用できます。");
  networkUI.editing=copy?null:old;networkUI.copySource=copy?id:null;networkUI.localOnly=localOnly;
  // The old draft is already persisted. Do not let navigation save these newly
  // loaded fields over it before restoreDrafts rehydrates the selected connection.
  draftState.dirty.delete("connection-edit");
  fillNetwork({...data,network:old?.network||data.network});
  $("destinationName").value=copy?copyConnectionName(old.name):old?.name||"";$("destinationAddress").value=old?.address||"";$("destinationInstance").value=old?.instance??"";
  toggleFields("remoteConnectionFields",!isServer()&&!localOnly);
  $("networkApply").textContent=isServer()?"保存して公開":localOnly?"適用して探索":"保存して接続";
  if(localOnly)$("networkBroadcast").checked=true;
  networkUI.dirty=false;
  if(!old&&["0.0.0.0","::"].includes(networkAddressHost($("networkAddress").value))&&chooseNetworkInterface())markNetworkDirty();
  showView("connection-edit",push,(isServer()||localOnly)?"connections/local":id?"connections/"+id+(copy?"/copy":"/edit"):"connections/new");
  setWorkspaceTitle((isServer()||localOnly)?"通信設定":copy?"接続を複製":old?old.name+"の接続設定":"機器を手動登録");
  restoreDrafts();
  if(copy){markNetworkDirty();draftState.dirty.add("connection-edit");saveDraft("connection-edit");$("destinationName").focus({preventScroll:true});$("destinationName").select();}
}
$("networkForm").addEventListener("input",markNetworkDirty);
$("networkForm").addEventListener("change",markNetworkDirty);
$("localTest").addEventListener("click",()=>{
  $("networkMode").value="normal";
  $("networkAddress").value="127.0.0.1/32:47809";
  $("networkBroadcast").checked=true;
  networkKind();
  $("networkAddress").dispatchEvent(new Event("input",{bubbles:true}));
});
$("networkTransport").addEventListener("change",()=>{
  const kind=$("networkTransport").value,port=networkPort(),name=$("networkInterface").value.split("|")[0];
  $("networkAddress").value=kind==="ipv4"?"0.0.0.0:"+port:kind==="ipv6"?"[::]:"+port:kind==="mstp"?"2":"0x020000000001";
  $("networkMode").value="normal";$("networkRestrict").checked=false;$("networkCIDRs").value="";
  if(kind==="sc"&&!$("networkUUID").value&&crypto.randomUUID)$("networkUUID").value=crypto.randomUUID();networkKind();
  if(kind==="ipv4"||kind==="ipv6")chooseNetworkInterface(name);markNetworkDirty();
});
$("networkMode").addEventListener("change",networkKind);$("networkRestrict").addEventListener("change",networkKind);
$("networkInterface").addEventListener("change",()=>{applyNetworkInterface();markNetworkDirty();});
$("networkAddress").addEventListener("input",()=>{matchEditedNetworkInterface();syncNetworkInputs();});
for(const id of ["networkHost","networkPrefix","networkUDPPort"])$(id).addEventListener("input",updateNetworkAddress);
$("networkInterfaceRefresh").addEventListener("click",()=>perform($("networkInterfaceRefresh"),"取得中…",refreshNetworkInterfaces));
$("networkReload").addEventListener("click",()=>perform($("networkReload"),"取得中…",()=>{forgetDraft("connection-edit");return openConnectionEditor(networkUI.editing?.id||networkUI.copySource||null,false,Boolean(networkUI.copySource),networkUI.localOnly);}));
$("networkForm").addEventListener("submit",event=>{
  event.preventDefault();perform($("networkApply"),"接続中…",async()=>{
    const network=readNetworkForm(),scan=networkUI.localOnly&&!isServer();
    if(scan){
      if(!network.allow_broadcast)throw new Error("探索するにはブロードキャストを有効にしてください。");
      const localTest=network.mode==="normal"&&network.address.startsWith("127.")&&networkPort(network.address)!=="47808";
      if(network.transport==="ipv4"&&network.mode!=="foreign"&&!localTest&&(!network.address.includes("/")||Number((network.address.match(/\/(\d+)/)||[])[1])>30))throw new Error("探索に使うNICを選択し、プレフィックスを指定してください。");
    }
    try{
      let result;
      if(isServer()||networkUI.localOnly)result=await api("/api/network","PUT",{network,expected_revision:networkUI.revision,start:true,confirm:"APPLY NETWORK"});
      else{
        const destination=readDestinationForm(network);
        result=await api("/api/connections/apply","POST",{network,destination,expected_revision:networkUI.revision,connection_id:networkUI.editing?.id||null,expected_connection_revision:networkUI.editing?.revision||null});
        contextState.targetId=result.connection.id;contextState.target=result.connection;remember("bacnet.target.id",result.connection.id);
      }
      if(scan){contextState.target=null;contextState.targetId="";remember("bacnet.target.id","");}
      state.status=result.status;invalidateTargetData();forgetDraft("connection-edit");await loadProfile();await loadNetwork(true);controls();
      if(isServer()){await refreshHosts();notice("保存して公開しました。");}
      else if(scan){
        showView("devices");$("discoveryScope").value="broadcast";
        await perform($("discoverButton"),"探索中…",discoverNetwork);
      }else{showView("connections");notice("保存して接続しました。");}
    }catch(error){await refreshStatus();throw error;}
  });
});
async function loadDestinations(){networkUI.destinations=(await api("/api/connections")).items;renderDestinations();if(!isServer())syncTargets(networkUI.destinations);}
function renderDestinations(){
  const term=$("connectionFilter").value.toLowerCase(),items=networkUI.destinations.filter(d=>(d.name+" "+d.address).toLowerCase().includes(term));
  $("destinationRows").replaceChildren(...items.map(d=>node("tr",{},
    node("td",{},node("button",{class:"row-link","data-edit-destination":d.id},d.name)),node("td",{},transportLabel(d.transport)),
    node("td",{class:"mono"},d.network?.address||state.status.network.address),node("td",{class:"mono"},d.address),node("td",{},d.instance??"—"),
    node("td",{class:"row-actions"},node("button",{"data-use-destination":d.id,class:"quiet"},contextState.targetId===d.id?"使用中":"使用"),node("button",{"data-copy-destination":d.id,class:"quiet"},"複製"),node("button",{"data-delete-destination":d.id,class:"quiet danger"},"削除")))));
  $("connectionCount").textContent=items.length+"件";$("destinationsEmpty").hidden=items.length>0;
}
$("connectionFilter").addEventListener("input",renderDestinations);
$("destinationNew").addEventListener("click",()=>openConnectionEditor().catch(e=>notice(e.message,true)));
$("destinationReload").addEventListener("click",()=>perform($("destinationReload"),"取得中…",loadDestinations));
async function activateTarget(d){
  if(contextBusy())throw new Error("実行中の操作が完了してから切り替えてください。");
  if(!d){selectTarget(null);return;}
  saveDrafts();
  if(d.network){
    const previous=contextState.targetId;contextState.switching=true;renderContext();
    try{
      const current=await api("/api/network");
      // This explicit connection action may replace the local link, never an
      // unrelated page submission. The remote target is committed only on success.
      const result=await apiConnectionApply(d,current.revision);
      state.status=result.status;networkUI.document=result.network;networkUI.revision=result.revision;
      d=result.connection;await loadProfile();
    }catch(e){$("activeTarget").value=previous;throw e;}
    finally{contextState.switching=false;controls();}
    await loadDestinations();
  }else if(d.transport!==state.status.network.transport){await openConnectionEditor(d.id);return;}
  selectTarget(d);renderDestinations();
}
async function apiConnectionApply(d,revision){
  // api's context guard blocks all competing mutations; this one narrowly scoped
  // call is the sole transition owner. It still captures the old context epoch.
  return api("/api/connections/apply","POST",{network:d.network,expected_revision:revision,connection_id:d.id,expected_connection_revision:d.revision,
    destination:{name:d.name,transport:d.transport,address:d.address,instance:d.instance}},"json",null,true);
}
function useDestination(d){return activateTarget(d);}
$("destinationRows").addEventListener("click",event=>{
  const edit=event.target.closest("[data-edit-destination]"),use=event.target.closest("[data-use-destination]"),copy=event.target.closest("[data-copy-destination]"),del=event.target.closest("[data-delete-destination]");
  const id=edit?.dataset.editDestination||use?.dataset.useDestination||copy?.dataset.copyDestination||del?.dataset.deleteDestination,d=networkUI.destinations.find(x=>x.id===id);if(!d)return;
  if(edit)openConnectionEditor(id).catch(e=>notice(e.message,true));
  if(copy)openConnectionEditor(id,true,true).catch(e=>notice(e.message,true));
  if(use)useDestination(d).catch(e=>notice(e.message,true));
  if(del)perform(del,"削除中…",async()=>{await api("/api/connections/"+id+"?expected_revision="+d.revision,"DELETE");await loadDestinations();notice("接続を削除しました。");});
});
document.addEventListener("workbench-ready",()=>{loadNetwork().catch(e=>notice(e.message,true));});
