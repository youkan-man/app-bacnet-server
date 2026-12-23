"use strict";
// Short, object-scoped work stays over its list. Major work areas remain pages.
const modalViews=new Set(["host-new","host-edit","point-edit","object-detail","connection-edit","event-detail"]);
const dialogState={view:null,base:null,placeholder:null,panel:null,opener:null,openerKey:null,scroll:0,title:""};
function setWorkspaceTitle(title){$(dialogState.view?"dialogTitle":"pageTitle").textContent=title;}
function focusKey(element){
  if(!element)return null;
  if(element.id)return {id:element.id};
  const row=element.closest("tr");
  return row?.dataset.rowKey?{table:row.parentElement.id,key:row.dataset.rowKey,menu:element.hasAttribute("data-row-menu")}:null;
}
function restoreInteractionFocus(element,key){
  if(element?.isConnected&&!element.hidden){element.focus({preventScroll:true});return;}
  let target=key?.id?$(key.id):null;
  if(key?.table){const row=[...$(key.table).rows].find(r=>r.dataset.rowKey===key.key);target=row?.querySelector(key.menu?"[data-row-menu]":"button:not([hidden])")||row;}
  (target||$("pageTitle")).focus({preventScroll:true});
}
function openWorkspaceModal(view,path=null){
  if(dialogState.view===view){$("notice").hidden=true;return;}
  if(dialogState.view)closeWorkspaceModal(true);
  const parent=pageRoutes[view]?.[0]||"devices";
  if(!routeState.hash){
    // Direct editor URLs also have a meaningful underlying list.
    const base=view==="connection-edit"&&networkUI.localOnly?"devices":isServer()&&parent==="connections"?"hosting":parent;
    navigateWorkspace(base,false);
  }
  Object.assign(dialogState,{view,base:state.view,panel:$("view-"+view),opener:document.activeElement,
    openerKey:focusKey(document.activeElement),scroll:window.scrollY,title:$("pageTitle").textContent});
  dialogState.placeholder=document.createComment("workspace editor home");
  dialogState.panel.before(dialogState.placeholder);
  $("dialogBody").append(dialogState.panel);dialogState.panel.hidden=false;
  $("dialogNoticeSlot").append($("notice"));$("notice").hidden=true;
  state.view=view;$("dialogTitle").textContent=pageRoutes[view][1];
  if(path)try{sessionStorage.setItem("bacnet.modal.v1",JSON.stringify({path,base:dialogState.base,kind:state.kind,host:state.hostId,target:contextState.targetId}));}catch(_){}
  $("workspaceDialog").showModal();document.body.classList.add("modal-open");
  $("dialogTitle").focus({preventScroll:true});controls();
}
function closeWorkspaceModal(force=false){
  if(!dialogState.view)return true;
  if(!force&&$("workspaceDialog").querySelector("[data-busy]")){
    notice("処理中です。完了後に閉じてください。",true);return false;
  }
  saveDrafts();
  const {view,base,panel,placeholder,opener,openerKey,scroll,title}=dialogState;
  panel.hidden=true;placeholder.replaceWith(panel);
  $("dialogBody").replaceChildren();$("workspaceDialog").close();document.body.classList.remove("modal-open");
  document.querySelector(".heading-line").append($("notice"));
  if(view==="object-detail"){state.selected=null;state.readGeneration++;$("inspector").hidden=true;}
  if(view==="connection-edit")networkUI.editorGeneration++;
  try{sessionStorage.removeItem("bacnet.modal.v1");}catch(_){}
  state.view=base;dialogState.view=null;dialogState.panel=null;dialogState.placeholder=null;
  $("pageTitle").textContent=title;window.scrollTo({top:scroll,behavior:"instant"});
  if(location.hash.includes("/"))history.replaceState({view:base},"","#"+base);
  restoreInteractionFocus(opener,openerKey);controls();return true;
}
$("dialogClose").addEventListener("click",()=>closeWorkspaceModal());
$("workspaceDialog").addEventListener("cancel",event=>{event.preventDefault();closeWorkspaceModal();});
$("workspaceDialog").addEventListener("keydown",event=>{
  if(event.key==="Tab"){
    const fields=[...$("workspaceDialog").querySelectorAll('button,input,select,textarea,a[href],[tabindex="0"]')].filter(e=>!e.disabled&&e.getClientRects().length&&!e.closest('[hidden]'));
    const first=fields[0],last=fields.at(-1);
    if(first&&((event.shiftKey&&(event.target===first||event.target===$("dialogTitle")))||(!event.shiftKey&&event.target===last))){event.preventDefault();(event.shiftKey?last:first).focus();}
    return;
  }
  if(!(event.ctrlKey||event.metaKey)||event.key!=="Enter")return;
  // Shortcut submits only the form containing focus, never a default action from Close/title.
  const form=event.target.closest("form");
  if(!form)return;
  const submit=[...form.querySelectorAll("button")].find(b=>b.type==="submit"&&!b.disabled&&!b.hidden);
  if(!submit)return;
  event.preventDefault();if(form.reportValidity())form.requestSubmit(submit);
});

