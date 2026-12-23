"use strict";
const $ = (id) => document.getElementById(id);
const titles = {hosting:"公開デバイス",connections:"保存した機器",devices:"機器を探す",objects:"オブジェクト",subscriptions:"COV監視",services:"サービス実行",profile:"設定JSON",catalog:"型・サービス一覧",events:"操作履歴",alarms:"アラーム",planner:"スケジュール・日付",history:"トレンドログ",files:"ファイル",certificates:"証明書",backup:"バックアップ",diagnostics:"通信診断",vendor:"独自型の定義","host-new":"デバイスを追加","host-edit":"デバイス設定","point-edit":"オブジェクト設定","object-detail":"オブジェクト詳細","connection-edit":"接続設定","event-detail":"履歴の詳細"};
const state = {kind:null,hostId:"default",draftRevision:null,status:null,profile:null,revision:0,catalog:null,devices:[],objects:[],subscriptions:[],events:[],view:"devices",page:0,selected:null,objectGeneration:0,readGeneration:0,valueRevision:0,profileDirty:false,source:null,initialized:false};
function node(tag, attrs, ...children) {
  const element = document.createElement(tag);
  for (const [key,value] of Object.entries(attrs || {})) {
    if (key === "class") element.className = value;
    else if (key === "text") element.textContent = value;
    else element.setAttribute(key, String(value));
  }
  for (const child of children) element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return element;
}
function textValue(value) {
  if (value === undefined || value === null) return "—";
  if (typeof value === "number" && Number.isFinite(value)) {
    return new Intl.NumberFormat("ja-JP",{maximumSignificantDigits:7,useGrouping:false}).format(value);
  }
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}
function notice(message, error=false) {
  $("noticeText").textContent = message;
  $("notice").classList.toggle("error", error);
  $("notice").hidden = false;
}
function apiMessage(data) {
  if (data.error) return data.error.message + (data.error.outcome === "unknown" ? "（遠隔機器への適用結果は不明です。再送前に値を確認してください。）" : "");
  if (Array.isArray(data.detail)) return data.detail.map((d) => d.loc.join(".") + ": " + d.msg).join(" / ");
  return typeof data.detail === "string" ? data.detail : "要求に失敗しました";
}
async function api(path, method="GET", body, responseType="json", readHost=null, transitionOwner=false) {
  if(transitionOwner && (path!=="/api/connections/apply"||method!=="POST"))throw new Error("Invalid transition owner");
  if(readHost!==null&&method!=="GET")throw new Error("対象指定は読取り専用です。");
  if(typeof contextState!=="undefined"&&contextState.switching&&!transitionOwner&&!['GET','HEAD'].includes(method))throw new Error("デバイス切替中です。完了後に操作してください。");
  const requestHost=state.hostId;
  const requestEpoch=typeof contextState!=="undefined"?contextState.epoch:0;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ((path === "/api/network" && method === "PUT")||path==="/api/connections/apply") ? 120000 : 45000);
  try {
    const options = {method,signal:controller.signal,headers:{"X-Workbench-Request":"1"}};
    if(state.kind==="server")options.headers["X-Workbench-Device"]=readHost??state.hostId;
    if (body !== undefined) {
      options.body = body instanceof Blob ? body : JSON.stringify(body);
      options.headers["Content-Type"] = "application/json";
    }
    const response = await fetch(path, options);
    const raw = await response.text();
    const data = response.ok && responseType === "text" ? raw : JSON.parse(raw);
    if (!response.ok) throw new Error(apiMessage(data));
    if(path.startsWith("/api/")&&!path.startsWith("/api/hosting")&&!path.startsWith("/api/connections")&&typeof contextState!=="undefined"&&(state.hostId!==requestHost||contextState.epoch!==requestEpoch))throw new Error("対象が変更されたため古い応答を破棄しました。");
    return data;
  } catch (error) {
    if (error.name === "AbortError") throw new Error("HTTP要求がタイムアウトしました。書込みの適用結果は機器で確認してください。");
    throw error;
  } finally { clearTimeout(timer); }
}
async function perform(button, label, action) {
  if (button.dataset.busy) return;
  if(contextState.switching){notice("デバイス切替中です。完了後に操作してください。",true);return;}
  const previous = button.textContent;
  button.dataset.busy = "true";
  button.disabled = true;
  button.setAttribute("aria-busy","true");
  button.textContent = label;
  if(state.initialized)renderContext();
  try { return await action(); }
  catch (error) { notice(error.message, true); }
  finally {
    button.textContent = previous;
    delete button.dataset.busy;
    button.removeAttribute("aria-busy");
    button.disabled = false;
    controls();
    renderContext();
    if (document.activeElement === $("main") && !button.disabled) button.focus({preventScroll:true});
  }
}
function controls() {
  if (!state.status) return;
  const running = state.status.phase === "running" && !state.status.reconfiguring;
  const available = running && state.status.transport_ready && !contextState.switching;
  const names = {running:isServer()?"公開中":"通信中",stopped:"停止中",starting:"起動中",stopping:"停止中",error:"起動エラー"};
  $("phase").textContent = contextState.switching ? "切替中" : running && !available ? "通信異常" : names[state.status.phase] || state.status.phase;
  $("phase").className = "badge " + (available ? "ok" : running || state.status.phase === "error" ? "error" : "");
  $("role").textContent = isServer()?"サーバー":"クライアント";
  $("wireMode").textContent=state.status.wire_mode;
  $("localInstance").textContent = state.status.device.instance;
  $("localAddress").textContent = state.status.network.address;
  $("requestCount").textContent = state.status.stats.requests;
  $("failureCount").textContent = state.status.stats.failures;
  $("notificationCount").textContent = state.status.stats.notifications;
  if (!$("runtimeToggle").dataset.busy) $("runtimeToggle").textContent = running ? (isServer()?"公開停止":"通信停止") : (isServer()?"公開開始":"通信開始");
  $("runtimeToggle").disabled = contextState.switching || !!$("runtimeToggle").dataset.busy || ["starting","stopping"].includes(state.status.phase);
  for (const button of document.querySelectorAll("[data-needs-runtime]")) button.disabled = !available || !!button.dataset.busy;
  for (const button of document.querySelectorAll("[data-needs-write]")) button.disabled = !available || !!button.dataset.busy;
  $("plannerSave").disabled=contextState.switching||!!$("plannerSave").dataset.busy;
  $("pointSave").disabled=contextState.switching||!!$("pointSave").dataset.busy;
  $("objectConfigState").textContent="";
  renderContext();
  const link=state.status.network;
  $("discoveryLinkState").textContent=available?transportLabel(link.transport)+" · "+link.address:"通信停止中";
  $("discoverButton").disabled=contextState.switching||!!$("discoverButton").dataset.busy;
  $("profileSave").disabled = contextState.switching || ["starting","stopping"].includes(state.status.phase) || !!$("profileSave").dataset.busy;
  if(typeof renderClientWorkflow==="function")renderClientWorkflow();
}
async function refreshStatus() {
  state.status = await api("/api/status");
  controls();
}
$("noticeClose").addEventListener("click", () => { $("notice").hidden = true; });
function showView(view,push=true,path=null){navigateWorkspace(view,push,path);}
$("navigation").addEventListener("click", (event) => {
  const button = event.target.closest("[data-view]");
  if (button) {event.preventDefault();showView(button.dataset.view);}
});
window.addEventListener("popstate", () => restoreWorkspaceRoute(location.hash.slice(1)).catch(e=>notice(e.message,true)));
// The workspace uses one readable, light enterprise palette, including older sessions.
document.documentElement.dataset.theme="light";
try{localStorage.removeItem("workbench-theme");}catch(_){}
$("runtimeToggle").addEventListener("click", () => perform($("runtimeToggle"),"処理中…",async () => {
  if (state.status.phase === "running") {
    state.status = await api("/api/runtime/stop","POST",{confirm:"STOP"});
  } else state.status = await api("/api/runtime/start","POST",{});
  controls();
  await refreshObjects();
  if(isServer())await refreshHosts();
}));


