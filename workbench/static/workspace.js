"use strict";
// Navigation owns the content rectangle. Editors replace it; lists never grow
// a second page beneath the current row. The header is ordinary document flow.
const pageRoutes={"host-new":["hosting","デバイスを追加"],"host-edit":["hosting","デバイス設定"],"point-edit":["objects","オブジェクト設定"],"object-detail":["objects","オブジェクト詳細"],"connection-edit":["connections","接続設定"],"event-detail":["events","履歴の詳細"]};
const routeState={scroll:new Map(),sequence:0,hash:"",restoring:false};
function transportLabel(value){return {ipv4:"IPv4",ipv6:"IPv6",sc:"BACnet/SC",mstp:"MS/TP"}[value]||value;}
function navigateWorkspace(view,push=true,path=null){
  if(view==="security")view="certificates";
  // Role boundaries apply before opening a modal, including direct URLs.
  if(!isServer()&&["hosting","host-new","host-edit","point-edit"].includes(view))view="devices";
  if(typeof modalViews!=="undefined"&&modalViews.has(view)){
    if(!dialogState.view&&!titles[state.view])state.view=isServer()?"hosting":"devices";
    openWorkspaceModal(view,path);return;
  }
  if(typeof dialogState!=="undefined"&&dialogState.view){
    const base=dialogState.base;closeWorkspaceModal(true);
    if(view===base)return;
  }
  if(view==="connections"&&isServer()){
    openConnectionEditor(null,push).catch(e=>notice(e.message,true));return;
  }
  if(!titles[view]||!$("view-"+view))return;
  // Leaving discovery deliberately abandons its pending return task.
  if(typeof clientWorkflow!=="undefined"&&view!=="devices")clientWorkflow.pendingTask=null;
  if(["hosting","host-new","host-edit","point-edit"].includes(view)&&!isServer())view="devices";
  if(["devices","subscriptions","services"].includes(view)&&isServer())view="hosting";
  if(state.initialized)saveDrafts();
  const old=routeState.hash||state.view;
  if(old)routeState.scroll.set(old,window.scrollY);
  routeState.sequence++;state.view=view;
  const parent=pageRoutes[view]?.[0]||view;
  $("pageTitle").textContent=pageRoutes[view]?.[1]||titles[view];
  for(const section of document.querySelectorAll("main > section.view"))section.hidden=section.id!=="view-"+view;
  for(const link of document.querySelectorAll("#navigation [data-view]")){
    if(link.dataset.view===parent)link.setAttribute("aria-current","page");else link.removeAttribute("aria-current");
  }
  const hash=path||view;routeState.hash=hash;
  if(push&&location.hash!=="#"+hash)history.pushState({view},"","#"+hash);
  document.body.classList.remove("menu-open");$("menuToggle").setAttribute("aria-expanded","false");
  $("notice").hidden=true;
  window.scrollTo({top:routeState.scroll.get(hash)||0,behavior:"instant"});
  $("pageTitle").focus({preventScroll:true});
  if(view==="hosting")refreshHosts().catch(e=>notice(e.message,true));
  if(view==="objects")refreshObjects().catch(e=>notice(e.message,true));
  if(view==="subscriptions")refreshSubscriptions().catch(e=>notice(e.message,true));
  if(view==="events")renderEvents();
  if(view==="catalog")renderCatalog();
  if(view==="connections")loadDestinations().catch(e=>notice(e.message,true));
  if(view==="diagnostics")refreshDiagnostics().catch(e=>notice(e.message,true));
  if(view==="certificates")certificateMetadata().catch(e=>notice(e.message,true));
  if(typeof renderClientWorkflow==="function")renderClientWorkflow();
  document.title=$("pageTitle").textContent+" · BACnet "+(isServer()?"Server":"Client");
}
async function restoreWorkspaceRoute(path){
  const parts=(path||"").split("/"),id=parts[1]?decodeURIComponent(parts[1]):null;
  if(parts[0]==="connections"&&id){await loadDestinations();await openConnectionEditor(id==="new"||id==="local"?null:id,false,parts[2]==="copy",id==="local");return;}
  if(!isServer()&&(parts[0]==="hosting"||(parts[0]==="objects"&&(id==="new"||parts[2]==="edit")))){showView("devices",false);return;}
  if(parts[0]==="hosting"&&id){
    if(id==="new"){openNewHost(false);return;}
    await refreshHosts();const host=contextState.hosts.find(h=>h.id===id);if(!host)throw new Error("デバイスが見つかりません。");editHost(host,false);return;
  }
  if(parts[0]==="objects"&&id){
    if(id==="new"){newPoint(false);return;}
    if(isServer())await refreshObjects();else if(!state.objects.length)await browseRemote();
    if(parts[2]==="edit"){editPoint(id,false);return;}
    const row=state.objects.find(r=>r.identifier===id);if(!row)throw new Error("オブジェクトが見つかりません。");openInspector(row,null,false);return;
  }
  showView(titles[parts[0]]?parts[0]:isServer()?"hosting":"devices",false);
  let pending;try{pending=JSON.parse(sessionStorage.getItem("bacnet.modal.v1")||"null");}catch(_){}
  if(pending&&pending.base===state.view&&pending.kind===state.kind&&pending.host===state.hostId&&pending.target===contextState.targetId&&pending.path.includes("/")){
    try{await restoreWorkspaceRoute(pending.path);}catch(e){sessionStorage.removeItem("bacnet.modal.v1");throw e;}
  }
}
$("menuToggle").addEventListener("click",()=>{
 const opened=document.body.classList.toggle("menu-open");$("menuToggle").setAttribute("aria-expanded",String(opened));
 if(opened)document.querySelector('#navigation [aria-current="page"]')?.focus();
});
async function refreshDiagnostics(){
 const d=await api("/api/network");$("httpBind").textContent=d.http.host+":"+d.http.port;$("httpOrigin").textContent=location.origin;
 $("mstpStats").hidden=d.network.transport!=="mstp";$("mstpResult").hidden=d.network.transport!=="mstp";
 await refreshStatus();
}
$("diagnosticsRefresh").addEventListener("click",()=>perform($("diagnosticsRefresh"),"取得中…",refreshDiagnostics));
$("mstpStats").addEventListener("click",()=>perform($("mstpStats"),"取得中…",async()=>{$("mstpResult").textContent=JSON.stringify(await api("/api/mstp/statistics"),null,2);}));
function keyValues(element,items){
 element.replaceChildren(...items.flatMap(([label,value])=>[node("dt",{},label),node("dd",{},value===null||value===undefined?"—":String(value))]));
}

$("eventRows").addEventListener("click",event=>{
 const button=event.target.closest("[data-event-id]");if(!button)return;
 const entry=state.events.find(e=>String(e.id)===button.dataset.eventId);if(!entry)return;
 $("eventDetail").textContent=JSON.stringify(entry,null,2);showView("event-detail",true,"events/"+entry.id);
});

// Present each compact table row as a complete, readable record on narrow screens.
// Values and actions remain present; no expanders or clipped fixed-width cells.
for(const table of document.querySelectorAll("table.records")){
  const body=table.tBodies[0],labels=Array.from(table.tHead.rows[0].cells,cell=>cell.textContent);
  const labelRows=()=>{for(const row of body.rows){Array.from(row.cells).forEach((cell,i)=>{
    cell.dataset.label=labels[i]||"";
    cell.classList.toggle("record-name",i+1===Number(table.dataset.nameColumn));
    cell.classList.toggle("record-wide",(table.dataset.wideColumns||"").split(",").includes(String(i+1)));
  });}};
  new MutationObserver(labelRows).observe(body,{childList:true});labelRows();
}
