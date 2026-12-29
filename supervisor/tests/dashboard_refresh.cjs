// Run with node supervisor/tests/dashboard_refresh.cjs
const assert=require("node:assert/strict"), vm=require("node:vm");
const js=require("node:fs").readFileSync(require.resolve("../dashboard_static/app.js"),"utf8");
let paints=0,restore;
const panel={open:true,querySelector:()=>({textContent:"Details"})};
const table={scrollTop:42,scrollLeft:10};
const root={querySelector:()=>null,dataset:{},contains:el=>!!el,querySelectorAll:s=>s==="details"?[panel]:[table],
  replaceChildren(){paints++;panel.open=false;table.scrollTop=0;}};
const ctx={byId:()=>root,route:()=>({}),selected:"Supervisor",renderGeneration:2,
  dirty:false,document:{activeElement:null},window:{scrollY:60,scrollTo({top}){this.scrollY=top;}},
  queueMicrotask:f=>restore=f};
vm.runInNewContext(js.slice(js.indexOf("let lastPaint="),js.indexOf("async function refresh(")),ctx);
vm.runInNewContext(js.slice(js.indexOf("function latestOnboardingJob"),js.indexOf("function duration(")),ctx);
assert.equal(ctx.latestOnboardingJob([{operation:"retry-review",state:"running"},
  {operation:"submit",state:"failed"}]).state,"running");
const refs=s=>Array.from(ctx.referenceList(s));
assert.deepEqual(refs(' C:\\demo, https://example.org , ,\r\n"c:\\one,two", "https://x/a,b"'),
  ['C:\\demo','https://example.org','c:\\one,two','https://x/a,b']);
assert.deepEqual(refs(' , \n'),[]);
assert.throws(()=>refs('"unfinished'),/quotation/);
assert.equal(ctx.beginView(2,{observed_at:1}),true);
restore();
panel.open=true;table.scrollTop=42;
assert.equal(ctx.beginView(2,{observed_at:2}),false);
ctx.document.activeElement={matches:()=>true};
assert.equal(ctx.beginView(2,{changed:true}),false);
ctx.document.activeElement=null;
ctx.dirty=true;
assert.equal(ctx.beginView(2,{changed:true}),false);
ctx.dirty=false;
assert.equal(ctx.beginView(1,{changed:true}),false);
assert.equal(paints,1);
assert.equal(ctx.beginView(2,{changed:true}),true);
ctx.window.scrollY=0;
restore();
assert.equal(panel.open,true);
assert.equal(table.scrollTop,42);
assert.equal(ctx.window.scrollY,60);
console.log("References, focus, drafts, stale responses, panels and scroll passed");

async function workspaceChecks(){
  const calls=[];
  let snapshot={sprint_position:{number:1},status:"blocked",blocker:{reason:"Evidence rejected"}};
  ctx.api=async route=>{calls.push(route);return route==="/api/snapshot"?snapshot:{progress:{status:"fresh"}};};
  const [a,b]=await Promise.all([ctx.workspaceView(),ctx.workspaceView()]);
  assert.deepEqual(calls,["/api/snapshot"]);
  assert.equal(a[0].progress,snapshot);
  assert.equal(b[1],snapshot);
  for(snapshot of [{},{sprint_position:{final:true}},{sprint_position:{},blocker:{user_request:{}}},
    {sprint_position:{},stale:true},{sprint_position:{},release_ready:true}]){
    calls.length=0;
    assert.equal((await ctx.workspaceView())[0].progress.status,"fresh");
    assert.deepEqual(calls,["/api/snapshot","/api/status"]);
  }
  console.log("Concurrent sprint reads, fresh polls, legacy and release checks passed");
}
workspaceChecks().catch(e=>{console.error(e);process.exitCode=1;});

vm.runInNewContext(js.slice(js.indexOf("function chatRows("),js.indexOf("function agentHistory(")),ctx);
const chat=[{id:1,sent:"2026-01-01"},{id:2,sent:"2026-01-02"}];
const hidden=new Set(chat.map(item=>JSON.stringify(item)));
assert.equal(ctx.chatRows(chat,hidden).length,0);
assert.equal(ctx.chatRows(chat,new Set())[0].id,2);
chat[0].received="2026-01-03";
assert.equal(ctx.chatRows(chat,hidden)[0].id,1);
assert.equal(ctx.chatRows(chat,new Set()).length,2);
assert.equal(ctx.chatRows(chat,new Set())[0].id,1);
console.log("Screen clear, late replies and newest-first chat passed");

