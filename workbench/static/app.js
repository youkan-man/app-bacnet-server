"use strict";
const $ = (id) => document.getElementById(id);
const titles = {devices:"デバイス",objects:"オブジェクト",subscriptions:"COV監視",services:"サービス実行",profile:"プロファイル",catalog:"機能カタログ",events:"操作・通知履歴",alarms:"アラーム",planner:"スケジュール",history:"トレンドログ",files:"ファイル",security:"証明書・保全"};
const state = {status:null,profile:null,revision:0,catalog:null,devices:[],objects:[],subscriptions:[],events:[],view:"devices",page:0,selected:null,objectGeneration:0,readGeneration:0,valueRevision:0,profileDirty:false,source:null,initialized:false};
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
async function api(path, method="GET", body, responseType="json") {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45000);
  try {
    const options = {method,signal:controller.signal,headers:{"X-Workbench-Request":"1"}};
    if (body !== undefined) {
      options.body = body instanceof Blob ? body : JSON.stringify(body);
      options.headers["Content-Type"] = "application/json";
    }
    const response = await fetch(path, options);
    const raw = await response.text();
    const data = response.ok && responseType === "text" ? raw : JSON.parse(raw);
    if (response.status===401 && path!=="/api/auth/login") requireLogin();
    if (!response.ok) throw new Error(apiMessage(data));
    return data;
  } catch (error) {
    if (error.name === "AbortError") throw new Error("HTTP要求がタイムアウトしました。書込みの適用結果は機器で確認してください。");
    throw error;
  } finally { clearTimeout(timer); }
}
async function perform(button, label, action) {
  if (button.dataset.busy) return;
  const previous = button.textContent;
  button.dataset.busy = "true";
  button.disabled = true;
  button.setAttribute("aria-busy","true");
  button.textContent = label;
  try { return await action(); }
  catch (error) { notice(error.message, true); }
  finally {
    button.textContent = previous;
    delete button.dataset.busy;
    button.removeAttribute("aria-busy");
    button.disabled = false;
    controls();
    if (document.activeElement === $("main") && !button.disabled) button.focus({preventScroll:true});
  }
}
function controls() {
  if (!state.status) return;
  const running = state.status.phase === "running";
  const canOperate=state.identity && state.identity.role!=="viewer";
  const names = {running:"通信中",stopped:"停止中",starting:"起動中",stopping:"停止中",error:"起動エラー"};
  $("phase").textContent = names[state.status.phase] || state.status.phase;
  $("phase").className = "badge " + (running ? "ok" : state.status.phase === "error" ? "error" : "");
  $("role").textContent = state.status.role.toUpperCase();
  $("wireMode").textContent=state.status.wire_mode;
  $("localInstance").textContent = state.status.device.instance;
  $("localAddress").textContent = state.status.network.address;
  $("requestCount").textContent = state.status.stats.requests;
  $("failureCount").textContent = state.status.stats.failures;
  $("notificationCount").textContent = state.status.stats.notifications;
  if (!$("runtimeToggle").dataset.busy) $("runtimeToggle").textContent = running ? "通信を停止" : "通信を開始";
  $("runtimeToggle").disabled = !!$("runtimeToggle").dataset.busy || ["starting","stopping"].includes(state.status.phase);
  if (!$("armToggle").dataset.busy) $("armToggle").textContent = state.status.write_armed ? "書込をロック（" + state.status.arm_seconds_remaining + "秒）" : "書込ロック解除";
  $("armToggle").classList.toggle("danger", state.status.write_armed);
  $("armToggle").disabled = !running || !!$("armToggle").dataset.busy;
  for (const button of document.querySelectorAll("[data-needs-runtime]")) button.disabled = !running || !!button.dataset.busy;
  for (const button of document.querySelectorAll("[data-needs-write]")) button.disabled = !canOperate || !running || !state.status.write_armed || !!button.dataset.busy;
  $("runtimeToggle").disabled ||= !canOperate;
  $("armToggle").disabled ||= !canOperate;
  for (const control of document.querySelectorAll("[data-role=admin]")) control.hidden=state.identity?.role!=="admin";
  for (const id of ["profileEditor","profileFile","profileValidate","profileSave","vendorForm"]) $(id).inert=state.identity?.role!=="admin";
  $("plannerSave").disabled=running;
  $("profileSave").disabled = state.identity?.role!=="admin" || running || ["starting","stopping"].includes(state.status.phase) || !!$("profileSave").dataset.busy;
}
async function refreshStatus() {
  state.status = await api("/api/status");
  controls();
}
function confirmOperation(title, details, action="実行") {
  return new Promise((resolve) => {
    const dialog = $("confirmDialog");
    if (dialog.open) { resolve(false); return; }
    const previous = document.activeElement;
    $("confirmTitle").textContent = title;
    $("confirmSummary").textContent = typeof details === "string" ? details : JSON.stringify(details, null, 2);
    $("confirmCheck").checked = false;
    $("confirmAccept").disabled = true;
    $("confirmAccept").textContent = action;
    dialog.returnValue = "cancel";
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "accept");
      if (previous && previous.isConnected && !previous.disabled) previous.focus({preventScroll:true});
      else $("main").focus({preventScroll:true});
    }, {once:true});
    dialog.showModal();
  });
}
$("confirmCheck").addEventListener("change", () => { $("confirmAccept").disabled = !$("confirmCheck").checked; });
$("noticeClose").addEventListener("click", () => { $("notice").hidden = true; });
function showView(view, push=true) {
  if (!titles[view]) return;
  state.view = view;
  $("pageTitle").textContent = titles[view];
  for (const key of Object.keys(titles)) $("view-" + key).hidden = key !== view;
  for (const button of document.querySelectorAll("[data-view]")) {
    if (button.dataset.view === view) button.setAttribute("aria-current","page");
    else button.removeAttribute("aria-current");
  }
  if (push) history.pushState({view}, "", "#" + view);
  if (view === "objects") refreshObjects().catch((e) => notice(e.message,true));
  if (view === "subscriptions") refreshSubscriptions().catch((e) => notice(e.message,true));
  if (view === "events") renderEvents();
  if (view === "catalog") renderCatalog();
}
$("navigation").addEventListener("click", (event) => {
  const button = event.target.closest("[data-view]");
  if (button) showView(button.dataset.view);
});
window.addEventListener("popstate", () => showView(location.hash.slice(1) || "devices", false));
function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("themeToggle").textContent = theme === "dark" ? "ライト表示へ" : "ダーク表示へ";
  try { localStorage.setItem("workbench-theme", theme); } catch (_) {}
}
try { setTheme(localStorage.getItem("workbench-theme") || "dark"); } catch (_) { setTheme("dark"); }
$("themeToggle").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
$("runtimeToggle").addEventListener("click", () => perform($("runtimeToggle"),"処理中…",async () => {
  if (state.status.phase === "running") {
    if (!await confirmOperation("BACnet通信を停止", "実行中のCOV監視も停止します。","停止")) return;
    state.status = await api("/api/runtime/stop","POST",{confirm:"STOP"});
  } else state.status = await api("/api/runtime/start","POST",{});
  controls();
  await refreshObjects();
}));
$("armToggle").addEventListener("click", () => perform($("armToggle"),"処理中…",async () => {
  if (state.status.write_armed) state.status = await api("/api/write-arm","DELETE");
  else {
    if (!await confirmOperation("遠隔機器への書込みを有効化", "この操作画面からの書込みを600秒間許可します。機器の運転状態に影響する可能性があります。","書込を有効化")) return;
    state.status = await api("/api/write-arm","POST",{confirm:"ENABLE WRITES",seconds:600});
  }
  controls();
}));

