"use strict";
// UI orchestration regression; browser CI separately exercises actual HTTP/UDP.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('workbench/static/context.js','utf8');
function fixture() {
  const elements=new Map(),local=new Map();
  const $=id=>{
    if(!elements.has(id))elements.set(id,{value:'',textContent:'',hidden:false,disabled:false,
      setAttribute(k,v){this[k]=v;},classList:{remove(){}},replaceChildren(){},addEventListener(){}});
    return elements.get(id);
  };
  const hosts=['default','one','two'].map((id,i)=>({id,profile:{device:{name:id,instance:100+i},network:{transport:'ipv4',address:'127.0.0.1:'+(47808+i)}}}));
  const f={requests:[],block:null,fail:false,busy:false,closed:0};
  const sandbox={console,JSON,Map,Set,Promise,Array,String,Number,Object,Error,$,
    localStorage:{getItem:k=>local.get(k),setItem:(k,v)=>local.set(k,v)},
    document:{querySelector:()=>f.busy?{}:null,body:{dataset:{}},querySelectorAll:()=>[]},
    node:()=>({}),notice:()=>{},saveDrafts:()=>{},resetDraftFields:()=>{},restoreDrafts:()=>{},
    renderObjects:()=>{},renderDevices:()=>{},renderEvents:()=>{},
    profileText:p=>{$('profileEditor').value=JSON.stringify(p);},
    fillNetwork:n=>{sandbox.networkUI.document=n.network;},
    connectEvents:()=>{sandbox.state.source={close:()=>f.closed++};},
    refreshObjects:async()=>{},
    controls:()=>vm.runInContext('renderContext()',sandbox),
    hostingUI:{pointOriginal:'analog-value,1',editing:'one'},
    networkUI:{destinations:[],document:hosts[0].profile.network},
    state:{kind:'server',hostId:'default',status:{device:hosts[0].profile.device,network:hosts[0].profile.network},
      profile:hosts[0].profile,source:{close:()=>f.closed++},events:[{id:9}],objectGeneration:0,readGeneration:0},
    api:async(path,method='GET',body,type='json',host=null)=>{
      f.requests.push({path,method,host,body});
      if(f.block)await f.block;
      if(f.fail)throw new Error('Failed context load');
      const h=hosts.find(x=>x.id===(host||sandbox.state.hostId));
      if(path==='/api/status')return {device:h.profile.device,network:h.profile.network};
      if(path==='/api/profile')return {revision:2,profile:h.profile};
      if(path==='/api/events')return {items:[],cursor:0};
      if(path==='/api/network')return {network:h.profile.network};
      if(path.startsWith('/api/connections/')&&method==='PUT'){
        const found=sandbox.networkUI.destinations.find(d=>d.id===path.split('/').at(-1));
        Object.assign(found,body.destination,{revision:found.revision+1});return found;
      }
      throw new Error('Unexpected request '+method+' '+path);
    },
    loadDestinations:async()=>{},
  };
  vm.createContext(sandbox);vm.runInContext(source+';contextState.hosts='+JSON.stringify(hosts),sandbox);
  return {f,sandbox,$,local,run:code=>vm.runInContext(code,sandbox)};
}
(async()=>{
  {
    const {run,sandbox,$,f,local}=fixture();
    await run('selectHost("one")');
    assert.equal(sandbox.state.hostId,'one');assert.equal($('activeHost').value,'one');
    assert.equal($('contextEndpoint').textContent,'127.0.0.1:47809');assert.equal(local.get('bacnet.host.id'),'one');
    assert.equal(sandbox.state.profile.device.instance,101);assert.equal(f.closed,1);
    assert.equal($('pointForm').hidden,true);assert.equal($('hostEditForm').hidden,true);
    assert(f.requests.every(r=>r.host==='one'&&r.method==='GET'));
  }
  {
    const {run,sandbox,$,f}=fixture();let release;
    f.block=new Promise(resolve=>{release=resolve;});
    const switching=run('selectHost("two")');
    assert.equal(sandbox.state.hostId,'default');assert.equal($('activeHost').disabled,true);
    assert.equal($('contextEndpoint').textContent,'切替中…');assert.equal(f.closed,0);
    await assert.rejects(run('selectHost("one")'),/実行中/);
    release();await switching;
    assert.equal(sandbox.state.hostId,'two');assert.equal($('activeHost').value,'two');
  }
  {
    const {run,sandbox,$,f,local}=fixture();f.fail=true;
    await assert.rejects(run('selectHost("one")'),/Failed context load/);
    assert.equal(sandbox.state.hostId,'default');assert.equal($('activeHost').value,'default');
    assert.equal($('contextEndpoint').textContent,'127.0.0.1:47808');assert.equal(f.closed,0);
    assert.equal(sandbox.state.events[0].id,9);assert.equal(local.has('bacnet.host.id'),false);
    assert.equal($('activeHost').disabled,false);
  }
  {
    const {run,sandbox,$,f}=fixture();sandbox.state.kind='client';
    const d={id:'saved',revision:4,name:'本館の接続先',address:'127.0.0.1:47808',transport:'ipv4',instance:101};
    sandbox.networkUI.destinations=[d];sandbox.chosen=d;run('contextState.target=chosen');
    await run('useDiscoveredDevice("127.0.0.1",101)');
    assert.equal($('activeTarget').value,'saved');assert.equal($('contextEndpoint').textContent,'127.0.0.1:47808');
    assert.equal(f.requests.length,0);
    d.instance=null;await run('useDiscoveredDevice("127.0.0.1",101)');
    assert.equal(f.requests.length,1);assert.equal(f.requests[0].method,'PUT');
    assert.equal(d.name,'本館の接続先');assert.equal(d.address,'127.0.0.1:47808');assert.equal(d.instance,101);
  }
  {
    const {run,sandbox,f}=fixture();
    Object.assign(sandbox,{AbortController,setTimeout,clearTimeout,Blob});
    const app=fs.readFileSync('workbench/static/app.js','utf8');
    run(app.slice(app.indexOf('async function api('),app.indexOf('async function perform(')));
    sandbox.fetch=async()=>{f.requests.push('unexpected fetch');throw Error('unexpected fetch');};
    run('contextState.switching=true');
    await assert.rejects(run('api("/api/runtime/stop","POST",{})'),/切替中/);
    await assert.rejects(run('api("/api/hosting/one/value","PUT",{})'),/切替中/);
    await assert.rejects(run('api("/api/status","POST",{},"json","one")'),/読取り専用/);
    assert.equal(f.requests.length,0);
  }
  console.log('Context switching checks passed: atomic host load, failure rollback, selector sync, mutation guard and saved target identity.');
})().catch(e=>{console.error(e);process.exitCode=1;});