async function liveQaScroll(){
  const nodes={}, page={scrollY:0,scrollTo({top}){this.scrollY=top;}};
  const node=(tag,text,cls)=> {
    const el={dataset:{},scrollTop:0,clientHeight:100,scrollHeight:500,append(){},setAttribute(){},
      classList:{add(){}},firstChild:{prepend(){}}};
    if(cls)nodes["."+cls]=el;
    return el;
  };
  const content={dataset:{},querySelector:s=>nodes[s],querySelectorAll:()=>[],contains:()=>false,
    append(){},replaceChildren(){page.scrollY=0;}};
  const detail={id:"cycle-18",status:"running",title:"QA",log:[],checks:[]};
  const env={node,window:page,selected:"Independent QA",route:()=>({}),location:{hash:"#Independent%20QA"},
    byId:()=>content,document:{activeElement:null},queueMicrotask,renderGeneration:3,dirty:false,
    statusData:{},snap:{},panel:()=>node(),recoverySetting(){},
    api:async path=>path.includes("qa-runs")?{runs:[detail],current:detail.id,detail}:{}};
  vm.runInNewContext(js.slice(js.indexOf("let lastPaint="),js.indexOf("async function refresh("))+
    js.slice(js.indexOf("function ownerChecklist("),js.indexOf("async function settingsView(")),env);
  await env.qaView(3);
  page.scrollY=940;
  nodes[".qa-log"].scrollTop=125;
  nodes[".qa-list"].scrollTop=52;
  const first=nodes[".qa-log"];
  detail.log.push({message:"Next step",at:Date.now()});
  await env.qaView(3);
  assert.notEqual(first,nodes[".qa-log"]);
  assert.equal(page.scrollY,940);
  assert.equal(nodes[".qa-log"].scrollTop,125);
  assert.equal(nodes[".qa-list"].scrollTop,52);
  const second=nodes[".qa-log"];
  await env.qaView(3);
  assert.equal(nodes[".qa-log"],second);
  console.log("Live QA page, history and log scroll passed");
}
liveQaScroll().catch(e=>{console.error(e);process.exitCode=1;});

{
  const env={};
  vm.runInNewContext(js.slice(js.indexOf("const infraGroups="),js.indexOf("async function infrastructureView(")),env);
  const v={host:{qemu:"tools"},jobs:[],inventory:{windows:{status:"ready"},linux:{status:"attention"}}};
  const all=()=>["windows","linux"].every(k=>env.providerReady(v,k));
  assert.equal(all(),false);
  v.inventory.linux.status="ready";
  assert.equal(all(),true);
  v.jobs.push({target:"linux",state:"preparing"});
  assert.equal(all(),false);
  v.jobs[0]={target:"linux",state:"failed",error:"failed"};
  assert.equal(all(),false);
  v.jobs.length=0;v.host.qemu="";
  assert.equal(all(),false);
  env.node=(tag,text,cls)=>({tag,text,cls,setAttribute(){}});
  const control=keys=>env.groupControl(v,"Group",keys);
  const desktops=["windows","linux"], web=["static_web","web"], devices=["android","ios"];
  for(const keys of [desktops,web,devices]){
    for(const target of keys){
      for(const state of ["queued","preparing","running"]){
        v.jobs=[{target,state}];
        assert.equal(control(keys).disabled,true);
      }
    }
    v.jobs=[];
    assert.equal(control(keys).disabled,keys===devices);
    keys.forEach(k=>v.inventory[k]={status:"ready"});
    Object.assign(v.host,{qemu:"tools",qemu_verified:true,docker:"tools"});
    assert.equal(control(keys).text,"Installed ✓");
    assert.equal(control(keys).cls,"is-ready");
  }
  v.jobs=[{target:"windows",state:"preparing"}];
  assert.equal(control(desktops).tag,"strong");
  v.inventory.web.status="attention";
  assert.equal(control(web).disabled,false);
  console.log("Infrastructure readiness, group controls and active job status passed");
}