function renderDevices() {
  $("deviceRows").replaceChildren(...state.devices.map((d) => node("tr",{},
    node("td",{},d.instance),node("td",{},d.address),node("td",{},d.vendor_id),
    node("td",{},d.max_apdu),node("td",{},d.segmentation),
    node("td",{},node("button",{"data-device":d.address,"data-instance":d.instance},"参照")))));
  $("deviceCount").textContent = state.devices.length + "台";
  $("devicesEmpty").hidden = state.devices.length > 0;
}
$("discoveryForm").addEventListener("submit", (event) => {
  event.preventDefault();
  perform($("discoverButton"),"探索中…",async () => {
    const low=$("discoveryLow").value,high=$("discoveryHigh").value;
    const result=await api("/api/discover","POST",{address:$("discoveryAddress").value.trim(),
      low:low === "" ? null : Number(low),high:high === "" ? null : Number(high)});
    state.devices=(await api("/api/devices")).items;
    renderDevices();
    notice(result.items.length + "台からI-Amを受信しました。");
    await refreshStatus();
  });
});
$("deviceRows").addEventListener("click", (event) => {
  const button=event.target.closest("[data-device]");
  if (!button) return;
  $("objectSource").value="remote";
  $("browseAddress").value=button.dataset.device;
  $("browseInstance").value=button.dataset.instance;
  state.objects=[];state.page=0;
  showView("objects");
  perform($("browseButton"),"取得中…",browseRemote);
});
function sourceAddress() {
  return $("objectSource").value === "local" ? state.status.network.address.replace(/\/\d+(?=:|$)/,"") : $("browseAddress").value.trim();
}
async function browseRemote() {
  const generation=++state.objectGeneration;
  const address=$("browseAddress").value.trim();
  const instance=Number($("browseInstance").value);
  const result=await api("/api/read","POST",{address,object_id:"device,"+instance,property_id:"object-list"});
  if (generation !== state.objectGeneration) return;
  if (!Array.isArray(result.value)) throw new Error("object-listの応答が配列ではありません。");
  state.objects=result.value.map((id)=>({identifier:String(id),name:"",value:null,units:null}));
  state.page=0;
  renderObjects();
  await loadRemotePage(generation);
}
async function loadRemotePage(generation=state.objectGeneration) {
  if ($("objectSource").value !== "remote" || !state.objects.length) return;
  const rows=filteredObjects().slice(state.page*100,state.page*100+100);
  for (let start=0;start<rows.length;start+=32) {
    const batch=rows.slice(start,start+32);
    try {
      const result=await api("/api/read-multiple","POST",{address:$("browseAddress").value.trim(),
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
async function refreshObjects() {
  const local=$("objectSource").value==="local";
  $("browseAddress").disabled=local;
  $("browseInstance").disabled=local;
  if (local) {
    state.objects=state.status && state.status.phase==="running" ? (await api("/api/local-objects")).items : [];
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
    node("td",{},node("button",{"data-inspect":r.identifier},"参照")))));
  $("objectCount").textContent=all.length ? (state.page*100+1)+"–"+(state.page*100+rows.length)+" / "+all.length+"件" : "0件";
  $("objectsEmpty").hidden=rows.length>0;
  $("objectPrev").disabled=state.page===0;
  $("objectNext").disabled=(state.page+1)*100>=all.length;
}
$("browseForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  perform($("browseButton"),"取得中…",()=> $("objectSource").value==="local" ? refreshObjects() : browseRemote());
});
$("objectSource").addEventListener("change",()=>{
  state.objectGeneration++;state.objects=[];state.page=0;closeInspector();refreshObjects().catch((e)=>notice(e.message,true));
});
$("objectFilter").addEventListener("input",()=>{state.page=0;renderObjects();});
for (const [id,step] of [["objectPrev",-1],["objectNext",1]]) $(id).addEventListener("click",()=>{
  state.page+=step;renderObjects();loadRemotePage().catch((e)=>notice(e.message,true));
});
function openInspector(row,button) {
  state.selected={...row,address:sourceAddress(),button};
  state.readGeneration++;state.valueRevision=0;
  $("inspector").hidden=false;
  $("objectLayout").classList.add("inspecting");
  $("selectedName").textContent=row.name||"プロパティ";
  $("selectedObject").textContent=row.identifier;
  $("propertyId").value=row.identifier.startsWith("device,")||row.identifier.startsWith("network-port,")?"object-name":"present-value";
  $("arrayIndex").value="";
  $("writeValue").value=row.value===null||row.value===undefined?"23.0":JSON.stringify(row.value,null,2);
  $("readResult").textContent=row.value===null||row.value===undefined?"未取得":JSON.stringify(row.value,null,2);
  $("relinquish").checked=false;$("writeValue").disabled=false;
  $("priority").value="8";
  renderObjects();
  $("propertyId").focus({preventScroll:true});
  if (window.innerWidth<1200) $("inspector").scrollIntoView({block:"start",behavior:"auto"});
}
function closeInspector() {
  const previous=state.selected && state.selected.identifier;
  state.selected=null;state.readGeneration++;
  $("inspector").hidden=true;$("objectLayout").classList.remove("inspecting");renderObjects();
  const button=[...document.querySelectorAll("[data-inspect]")].find((b)=>b.dataset.inspect===previous);
  if (button) button.focus({preventScroll:true});
}
$("inspectorClose").addEventListener("click",closeInspector);
$("objectRows").addEventListener("click",(event)=>{
  const button=event.target.closest("[data-inspect]");
  if (button) openInspector(state.objects.find((r)=>r.identifier===button.dataset.inspect),button);
});
function readRequest() {
  if (!state.selected) throw new Error("オブジェクトを選択してください。");
  return {address:state.selected.address,object_id:state.selected.identifier,
    property_id:$("propertyId").value.trim(),array_index:$("arrayIndex").value===""?null:Number($("arrayIndex").value)};
}
async function readSelected() {
  const generation=++state.readGeneration,valueRevision=state.valueRevision;
  const result=await api("/api/read","POST",readRequest());
  if (generation!==state.readGeneration) return;
  $("readResult").textContent=JSON.stringify(result.value,null,2);
  if (valueRevision===state.valueRevision) $("writeValue").value=JSON.stringify(result.value,null,2);
  if ($("propertyId").value==="present-value") {
    const row=state.objects.find((r)=>r.identifier===state.selected.identifier);
    if (row) {row.value=result.value;renderObjects();}
  }
}
$("readForm").addEventListener("submit",(event)=>{event.preventDefault();perform($("readButton"),"読取中…",readSelected);});
for (const id of ["propertyId","arrayIndex"]) $(id).addEventListener("input",()=>{state.readGeneration++;});
$("writeValue").addEventListener("input",()=>{state.valueRevision++;});
$("rpmButton").addEventListener("click",()=>perform($("rpmButton"),"読取中…",async()=>{
  const request=readRequest(),generation=++state.readGeneration;
  const result=await api("/api/read-multiple","POST",{address:request.address,references:[{object_id:request.object_id,properties:["object-name","present-value","status-flags","priority-array"]}]});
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
  perform($("writeButton"),"確認中…",async()=>{
    const request={...readRequest(),value:$("relinquish").checked?null:JSON.parse($("writeValue").value),
      priority:$("priority").value===""?null:Number($("priority").value),confirm:"WRITE"};
    if (!await confirmOperation("BACnet WriteProperty",request,"書込み")) return;
    const result=await api("/api/write","POST",request);
    notice(result.acknowledged?"機器からSimpleACKを受信しました。":"書込み応答を確認してください。");
    await readSelected();await refreshStatus();
  });
});
async function subscribeRequest(request) {
  const result=await api("/api/subscriptions","POST",request);
  notice("COV監視を開始しました: "+result.object_id);
  await refreshSubscriptions();
}
$("watchSelected").addEventListener("click",()=>perform($("watchSelected"),"登録中…",async()=>{
  const request=readRequest();
  await subscribeRequest({address:request.address,object_id:request.object_id,lifetime:120,confirmed:true});
}));
$("subscriptionForm").addEventListener("submit",(event)=>{
  event.preventDefault();
  perform($("subscribeButton"),"登録中…",()=>subscribeRequest({
    address:$("covAddress").value.trim(),object_id:$("covObject").value.trim(),
    lifetime:Number($("covLifetime").value),confirmed:$("covConfirmed").checked}));
});
async function refreshSubscriptions() {
  state.subscriptions=(await api("/api/subscriptions")).items;
  const names={active:"監視中",subscribing:"登録中",failed:"失敗",cancelled:"停止"};
  $("subscriptionRows").replaceChildren(...state.subscriptions.map((s)=>node("tr",{},
    node("td",{},node("span",{class:"badge "+(s.status==="active"?"ok":s.status==="failed"?"error":"")},names[s.status]||s.status)),
    node("td",{},s.address),node("td",{},s.object_id),node("td",{},s.error||textValue(s.last_value)),
    node("td",{},s.lifetime+"秒"),node("td",{},s.status==="active"?node("button",{"data-cancel":s.id},"監視停止"):"—"))));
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
    const request={address:$("serviceAddress").value.trim(),service:service.name,parameters:JSON.parse($("serviceParameters").value)};
    if (service.requires_write_arm) {
      if (!state.status.write_armed) throw new Error("書込ロックを解除してから実行してください。");
      if (!await confirmOperation(service.name,request,"送信")) return;
      request.confirm="SEND";
    }
    const result=await api("/api/services/send","POST",request);
    $("serviceResult").textContent=JSON.stringify(result.result,null,2);await refreshStatus();
  });
});
function profileText(value) { $("profileEditor").value=JSON.stringify(value,null,2);state.profileDirty=false; }
async function loadProfile() {
  const result=await api("/api/profile");state.profile=result.profile;state.revision=result.revision;
  profileText(result.profile);$("profileRevision").textContent="Revision "+result.revision;
}
$("profileEditor").addEventListener("input",()=>{state.profileDirty=true;$("profileRevision").textContent="Revision "+state.revision+" · 未保存";});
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
  if (state.profileDirty&&!await confirmOperation("未保存の編集内容を破棄","保存済みプロファイルを再取得します。","再取得")) return;
  await loadProfile();
}));
$("profileValidate").addEventListener("click",()=>perform($("profileValidate"),"検証中…",async()=>{
  await api("/api/profile/validate","POST",JSON.parse($("profileEditor").value));
  notice("入力形式は有効です。通信開始時に接続設定とオブジェクト型を検証します。");
}));
$("profileSave").addEventListener("click",()=>perform($("profileSave"),"保存中…",async()=>{
  const value=JSON.parse($("profileEditor").value);
  const result=await api("/api/profile","PUT",{profile:value,expected_revision:state.revision,confirm:"SAVE"});
  state.revision=result.revision;state.profile=result.profile;state.profileDirty=false;
  $("profileRevision").textContent="Revision "+result.revision;
  notice("プロファイルを保存しました。");await refreshStatus();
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
    notice("Vendor定義を編集内容に追加しました。オブジェクトのidentifierには型名とinstanceを指定してください。");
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
      node("td",{},node("details",{},node("summary",{},raw.length>110?raw.slice(0,110)+"…":raw),node("pre",{},JSON.stringify(e.data,null,2)))));
  }));
  $("eventsEmpty").hidden=rows.length>0;
}
$("eventFilter").addEventListener("input",renderEvents);
$("eventsExport").addEventListener("click",()=>download("bacnet-events.json",state.events));
function connectEvents(after) {
  if(state.source)state.source.close();
  const source=new EventSource("/api/events/stream?after="+after);state.source=source;
  source.onopen=()=>{$("streamStatus").textContent="履歴接続中";$("streamStatus").className="badge ok";};
  source.onerror=()=>{$("streamStatus").textContent="履歴を再接続中";$("streamStatus").className="badge warning";};
  source.onmessage=(message)=>{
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
function requireLogin() {
  state.initialized=false;
  if(state.source)state.source.close();
  document.body.removeAttribute("data-ready");
  $("workspace").hidden=true;$("loginScreen").hidden=false;
  $("loginPassword").value="";
}
async function initialize() {
  state.identity=await api("/api/auth/me");
  if(!state.identity.authenticated){requireLogin();return;}
  $("workspace").hidden=false;$("loginScreen").hidden=true;
  $("identityLabel").textContent=state.identity.user+" / "+state.identity.role;
  $("logoutButton").hidden=!state.identity.enabled;
  const [status,profileData,catalogData,eventData]=await Promise.all([api("/api/status"),api("/api/profile"),api("/api/catalog"),api("/api/events")]);
  state.status=status;state.profile=profileData.profile;state.revision=profileData.revision;state.catalog=catalogData;state.events=eventData.items;
  profileText(state.profile);$("profileRevision").textContent="Revision "+state.revision;
  $("stackVersion").textContent=catalogData.stack.name+" "+catalogData.stack.version;
  $("serviceName").replaceChildren(...catalogData.services.map((s)=>node("option",{value:s.name},s.name)));
  $("serviceName").value="ReadPropertyRequest";renderServiceFields();
  const properties=[...new Set(catalogData.objects.flatMap((o)=>o.properties.map((p)=>p.name)))].sort();
  $("propertyNames").replaceChildren(...properties.map((p)=>node("option",{value:p})));
  $("objectSource").value=status.role==="server"?"local":"remote";
  if(status.role==="client")$("objectSource").querySelector('option[value="local"]').disabled=true;
  state.devices=(await api("/api/devices")).items;renderDevices();controls();
  showView(titles[location.hash.slice(1)]?location.hash.slice(1):status.role==="server"?"objects":"devices",false);
  connectEvents(eventData.cursor);
  state.initialized=true;document.body.dataset.ready="true";
  document.dispatchEvent(new CustomEvent("workbench-ready"));
}
$("loginForm").addEventListener("submit",async(event)=>{
  event.preventDefault();$("loginButton").disabled=true;$("loginError").textContent="";
  try{await api("/api/auth/login","POST",{username:$("loginUser").value,password:$("loginPassword").value});
    $("loginPassword").value="";await initialize();}
  catch(error){$("loginError").textContent=error.message;}
  finally{$("loginButton").disabled=false;}
});
$("logoutButton").addEventListener("click",async()=>{
  if(state.profileDirty && !await confirmOperation("ログアウト","未保存の編集内容は破棄されます。","ログアウト"))return;
  try{await api("/api/auth/logout","POST",{});state.profileDirty=false;requireLogin();}catch(error){notice(error.message,true);}
});
initialize().catch((error)=>{notice("接続できません: "+error.message,true);$("loginError").textContent=error.message;});
let refreshing=false;
setInterval(async()=>{
  if(!state.initialized||refreshing||document.hidden)return;
  refreshing=true;
  try {await refreshStatus();if(state.view==="objects"&&$("objectSource").value==="local")await refreshObjects();}
  catch(error){$("phase").textContent="API接続エラー";$("phase").className="badge error";}
  finally{refreshing=false;}
},3000);
window.addEventListener("beforeunload",(event)=>{if(state.profileDirty){event.preventDefault();event.returnValue="";}});