// Menus have visible buttons as well as right-click and Shift+F10 access.
const rowMenuState={row:null,trigger:null,key:null};
const rowTables=["deviceRows","objectRows","destinationRows","hostRows"];
function closeRowMenu(restore=true){
  if($("rowMenu").hidden)return;
  $("rowMenu").hidden=true;rowMenuState.trigger?.setAttribute("aria-expanded","false");
  if(restore)restoreInteractionFocus(rowMenuState.trigger,rowMenuState.key);
  rowMenuState.row=null;
}
function rowIdentity(row){
  const first=row.querySelector("button");
  return row.dataset.hostRow||first?.dataset.device+"/"+first?.dataset.instance||row.textContent;
}
function prepareRowActions(id){
  for(const row of $(id).rows){
    if(row.dataset.actionsReady)continue;
    row.dataset.actionsReady="true";
    const buttons=[...row.querySelectorAll("button")];
    const first=buttons[0];
    row.dataset.rowKey=id==="hostRows"?row.dataset.hostRow:id==="objectRows"?first?.dataset.inspect:
      id==="destinationRows"?first?.dataset.editDestination:(first?.dataset.device+"/"+first?.dataset.instance);
    row.tabIndex=0;row.setAttribute("aria-keyshortcuts","Shift+F10");
    if(id==="deviceRows"&&first){
      const info=node("button",{type:"button","data-device-info":first.dataset.device,"data-instance":first.dataset.instance},"機器の情報");
      info.hidden=true;info.dataset.menuAction="true";
      info.addEventListener("click",async()=>{
        try{
          const returnKey=focusKey(row.querySelector("[data-row-menu]"));
          await useDiscoveredDevice(info.dataset.deviceInfo,Number(info.dataset.instance));
          openInspector({identifier:"device,"+info.dataset.instance,name:"Device "+info.dataset.instance,value:null},row.querySelector("[data-row-menu]"));
          dialogState.opener=null;dialogState.openerKey=returnKey;
          $("propertyId").value="object-name";
          await perform($("readButton"),"読取中…",readSelected);
        }catch(error){notice(error.message,true);}
      });
      row.lastElementChild.append(info);
    }
    if(id==="objectRows"&&first&&!isServer()){
      for(const task of objectTaskActions(first.dataset.inspect)){
        const action=node("button",{type:"button","data-menu-action":"true","data-object-task":task.view},task.label);
        action.hidden=true;action.addEventListener("click",()=>openObjectTask(task.view,state.objects.find(r=>r.identifier===first.dataset.inspect)));
        row.lastElementChild.append(action);
      }
    }
    if(id==="objectRows"&&first){
      const read=node("button",{type:"button","data-menu-action":"true"},"プロパティを読む");read.hidden=true;
      read.addEventListener("click",async()=>{
        try{openInspector(state.objects.find(r=>r.identifier===first.dataset.inspect),row.querySelector("[data-row-menu]"));await perform($("readButton"),"読取中…",readSelected);}
        catch(error){notice(error.message,true);}
      });row.lastElementChild.append(read);
    }
    for(const button of buttons){
      button.dataset.menuAction="true";
      // Retain the primary action and the connection-name link in the row.
      const secondary=button.matches("[data-point-edit],[data-point-delete],[data-host-edit],[data-host-delete],[data-host-toggle],[data-copy-destination],[data-delete-destination]");
      if(secondary)button.hidden=true;
    }
    const trigger=node("button",{type:"button","data-row-menu":"true","aria-haspopup":"menu","aria-expanded":"false","aria-controls":"rowMenu","aria-label":row.dataset.rowKey+" の操作"},"操作 ▾");
    row.lastElementChild.append(trigger);
  }
}
function openRowMenu(row,trigger,x=null,y=null){
  if(contextBusy()){notice("実行中の操作が完了してから操作してください。",true);return;}
  closeRowMenu(false);rowMenuState.row=row;rowMenuState.trigger=trigger;rowMenuState.key=focusKey(trigger);
  const source=[...row.querySelectorAll("[data-menu-action]")];
  $("rowMenu").replaceChildren(...source.map(button=>{
    const item=node("button",{type:"button",role:"menuitem",tabindex:"-1"},button.textContent);
    item.disabled=button.disabled;
    if(button.classList.contains("danger"))item.classList.add("danger");
    item.addEventListener("click",()=>{
      if(!button.isConnected){closeRowMenu();return;}
      closeRowMenu(true);button.click();
    });return item;
  }));
  trigger.setAttribute("aria-expanded","true");$("rowMenu").hidden=false;
  const rect=trigger.getBoundingClientRect(),menu=$("rowMenu");
  menu.style.left=Math.max(8,Math.min(x??rect.left,innerWidth-menu.offsetWidth-8))+"px";
  menu.style.top=Math.max(8,Math.min(y??rect.bottom+4,innerHeight-menu.offsetHeight-8))+"px";
  menu.querySelector("button:not(:disabled)")?.focus();
}
for(const id of rowTables){
  const body=$(id);
  body.addEventListener("click",event=>{
    const trigger=event.target.closest("[data-row-menu]");
    if(trigger){event.stopPropagation();openRowMenu(trigger.closest("tr"),trigger);}
  });
  body.addEventListener("contextmenu",event=>{
    const row=event.target.closest("tr");if(!row)return;
    event.preventDefault();openRowMenu(row,row.querySelector("[data-row-menu]"),event.clientX,event.clientY);
  });
  body.addEventListener("keydown",event=>{
    const row=event.target.closest("tr");if(!row||event.target.matches("input,textarea,select"))return;
    if((event.shiftKey&&event.key==="F10")||event.key==="ContextMenu"){
      event.preventDefault();openRowMenu(row,row.querySelector("[data-row-menu]"));return;
    }
    if(["ArrowDown","ArrowUp","Home","End"].includes(event.key)){
      event.preventDefault();const rows=[...body.rows],index=rows.indexOf(row);
      const next=event.key==="Home"?0:event.key==="End"?rows.length-1:Math.max(0,Math.min(rows.length-1,index+(event.key==="ArrowDown"?1:-1)));
      rows[next]?.focus();
    }else if(event.key==="Enter"&&event.target===row){event.preventDefault();row.querySelector("button:not([hidden])")?.click();}
  });
  new MutationObserver(()=>{
    if(rowMenuState.row&&!rowMenuState.row.isConnected)closeRowMenu();
    prepareRowActions(id);
  }).observe(body,{childList:true});
  prepareRowActions(id);
}
$("rowMenu").addEventListener("keydown",event=>{
  const items=[...$("rowMenu").querySelectorAll("button:not(:disabled)")],index=items.indexOf(document.activeElement);
  if(event.key==="Escape"){event.preventDefault();event.stopPropagation();closeRowMenu();return;}
  if(event.key==="Tab"){closeRowMenu();return;}
  if(!["ArrowDown","ArrowUp","Home","End"].includes(event.key))return;
  event.preventDefault();const next=event.key==="Home"?0:event.key==="End"?items.length-1:(index+(event.key==="ArrowDown"?1:-1)+items.length)%items.length;
  items[next]?.focus();
});
document.addEventListener("pointerdown",event=>{if(!$("rowMenu").contains(event.target)&&!event.target.closest("[data-row-menu]"))closeRowMenu(false);});
window.addEventListener("resize",()=>closeRowMenu());
document.addEventListener("scroll",()=>closeRowMenu(false),true);
