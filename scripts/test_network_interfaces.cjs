"use strict";
// Exercise the real form functions and event handlers without a network or dependencies.
async function checkNetworkInterfaces(source,draftSource){
  let checks=0;
  const equal=(actual,expected,message)=>{checks++;if(actual!==expected)throw Error(message+": "+JSON.stringify(actual)+" !== "+JSON.stringify(expected));};
  const interfaces=[
    {name:"lo",address:"127.0.0.1",prefix:8,family:"ipv4",loopback:true},
    {name:"eth0",address:"192.0.2.10",prefix:24,family:"ipv4",loopback:false},
    {name:"eth0",address:"192.0.2.11",prefix:24,family:"ipv4",loopback:false},
    {name:"vpn0",address:"10.20.0.2",prefix:16,family:"ipv4",loopback:false},
    {name:"lo",address:"::1",prefix:128,family:"ipv6",loopback:true},
    {name:"eth0",address:"2001:db8::10",prefix:64,family:"ipv6",loopback:false},
    {name:"vpn0",address:"fe80::2",prefix:64,family:"ipv6",loopback:false},
  ];
  function fixture(server=false){
    const elements=new Map();
    const $=id=>{
      if(!elements.has(id)){
        let value="";
        elements.set(id,{id,options:[],handlers:{},fields:[],checked:false,disabled:false,readOnly:false,type:"text",dataset:{},focus(){},select(){},
          get value(){return value;},set value(v){value=String(v);if(id==="networkInterface"&&!this.options.some(x=>x.value===value))value="";},
          addEventListener(type,fn){(this.handlers[type]??=[]).push(fn);},
          dispatch(type){for(const fn of this.handlers[type]||[])fn({target:this,preventDefault(){}});},
          replaceChildren(...children){this.options=children;if(id==="networkInterface")value=children[0]?.value||"";},
          querySelectorAll(){return this.fields;}});
      }return elements.get(id);
    };
    const document={addEventListener(){}},window={addEventListener(){}};
    const state={kind:server?"server":"client",view:"connections",initialized:true,revision:7},storage=new Map();
    const network={transport:"ipv4",address:"192.0.2.10/24:49001",mode:"normal",network_number:0,timeout_seconds:2,
      allow_broadcast:false,bbmd_address:null,foreign_ttl:60,bbmd_peers:[],allowed_networks:[],secure_connect:null,mstp:null,ipv6_interface:null};
    const requests=[],notices=[],control={response:null,pending:null,fail:false};
    let form;
    form=new Function("$","document","node","isServer","location","structuredClone","crypto","window","state","sessionStorage","api","showView","notice","setWorkspaceTitle",source+"\n"+draftSource+
      "\nreturn {networkUI,fillNetwork,readNetworkForm,networkKind,applyNetworkInterface,chooseNetworkInterface,networkPort,applyFields,openConnectionEditor,draftState,saveDrafts,saveDraft,restoreDrafts,forgetDraft,syncNetworkInputs,updateNetworkAddress,refreshNetworkInterfaces,readDestinationForm,copyConnectionName};")(
      $,document,(tag,attrs,text)=>({...attrs,textContent:text}),()=>server,{origin:"http://localhost"},x=>JSON.parse(JSON.stringify(x)),{randomUUID:()=>"test-uuid"},
      window,state,{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
      async(path,method="GET")=>{requests.push({path,method});if(control.pending)await control.pending;if(control.fail)throw Error("inventory failed");return control.response||{network,revision:7,interfaces};},
      view=>{form.saveDrafts();state.view=view;},(message,error)=>notices.push({message,error}),title=>{$("pageTitle").textContent=title;});
    const fill=(extra={},rows=interfaces)=>form.fillNetwork({network:{...network,...extra},revision:7,interfaces:rows});
    fill();
    $("view-connection-edit").fields=["networkTransport","networkInterface","networkAddress","networkHost","networkPrefix","networkUDPPort","networkMode","destinationName","destinationAddress","destinationInstance"].map($);
    return {$,form,fill,state,storage,requests,notices,control,applyFields:form.applyFields};
  }
  {
    const {$,form,fill}=fixture();
    equal($("networkInterface").value,"eth0|192.0.2.10","saved NIC inferred on load");
    equal($("networkAddress").value,"192.0.2.10/24:49001","saved address and port retained");
    $("networkInterface").value="vpn0|10.20.0.2";$("networkInterface").dispatch("change");
    equal($("networkAddress").value,"10.20.0.2/16:49001","NIC switch fills IPv4 and prefix");
    equal(form.networkUI.dirty,true,"NIC switch marks draft dirty");
    equal($("networkRevision").textContent,"未保存 · r7","NIC switch updates state");
    $("networkInterface").value="eth0|192.0.2.11";$("networkInterface").dispatch("change");
    equal($("networkAddress").value,"192.0.2.11/24:49001","second address on same NIC");
    $("networkMode").value="foreign";$("networkMode").dispatch("change");
    equal($("networkInterface").value,"eth0|192.0.2.11","mode rerender retains selected address");
    $("networkAddress").value="192.0.2.11/24:49002";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"eth0|192.0.2.11","port edit retains NIC");
    equal(form.readNetworkForm().address,"192.0.2.11/24:49002","submission uses selected NIC and port");
    $("networkAddress").value="192.0.2.11/24:";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"eth0|192.0.2.11","partially edited port retains NIC");
    $("networkAddress").value="192.0.2.11/24:invalid";$("networkAddress").dispatch("input");
    equal(form.readNetworkForm().address,"192.0.2.11/24:invalid","invalid port reaches validation rather than silently defaulting");
    $("networkAddress").value="127.0.0.2:49003";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"manual","explicit IP edit switches to manual");
    equal(form.readNetworkForm().address,"127.0.0.2:49003","manual IP never overwritten");
    fill({address:"192.0.2.10/32:49004"});
    equal($("networkInterface").value,"manual","custom saved prefix remains manual");
    equal(form.readNetworkForm().address,"192.0.2.10/32:49004","custom prefix preserved");
    fill({address:"127.0.0.1:49005"});
    equal($("networkInterface").value,"lo|127.0.0.1","saved loopback matched rather than replaced by LAN");
    equal(form.readNetworkForm().address,"127.0.0.1:49005","editing another field preserves the exact saved bind");
    $("networkAddress").value="127.0.0.1:49006";$("networkAddress").dispatch("input");
    equal($("networkInterface").value,"lo|127.0.0.1","port-only edit on saved address retains NIC");
  }
  {
    const {$,form,fill}=fixture(true);
    $("networkTransport").value="ipv6";$("networkTransport").dispatch("change");
    equal($("networkInterface").value,"eth0|2001:db8::10","transport change retains NIC name");
    equal($("networkAddress").value,"[2001:db8::10]:49001","IPv6 automatic address with custom port");
    equal(form.readNetworkForm().ipv6_interface,"eth0","IPv6 interface submitted");
    $("networkInterface").value="vpn0|fe80::2";$("networkInterface").dispatch("change");
    equal($("networkAddress").value,"[fe80::2]:49001","link-local IPv6 formatting");
    equal(form.readNetworkForm().ipv6_interface,"vpn0","link-local scope submitted");
    $("networkTransport").value="ipv4";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"10.20.0.2/16:49001","IPv4 return selects same NIC and port");
    fill({address:"192.0.2.10"});form.applyNetworkInterface();
    equal($("networkAddress").value,"192.0.2.10/24:47808","server fallback port");
    fill({address:"0.0.0.0:47808"});form.chooseNetworkInterface();
    equal($("networkAddress").value,"192.0.2.10/24:47808","default prefers LAN over loopback");
    fill({},interfaces.filter(x=>x.family==="ipv4"));
    $("networkTransport").value="ipv6";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"","no address of selected family does not reuse IPv4");
    equal($("networkInterface").value,"manual","no NIC explicitly requires manual input");
  }
  {
    const {$,form,fill,applyFields}=fixture();
    fill({address:"192.0.2.10"});form.applyNetworkInterface();
    equal($("networkAddress").value,"192.0.2.10/24:47808","saved implicit BACnet default is not changed by client role");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"vpn0|10.20.0.2",networkAddress:"192.0.2.10/24:49009"});
    equal($("networkAddress").value,"10.20.0.2/16:49009","restored NIC overrides stale draft IP and retains port");
    equal($("networkInterface").value,"vpn0|10.20.0.2","restored NIC selected");
    applyFields("connection-edit",{networkTransport:"ipv6",networkInterface:"eth0|2001:db8::10",networkAddress:"[::1]:49010"});
    equal($("networkAddress").value,"[2001:db8::10]:49010","IPv6 draft rehydration");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"gone|192.0.2.200",networkAddress:"192.0.2.200/24:49011"});
    equal($("networkAddress").value,"","removed draft NIC does not leave stale IP");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"manual",networkAddress:"127.0.0.2:49012"});
    equal($("networkAddress").value,"127.0.0.2:49012","manual draft survives");
    $("networkTransport").value="mstp";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"2","MS/TP not replaced by IP");
    $("networkTransport").value="sc";$("networkTransport").dispatch("change");
    equal($("networkAddress").value,"0x020000000001","SC not replaced by IP");
  }
  {
    const {$,form,state,storage}=fixture();
    form.networkUI.destinations=["one","two"].map(id=>({id,name:id,address:"198.51.100.10",instance:123,network:JSON.parse(JSON.stringify(form.networkUI.document))}));
    await form.openConnectionEditor("one");
    $("networkInterface").value="vpn0|10.20.0.2";$("networkInterface").dispatch("change");
    form.draftState.dirty.add("connection-edit");form.saveDraft("connection-edit");
    form.saveDrafts();state.view="connections";
    await form.openConnectionEditor("one");
    equal($("networkInterface").value,"vpn0|10.20.0.2","completed editor navigation restores NIC");
    equal($("networkAddress").value,"10.20.0.2/16:49001","navigation cannot overwrite draft before restoring it");
    equal($("networkRevision").textContent,"未保存 · r7","restored draft visibly remains unsaved");
    equal(form.networkUI.dirty,true,"restored draft dirty state");
    equal(JSON.parse(storage.get("bacnet.connection.draft:client:one")).fields.networkInterface,"vpn0|10.20.0.2","stored draft retains NIC");
    await form.openConnectionEditor("two");
    equal($("networkAddress").value,"192.0.2.10/24:49001","another connection does not inherit previous draft");
    equal($("destinationName").value,"two","another connection retains its identity");
    await form.openConnectionEditor("one");
    equal($("networkAddress").value,"10.20.0.2/16:49001","return to prior connection restores its own NIC");
    form.forgetDraft("connection-edit");await form.openConnectionEditor("one",false);
    equal($("networkInterface").value,"eth0|192.0.2.10","reload deliberately restores saved NIC");
    equal($("networkRevision").textContent,"保存済み · r7","reload clears draft state");
  }
  {
    const {$,form,fill}=fixture();
    equal($("networkHost").value,"192.0.2.10","saved IPv4 shown without syntax");
    equal($("networkPrefix").value,"24","prefix split from address");
    equal($("networkUDPPort").value,"49001","UDP port split from address");
    $("networkUDPPort").value="49020";$("networkUDPPort").dispatch("input");
    equal($("networkInterface").value,"eth0|192.0.2.10","separate port edit retains NIC");
    equal(form.readNetworkForm().address,"192.0.2.10/24:49020","split fields produce canonical bind");
    $("networkHost").value="127.0.0.2";$("networkHost").dispatch("input");
    $("networkPrefix").value="";$("networkPrefix").dispatch("input");
    equal($("networkInterface").value,"manual","manual host edit detaches NIC");
    equal(form.readNetworkForm().address,"127.0.0.2:49020","blank prefix remains unspecified");
    $("networkUDPPort").value="";$("networkUDPPort").dispatch("input");
    $("networkInterface").value="vpn0|10.20.0.2";$("networkInterface").dispatch("change");
    equal($("networkUDPPort").value,"","empty port is not silently defaulted by NIC switch");
    fill({transport:"ipv6",address:"[2001:db8::10]:49021",ipv6_interface:"eth0"});
    equal($("networkHost").value,"2001:db8::10","IPv6 displayed without brackets");
    $("networkUDPPort").value="49022";$("networkUDPPort").dispatch("input");
    equal(form.readNetworkForm().address,"[2001:db8::10]:49022","IPv6 brackets added by form");
    fill({address:"192.0.2.10"});
    equal($("networkUDPPort").value,"47808","portless saved endpoint displays actual BACnet default");
    equal(form.readNetworkForm().address,"192.0.2.10","loading split fields leaves saved bytes unchanged");
  }
  {
    const {$,form,state,control,requests,notices}=fixture();state.view="connection-edit";
    $("destinationName").value="編集中";$("destinationAddress").value="controller.example:49001";
    $("networkUDPPort").value="49023";$("networkUDPPort").dispatch("input");
    control.response={network:{transport:"mstp",address:"3"},revision:99,interfaces:[...interfaces,{name:"usb0",address:"198.51.100.2",prefix:24,family:"ipv4"}]};
    await form.refreshNetworkInterfaces();
    equal($("destinationName").value,"編集中","refresh preserves edited name");
    equal($("destinationAddress").value,"controller.example:49001","refresh preserves remote endpoint");
    equal($("networkUDPPort").value,"49023","refresh preserves edited port");
    equal(form.networkUI.revision,7,"inventory refresh cannot adopt another revision");
    equal(form.networkUI.document.transport,"ipv4","inventory refresh cannot replace saved transport");
    equal($("networkInterface").options.some(x=>x.value==="usb0|198.51.100.2"),true,"new NIC becomes selectable");
    equal(requests.every(x=>x.method==="GET"),true,"refresh is read-only");
    control.response.interfaces=interfaces.filter(x=>x.address!=="192.0.2.10");
    await form.refreshNetworkInterfaces();
    equal($("networkInterface").value,"manual","removed NIC requires explicit reselection");
    equal($("networkHost").value,"","removed NIC does not retain stale IP");
    equal($("networkUDPPort").value,"49023","removed NIC preserves UDP port");
    equal(notices.at(-1).error,true,"removed NIC reports recovery action");
    $("networkHost").value="127.0.0.2";$("networkHost").dispatch("input");
    await form.refreshNetworkInterfaces();
    equal($("networkAddress").value,"127.0.0.2:49023","refresh preserves manual bind");
    control.fail=true;
    let failed=false;try{await form.refreshNetworkInterfaces();}catch(_){failed=true;}
    equal(failed,true,"inventory failure is surfaced");
    equal($("networkHost").value,"127.0.0.2","failed refresh cannot erase edits");
  }
  {
    const {$,form,state,control}=fixture();state.view="connection-edit";
    let release;control.pending=new Promise(resolve=>{release=resolve;});
    const pending=form.refreshNetworkInterfaces();
    $("networkHost").value="127.0.0.3";$("networkHost").dispatch("input");
    release();await pending;
    equal($("networkHost").value,"127.0.0.3","edit during refresh wins over stale request snapshot");
    control.pending=new Promise(resolve=>{release=resolve;});
    const stale=form.refreshNetworkInterfaces();form.networkUI.editorGeneration++;
    control.response={interfaces:[]};release();await stale;
    equal(form.networkUI.interfaces.length,interfaces.length,"response for prior editor is discarded");
  }
  {
    const {$,form,state,storage,requests}=fixture();
    const original={id:"one",revision:4,name:"本館",address:"198.51.100.10",instance:123,network:JSON.parse(JSON.stringify(form.networkUI.document))};
    const before=JSON.stringify(original);form.networkUI.destinations=[original,{id:"existing-copy",name:"本館 のコピー"}];
    await form.openConnectionEditor("one",true,true);
    equal($("destinationName").value,"本館 のコピー 2","copy name avoids duplicates");
    equal(form.networkUI.editing,null,"copy is a new connection, not an update");
    equal(form.networkUI.copySource,"one","copy source has independent identity");
    equal($("destinationAddress").value,original.address,"copy retains remote endpoint");
    equal(form.readNetworkForm().address,original.network.address,"copy retains local settings");
    equal(requests.every(x=>x.method==="GET"),true,"opening copy does not save or connect");
    $("destinationName").value="コピー下書き";form.saveDraft("connection-edit");
    form.saveDrafts();state.view="connections";
    await form.openConnectionEditor("one");
    equal($("destinationName").value,"本館","copy draft cannot overwrite original editor");
    await form.openConnectionEditor("one",true,true);
    equal($("destinationName").value,"コピー下書き","copy draft restored independently");
    equal(storage.has("bacnet.connection.draft:client:copy:one"),true,"copy has dedicated draft key");
    equal(JSON.stringify(original),before,"copy operations cannot mutate source object");
    $("destinationName").value="  ";
    equal(form.readDestinationForm(form.readNetworkForm()).name,original.address,"blank name uses remote endpoint");
    $("destinationName").value=" 独自名 ";
    equal(form.readDestinationForm(form.readNetworkForm()).name,"独自名","custom name retained");
    equal(form.copyConnectionName("あ".repeat(128)).length,128,"copy name respects storage limit");
  }
  {
    const {$,form,state,fill,control}=fixture();state.view="connection-edit";
    fill({address:"127.0.0.1:49030"});await form.refreshNetworkInterfaces();
    equal($("networkAddress").value,"127.0.0.1:49030","unchanged inventory cannot add a prefix");
    equal(form.networkUI.dirty,false,"unchanged refresh leaves saved form clean");
    fill();control.response={interfaces:interfaces.map(x=>x.address==="192.0.2.10"?{...x,prefix:25}:x)};
    await form.refreshNetworkInterfaces();
    equal($("networkAddress").value,"192.0.2.10/25:49001","changed NIC prefix is synchronized");
    equal(form.networkUI.dirty,true,"prefix update requires explicit save");
  }
  {
    const {$,form,applyFields}=fixture();
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"eth0|192.0.2.10",networkAddress:"192.0.2.10:49031"});
    equal($("networkPrefix").value,"","draft restoration does not invent a missing prefix");
    equal(form.readNetworkForm().address,"192.0.2.10:49031","matching draft endpoint preserved exactly");
    applyFields("connection-edit",{networkTransport:"ipv4",networkInterface:"eth0|192.0.2.10",networkAddress:"192.0.2.10:"});
    equal($("networkUDPPort").value,"","incomplete draft port remains incomplete");
    $("networkInterfaceRefresh").dataset.busy="true";form.networkKind();
    equal($("networkInterfaceRefresh").disabled,true,"mode changes cannot reenable in-flight refresh");
  }
  return checks;
}

const fs=require("node:fs");
checkNetworkInterfaces(fs.readFileSync("workbench/static/connections.js","utf8"),fs.readFileSync("workbench/static/drafts.js","utf8"))
  .then(checks=>console.log("NIC autofill checks passed: "+checks))
  .catch(error=>{console.error(error);process.exitCode=1;});