function renderDevices() {
  $("deviceRows").replaceChildren(...state.devices.map((d) => node("tr",{},
    node("td",{},d.instance),node("td",{},d.address),node("td",{},d.vendor_id),
    node("td",{},d.max_apdu),node("td",{},d.segmentation),
    node("td",{},node("button",{"data-device":d.address,"data-instance":d.instance},typeof clientWorkflow!=="undefined"&&clientWorkflow.pendingTask?"選択して戻る":"オブジェクト")))));
  $("deviceCount").textContent = state.devices.length + "台";
  $("devicesEmpty").hidden = state.devices.length > 0;
}
async function discoverNetwork(){
  const low=$("discoveryLow").value,high=$("discoveryHigh").value;
  if((low==="")!==(high===""))throw new Error("Device IDの下限と上限を両方入力してください。");
  if(low!==""&&Number(low)>Number(high))throw new Error("Device IDの下限は上限以下にしてください。");
  $("discoveryStatus").textContent="Who-Is送信・I-Am受信待ち…";
  state.devices=[];renderDevices();
  try{
    const result=await api("/api/discover","POST",{address:$("discoveryScope").value==="broadcast"?"*":targetAddress(),
      low:low===""?null:Number(low),high:high===""?null:Number(high)});
    state.devices=result.items;renderDevices();
    $("discoveryStatus").textContent=result.items.length+"台からI-Amを受信";
    $("devicesEmpty").textContent=result.items.length?"":"応答した機器がありません。NIC・UDPポート・同一サブネット、別サブネットはBBMD設定を確認してください。";
    await refreshStatus();
  }catch(error){$("discoveryStatus").textContent="探索失敗";throw error;}
}
$("discoverySetup").addEventListener("click",()=>openConnectionEditor(null,true,false,true).catch(e=>notice(e.message,true)));
$("discoveryForm").addEventListener("submit",event=>{
  event.preventDefault();
  const n=state.status.network;
  if(state.status.phase!=="running"||!state.status.transport_ready||($("discoveryScope").value==="broadcast"&&!n.allow_broadcast)){
    openConnectionEditor(null,true,false,true).catch(e=>notice(e.message,true));return;
  }
  perform($("discoverButton"),"探索中…",discoverNetwork);
});
$("deviceRows").addEventListener("click",async(event)=>{
  const button=event.target.closest("[data-device]");if(!button)return;
  try{await useDiscoveredDevice(button.dataset.device,Number(button.dataset.instance));await continueAfterDeviceSelection();}
  catch(error){notice(error.message,true);}
});
function sourceAddress(){return targetAddress();}
async function browseRemote() {
  const generation=++state.objectGeneration;
  const address=targetAddress();
  const instance=targetInstance();
  const result=await api("/api/read","POST",{address,object_id:"device,"+instance,property_id:"object-list"});
  if (generation !== state.objectGeneration) return;
  if (!Array.isArray(result.value)) throw new Error("object-listの応答が配列ではありません。");
  state.objects=result.value.map((id)=>({identifier:String(id),name:"",value:null,units:null}));
  state.page=0;
  renderObjects();
  await loadRemotePage(generation);
}
async function loadRemotePage(generation=state.objectGeneration) {
  if (isServer() || !state.objects.length) return;
  const rows=filteredObjects().slice(state.page*100,state.page*100+100);
  for (let start=0;start<rows.length;start+=32) {
    const batch=rows.slice(start,start+32);
    try {
      const result=await api("/api/read-multiple","POST",{address:targetAddress(),
        references:batch.map((r)=>({object_id:r.identifier,properties:r.identifier.startsWith("device,") || r.identifier.startsWith("network-port,") ? ["object-name"] : ["object-name","present-value","units"]}))});
      if (generation !== state.objectGeneration) return;
      for (const value of result.items) {
        const row=state.objects.find((r)=>r.identifier===value.object_id);
        if (!row || value.error) continue;
        if (value.property_id === "object-name") row.name=value.value;
        if (value.property_id === "present-value") row.value=value.value;
        if (value.property_id === "units") row.units=value.value;
      }
      renderObjects();
    } catch (error) { notice("複数読取り: "+error.message,true); return; }
  }
}
async function refreshObjects(){
  if(isServer()){
    if(state.status?.phase==="running")state.objects=(await api("/api/local-objects")).items;
    else {
      state.objects=(state.profile?.objects||[]).map(p=>({identifier:p.identifier,name:p.name,value:p.properties["present-value"],units:p.properties.units,configured:true}));
      for(const [name,type] of [["schedules","schedule"],["calendars","calendar"],["trends","trend-log"],["files","file"],["alarms","analog-value"]]){
        for(const p of state.profile?.[name]||[])state.objects.push({identifier:type+","+p.instance,name:p.name,value:null,configured:true});
      }
    }
  }
  renderObjects();
}
function filteredObjects() {
  const term=$("objectFilter").value.toLowerCase();
  return state.objects.filter((r)=>(r.identifier+" "+r.name).toLowerCase().includes(term));
}
function renderObjects() {
  const all=filteredObjects();
  state.page=Math.max(0,Math.min(state.page,Math.ceil(all.length/100)-1));
  const rows=all.slice(state.page*100,state.page*100+100);
  $("objectRows").replaceChildren(...rows.map((r)=>node("tr",{"aria-selected":String(state.selected && state.selected.identifier===r.identifier || false)},
    node("td",{},r.identifier),node("td",{},r.name||"—"),node("td",{},textValue(r.value)),node("td",{},textValue(r.units)),
    node("td",{},node("button",{"data-inspect":r.identifier},"詳細"),...(isServer() && state.profile.objects.some(p=>p.identifier===r.identifier)?[node("button",{"data-point-edit":r.identifier},"編集"),node("button",{"data-point-delete":r.identifier,class:"quiet danger"},"削除")]:[])))));
  $("objectCount").textContent=all.length ? (state.page*100+1)+"–"+(state.page*100+rows.length)+" / "+all.length+"件" : "0件";
  $("objectsEmpty").hidden=rows.length>0;
  $("objectPrev").disabled=state.page===0;
  $("objectNext").disabled=(state.page+1)*100>=all.length;
}
$("browseForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  perform($("browseButton"),"取得中…",()=> isServer() ? refreshObjects() : browseRemote());
});
$("objectFilter").addEventListener("input",()=>{state.page=0;renderObjects();});
for (const [id,step] of [["objectPrev",-1],["objectNext",1]]) $(id).addEventListener("click",()=>{
  state.page+=step;renderObjects();loadRemotePage().catch((e)=>notice(e.message,true));
});
function openInspector(row,button,push=true) {
  if(!row)throw new Error("オブジェクトが見つかりません。");
  state.selected={...row,address:sourceAddress(),button};
  state.readGeneration++;state.valueRevision=0;
  $("inspector").hidden=false;
  showView("object-detail",push,"objects/"+encodeURIComponent(row.identifier));
  setWorkspaceTitle(row.name||row.identifier);
  $("selectedName").textContent=row.name||"プロパティ";
  $("selectedObject").textContent=row.identifier;
  $("propertyId").value=row.identifier.startsWith("device,")||row.identifier.startsWith("network-port,")?"object-name":"present-value";
  $("arrayIndex").value="";
  $("writeValue").value=row.value===null||row.value===undefined?"":JSON.stringify(row.value,null,2);
  $("readResult").textContent=row.value===null||row.value===undefined?"未取得":JSON.stringify(row.value,null,2);
  $("relinquish").checked=false;$("writeValue").disabled=false;
  $("priority").value="8";
  $("localValue").value=JSON.stringify(row.value??0);
  $("localPriority").disabled=!row.priority_array;
  renderObjects();
  renderClientWorkflow();$("propertyId").focus({preventScroll:true});

}
function closeInspector() {
  const previous=state.selected && state.selected.identifier;
  state.selected=null;state.readGeneration++;
  $("inspector").hidden=true;renderObjects();showView("objects");
  const button=[...document.querySelectorAll("[data-inspect]")].find((b)=>b.dataset.inspect===previous);
  if (button) button.focus({preventScroll:true});
}
$("objectRows").addEventListener("click",(event)=>{
  const button=event.target.closest("[data-inspect]");
  if (button) openInspector(state.objects.find((r)=>r.identifier===button.dataset.inspect),button);
});
function readRequest() {
  if (!state.selected) throw new Error("オブジェクトを選択してください。");
  return {address:state.selected.address,object_id:state.selected.identifier,
    property_id:$("propertyId").value.trim(),array_index:$("arrayIndex").value===""?null:Number($("arrayIndex").value)};
}
async function readSelected(request=readRequest()) {
  const generation=++state.readGeneration,valueRevision=state.valueRevision;
  const key=JSON.stringify(request);
  const result=await api(isServer()?hostingPath()+"/properties/read":"/api/read","POST",request);
  if (generation!==state.readGeneration||!state.selected||key!==JSON.stringify(readRequest())) return;
  $("readResult").textContent=JSON.stringify(result.value,null,2);
  if (valueRevision===state.valueRevision) $("writeValue").value=JSON.stringify(result.value,null,2);
  if ($("propertyId").value==="present-value") {
    const row=state.objects.find((r)=>r.identifier===state.selected.identifier);
    if (row) {row.value=result.value;renderObjects();}
  }
}
$("readForm").addEventListener("submit",(event)=>{event.preventDefault();perform($("readButton"),"読取中…",readSelected);});
for (const id of ["propertyId","arrayIndex"]) $(id).addEventListener("input",()=>{
  state.readGeneration++;state.valueRevision++;$("readResult").textContent="未取得";$("writeValue").value="";
  $("relinquish").checked=false;$("writeValue").disabled=false;renderClientWorkflow();
});
$("writeValue").addEventListener("input",()=>{state.valueRevision++;});
$("rpmButton").addEventListener("click",()=>perform($("rpmButton"),"読取中…",async()=>{
  const request=readRequest(),generation=++state.readGeneration;
  const result=await api("/api/read-multiple","POST",{address:request.address,references:[{object_id:request.object_id,properties:primaryProperties(request.object_id)}]});
  if (generation===state.readGeneration) $("readResult").textContent=JSON.stringify(result.items,null,2);
}));
for (let p=1;p<=16;p++) {
  const option=node("option",{value:p},String(p)+(p===6?"（予約）":""));
  if (p===6) option.disabled=true;
  $("priority").append(option);
}
$("priority").prepend(node("option",{value:""},"指定なし"));
$("priority").value="8";
$("relinquish").addEventListener("change",()=>{$("writeValue").disabled=$("relinquish").checked;});
$("writeForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  perform($("writeButton"),"送信中…",async()=>{
    const request={...readRequest(),value:$("relinquish").checked?null:JSON.parse($("writeValue").value),
      priority:$("priority").value===""?null:Number($("priority").value),confirm:"WRITE"};
    const result=await api("/api/write","POST",request);
    notice(result.acknowledged?"書込みを受理しました。":"応答を確認してください。");
    if(state.selected&&request.address===state.selected.address&&request.object_id===state.selected.identifier){
      const {value,priority,confirm,...reference}=request;await readSelected(reference);
    }
    await refreshStatus();
  });
});
async function subscribeRequest(request) {
  const result=await api("/api/subscriptions","POST",request);
  notice("COV監視を開始しました: "+result.object_id);
  await refreshSubscriptions();
}
$("watchSelected").addEventListener("click",()=>openObjectTask("subscriptions",state.selected));
$("subscriptionForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  perform($("subscribeButton"),"登録中…",()=>subscribeRequest({
    address:targetAddress(),object_id:$("covObject").value.trim(),
    lifetime:Number($("covLifetime").value),confirmed:$("covConfirmed").checked}));
});
async function refreshSubscriptions() {
  state.subscriptions=(await api("/api/subscriptions")).items;
  const names={active:"監視中",subscribing:"登録中",failed:"失敗",cancelled:"停止"};
  $("subscriptionRows").replaceChildren(...state.subscriptions.map((s)=>node("tr",{},
    node("td",{},node("span",{class:"badge "+(s.status==="active"?"ok":s.status==="failed"?"error":"")},names[s.status]||s.status)),
    node("td",{},s.address),node("td",{},s.object_id),node("td",{},s.error||textValue(s.last_value)),
    node("td",{},s.lifetime===0?"無期限":s.lifetime+"秒（自動更新）"),node("td",{},s.status==="active"?node("button",{"data-cancel":s.id},"監視停止"):"—"))));
  $("subscriptionsEmpty").hidden=state.subscriptions.length>0;
  const selected=$("trendSelection").value;
  $("trendSelection").replaceChildren(...state.subscriptions.map((s)=>node("option",{value:s.id},s.object_id+" / "+s.address)));
  if (state.subscriptions.some((s)=>s.id===selected)) $("trendSelection").value=selected;
  renderTrend();
}
$("subscriptionRows").addEventListener("click",(event)=>{
  const button=event.target.closest("[data-cancel]");
  if (button) perform(button,"停止中…",async()=>{await api("/api/subscriptions/"+button.dataset.cancel,"DELETE");await refreshSubscriptions();});
});
function renderTrend() {
  const id=$("trendSelection").value;
  const points=state.events.filter((e)=>e.kind==="cov.notification"&&e.data.id===id&&e.data.property_id==="present-value"&&typeof e.data.value==="number"&&Number.isFinite(e.data.value)).slice(-100);
  if (!points.length) {
    $("trendLine").setAttribute("points","");$("trendRange").textContent="";
    $("trendStart").textContent="数値通知は未取得です。";$("trendEnd").textContent="";return;
  }
  const values=points.map((p)=>p.data.value),low=Math.min(...values),high=Math.max(...values);
  const first=Date.parse(points[0].time),last=Date.parse(points[points.length-1].time);
  const span=high-low||1;
  $("trendLine").setAttribute("points",points.map((p,i)=>{
    const x=last===first ? (i+1)*1000/(points.length+1) : (Date.parse(p.time)-first)/(last-first)*1000;
    const y=high===low?90:160-(p.data.value-low)/span*140;
    return x.toFixed(2)+","+y.toFixed(2);
  }).join(" "));
  $("trendRange").textContent=low.toFixed(2)+" – "+high.toFixed(2);
  $("trendStart").textContent=new Date(first).toLocaleTimeString();
  $("trendEnd").textContent=new Date(last).toLocaleTimeString();
}
$("trendSelection").addEventListener("change",renderTrend);

function serviceDefinition() { return state.catalog.services.find((s)=>s.name===$("serviceName").value); }
function renderServiceFields() {
  const service=serviceDefinition();
  if (!service) return;
  $("serviceMode").textContent=service.confirmed?"確認付き":"確認なし";
  $("serviceFields").replaceChildren(...service.fields.map((f)=>node("tr",{},node("td",{},f.name),node("td",{},f.datatype))));
}
$("serviceName").addEventListener("change",renderServiceFields);
$("serviceForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  perform($("sendService"),"送信中…",async()=>{
    const service=serviceDefinition();
    const request={address:targetAddress(),service:service.name,parameters:JSON.parse($("serviceParameters").value)};
    if (service.requires_write_arm) {
      request.confirm="SEND";
    }
    const result=await api("/api/services/send","POST",request);
    $("serviceResult").textContent=JSON.stringify(result.result,null,2);await refreshStatus();
  });
});
function profileText(value) { $("profileEditor").value=JSON.stringify(value,null,2);state.profileDirty=false; }
async function loadProfile() {
  const result=await api("/api/profile");state.profile=result.profile;state.revision=result.revision;
  state.draftRevision=null;profileText(result.profile);$("profileRevision").textContent="Revision "+result.revision;
}
$("profileEditor").addEventListener("input",()=>{state.draftRevision??=state.revision;state.profileDirty=true;$("profileRevision").textContent="Revision "+state.revision+" · 未保存";});
$("profileFile").addEventListener("change",async()=>{
  const file=$("profileFile").files[0];if(!file)return;
  try {
    if (file.size>262144) throw new Error("JSONファイルは256 KiB以下にしてください。");
    const value=JSON.parse(await file.text());profileText(value);state.profileDirty=true;
    $("profileRevision").textContent="Revision "+state.revision+" · 未保存";
  } catch(error){notice(error.message,true);}
  $("profileFile").value="";
});
$("profileReload").addEventListener("click",()=>perform($("profileReload"),"取得中…",async()=>{
  forgetDraft("profile");await loadProfile();
}));
$("profileValidate").addEventListener("click",()=>perform($("profileValidate"),"検証中…",async()=>{
  await api("/api/profile/validate","POST",JSON.parse($("profileEditor").value));
  notice("JSONの形式は有効です。");
}));
$("profileSave").addEventListener("click",()=>perform($("profileSave"),"保存中…",async()=>{
  const value=JSON.parse($("profileEditor").value);
  const result=await api("/api/profile","PUT",{profile:value,expected_revision:state.draftRevision??state.revision,confirm:"SAVE"});
  state.revision=result.revision;state.profile=result.profile;state.profileDirty=false;state.draftRevision=null;
  $("profileRevision").textContent="Revision "+result.revision;
  forgetDraft("profile");notice("保存しました。");await refreshStatus();if(isServer())await refreshHosts();
}));
function download(name,document) {
  downloadText(name, JSON.stringify(document,null,2));
}
function downloadText(name, text) {
  const url=URL.createObjectURL(new Blob([text],{type:"application/json"}));
  const a=node("a",{href:url,download:name});documentBodyAppend(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function documentBodyAppend(element){document.body.append(element);}
$("profileExport").addEventListener("click",()=>perform($("profileExport"),"取得中…",async()=>{
  const result=await api("/api/profile");download("bacnet-profile.json",result.profile);
}));
$("vendorForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  try {
    const profile=JSON.parse($("profileEditor").value),id=Number($("vendorId").value),name=$("vendorTypeName").value,property=$("vendorPropertyName").value;
    if(id===999)throw new Error("拡張用には999以外のVendor IDを使用してください。");
    profile.vendors=profile.vendors||[];
    if(profile.vendors.some((v)=>v.vendor_id===id))throw new Error("同じVendor IDが存在します。JSONの既存定義を編集してください。");
    profile.vendors.push({vendor_id:id,properties:[{name:property,identifier:Number($("vendorPropertyId").value),datatype:$("vendorDatatype").value}],
      objects:[{name,identifier:Number($("vendorTypeId").value),base:$("vendorBase").value,properties:[property]}]});
    profile.device.vendor_id=id;
    profileText(profile);state.profileDirty=true;$("profileRevision").textContent="Revision "+state.revision+" · 未保存";
    $("vendorResult").textContent="設定JSONの下書きへ追加しました。";showView("profile");notice("独自型を下書きへ追加しました。");
  }catch(error){notice(error.message,true);}
});
function renderCatalog() {
  if (!state.catalog)return;
  const kind=$("catalogKind").value,term=$("catalogFilter").value.toLowerCase();
  let headings,rows;
  if(kind==="services"){
    headings=["サービス","番号","確認方式","送信スキーマ","受信ハンドラー"];
    rows=state.catalog.services.filter((s)=>s.name.toLowerCase().includes(term)).map((s)=>[s.name,s.code,s.confirmed?"確認付き":"確認なし","あり",s.server_handler?"あり":"なし"]);
  }else if(kind==="objects"){
    headings=["オブジェクト型","番号","実装区分","クラス"];
    rows=state.catalog.objects.filter((s)=>s.name.toLowerCase().includes(term)).map((s)=>[s.name,s.code,s.implementation==="local-behavior"?"ローカル動作実装":"プロパティ定義",s.class]);
  }else{
    headings=["通信方式","状態"];
    rows=state.catalog.transports.filter((s)=>s.name.toLowerCase().includes(term)).map((s)=>[s.name,s.status]);
  }
  $("catalogHead").replaceChildren(node("tr",{},...headings.map((h)=>node("th",{},h))));
  $("catalogRows").replaceChildren(...rows.map((r)=>node("tr",{},...r.map((v)=>node("td",{},v)))));
}
$("catalogKind").addEventListener("change",renderCatalog);$("catalogFilter").addEventListener("input",renderCatalog);
function renderEvents() {
  const term=$("eventFilter").value.toLowerCase();
  const rows=state.events.filter((e)=>(e.kind+" "+JSON.stringify(e.data)).toLowerCase().includes(term)).slice(-200).reverse();
  $("eventRows").replaceChildren(...rows.map((e)=>{
    const raw=JSON.stringify(e.data);
    return node("tr",{},node("td",{},e.id),node("td",{},new Date(e.time).toLocaleString()),
      node("td",{class:e.kind.includes("failed")||e.kind.includes("blocked")?"error-text":""},e.kind),
      node("td",{},node("span",{class:"event-summary"},raw.length>90?raw.slice(0,90)+"…":raw),node("button",{"data-event-id":e.id,class:"row-link"},"詳細")));
  }));
  $("eventsEmpty").hidden=rows.length>0;
}
$("eventFilter").addEventListener("input",renderEvents);
$("eventsExport").addEventListener("click",()=>download("bacnet-events.json",state.events));
function connectEvents(after) {
  if(state.source)state.source.close();
  const source=new EventSource("/api/events/stream?after="+after+(isServer()?"&host_device="+encodeURIComponent(state.hostId):""));state.source=source;
  source.onopen=()=>{if(source!==state.source)return;$("streamStatus").textContent="履歴接続中";$("streamStatus").className="badge ok";};
  source.onerror=()=>{if(source!==state.source)return;$("streamStatus").textContent="履歴を再接続中";$("streamStatus").className="badge warning";};
  source.onmessage=(message)=>{
    if(source!==state.source)return;
    try {
      const event=JSON.parse(message.data);
      if(!state.events.some((e)=>e.id===event.id))state.events.push(event);
      state.events=state.events.slice(-2000);
      if(state.view==="events")renderEvents();
      if(event.kind.startsWith("cov.")&&state.view==="subscriptions")refreshSubscriptions().catch((e)=>notice(e.message,true));
      renderTrend();
    }catch(error){notice("通知データの処理に失敗しました: "+error.message,true);}
  };
}
async function initialize() {
  await initializeContext();
  const [status,profileData,catalogData,eventData]=await Promise.all([api("/api/status"),api("/api/profile"),api("/api/catalog"),api("/api/events")]);
  state.status=status;state.profile=profileData.profile;state.revision=profileData.revision;state.catalog=catalogData;state.events=eventData.items;
  profileText(state.profile);$("profileRevision").textContent="Revision "+state.revision;
  $("stackVersion").textContent=catalogData.stack.name+" "+catalogData.stack.version;
  $("serviceName").replaceChildren(...catalogData.services.map((s)=>node("option",{value:s.name},s.name)));
  $("serviceName").value="ReadPropertyRequest";renderServiceFields();
  const properties=[...new Set(catalogData.objects.flatMap((o)=>o.properties.map((p)=>p.name)))].sort();
  $("propertyNames").replaceChildren(...properties.map((p)=>node("option",{value:p})));
  state.devices=(await api("/api/devices")).items;renderDevices();controls();

  connectEvents(eventData.cursor);
  captureDraftDefaults();
  state.initialized=true;document.body.dataset.ready="true";$("workspace").removeAttribute("data-loading");
  await loadDestinations();
  await restoreWorkspaceRoute(location.hash.slice(1));restoreDrafts();
  document.dispatchEvent(new CustomEvent("workbench-ready"));
}
document.addEventListener("DOMContentLoaded",()=>initialize().catch((error)=>notice("接続できません: "+error.message,true)));
let refreshing=false;
setInterval(async()=>{
  if(!state.initialized||refreshing||document.hidden||contextState.switching)return;
  const epoch=contextState.epoch;
  refreshing=true;
  try {await refreshStatus();if(state.view==="objects"&&isServer())await refreshObjects();if(state.view==="hosting")await refreshHosts();}
  catch(error){if(epoch===contextState.epoch&&!contextState.switching){$("phase").textContent="API接続エラー";$("phase").className="badge error";}}
  finally{refreshing=false;}
},3000);
