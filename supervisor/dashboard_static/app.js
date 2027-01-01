"use strict";
const sections = ["Onboarding","Infrastructure","Engine","Supervisor Chat","Supervisor","Engineering Teams","Independent QA","KPIs"];
function route(){
  const [name,query=""]=location.hash.slice(1).split("?");
  const section=decodeURIComponent(name||"Onboarding");
  return {section:section==="Settings"?"Engine":section,record:new URLSearchParams(query).get("record")};
}
let selected = route().section, snap = {}, statusData = {};
let dirty=false;
let renderGeneration=0, lastStatusAt=0;
const drafts=new Map();
function recordLink(id){location.hash=encodeURIComponent(selected)+"?record="+encodeURIComponent(id);}
const byId = id => document.getElementById(id);
const node = (tag, text, cls) => {const n=document.createElement(tag); if(text!=null)n.textContent=String(text); if(cls)n.className=cls; return n;};
let noticeTimer;
function notice(text){
  clearTimeout(noticeTimer);
  const box=byId("message");
  box.textContent=text;
  if(text)noticeTimer=setTimeout(()=>{if(box.textContent===text)box.textContent="";},10000);
}
const readErrors=new Map();
function readStatus(source,generation,error){
  if(generation!==renderGeneration)return;
  if(error)readErrors.set(source,error.message);
  else readErrors.delete(source);
  byId("readError").textContent=readErrors.get("view")||readErrors.get("projects")||"";
}
async function api(path, options) {
  let r,v;
  try{r=await fetch(path,options);v=await r.json();}
  catch(e){
    if(!(e instanceof TypeError))throw e;
    throw new TypeError(options?.method==="POST"?
      "Could not confirm the request. Reconnect and check before trying again.":
      "Cannot reach Supervisor. If it restarted, open a new operator link.");
  }
  if(!r.ok)throw Error(v.error || r.statusText); return v;
}
async function act(action,data={}) {
  try {
    const session=await api("/api/session");
    const request_id=crypto.randomUUID().replaceAll("-","");
    const options={method:"POST",headers:{"Content-Type":"application/json","X-Supervisor-CSRF":session.csrf},body:JSON.stringify({action,data,request_id,queue:selected==="Onboarding"})};
    if(action==="department-prompt"&&new TextEncoder().encode(options.body).length>65536)
      throw Error("Prompt is too large for a single save. Shorten the text and try again.");
    let v;
    try { v=await api("/api/control",options); }
    catch(e){if(!(e instanceof TypeError))throw e;v=await api("/api/control",options);}
    workspaceRead=null;
    if(action!=="queue-auto")dirty=false;
    lastPaint="";
    if(["settings","provider-connections"].includes(action))notice("Saved");
    else if(["infrastructure","infrastructure-installation","local-plan","queue-auto","queue-submit","submit","clarify","approve","decision-options","department-prompt"].includes(action))notice("");
    else notice(action==="connection-test"?"Connection check queued.":"Request recorded");
    await refresh(); return v;
  } catch(e){byId("message").textContent=e.message; throw e;}
}
function panel(title) {const p=node("article",null,"panel");p.append(node("h3",title));byId("content").append(p);return p;}
function button(p,label,fn){const b=node("button",label,"secondary");b.onclick=()=>Promise.resolve().then(fn).catch(e=>byId("message").textContent=e.message);p.append(b);}
function details(p,label,value) {
  const d=node("details",null,"details-panel");d.append(node("summary",label));
  d.append(node("pre",JSON.stringify(value,null,2)));p.append(d);
}
function rows(title,items,formatter) {
  const p=panel(title);
  if(!items || !items.length){p.append(node("p","No records available."));return p;}
  const filter=node("input");filter.placeholder="Filter records";filter.setAttribute("aria-label","Filter "+title);
  const filterKey="supervisor-filter:"+selected+":"+title;
  try{filter.value=localStorage.getItem(filterKey)||"";}catch(e){}
  const list=node("div");p.append(filter,list);
  function show(){
    list.replaceChildren();
    const q=filter.value.toLowerCase();
    for(const item of items){
      const label=formatter?formatter(item):item.id || item.title || "Record";
      if(!q || JSON.stringify(item).toLowerCase().includes(q))details(list,label,item);
    }
  }
  filter.oninput=()=>{try{localStorage.setItem(filterKey,filter.value);}catch(e){}show();};show();
  return p;
}
async function operatorPost(path,data){
  const session=await api("/api/session");
  return api(path,{method:"POST",headers:{"Content-Type":"application/json","X-Supervisor-CSRF":session.csrf},body:JSON.stringify(data)});
}
let approvalFollow=null;
async function approveProject(active,data){
  if(approvalFollow)return;
  const follow=approvalFollow={};
  const current=()=>approvalFollow===follow&&selected==="Onboarding";
  try{
    const result=await act("approve",data);
    if(!current())return;
    if(!active?.workspace||active.intake_id!==data.intake_id){
      notice("This dashboard service needs a restart for automatic project switching. Use the workspace picker after approval.");
      return;
    }
    if(result.id){
      const query=new URLSearchParams({workspace:active.workspace,intake:data.intake_id,job:result.id});
      while(current()){
        const job=await api("/api/approval-status?"+query);
        if(!current())return;
        if(job.state==="completed")break;
        if(!["starting","running"].includes(job.state)){
          notice("Approval did not finish. Check the onboarding job before continuing.");
          await refresh();return;
        }
        await new Promise(resolve=>setTimeout(resolve,1500));
      }
    }else if(result.state!=="approved"||result.intake_id!==data.intake_id)return;
    if(!current())return;
    await openWorkspace(active.workspace,current);
  }finally{if(approvalFollow===follow)approvalFollow=null;}
}

async function openWorkspace(id,current=null){
  const select=byId("projectPicker");
  if(select.disabled)return;
  const leave=()=>!(dirty||drafts.size)||confirm("Switch projects and discard unsaved form edits?");
  if(!current&&!leave())return;
  select.disabled=true;
  try{
    notice("Opening workspace…");
    const r=await operatorPost("/api/workspace",{id});
    if(current&&!current())return;
    if(!r.url&&id==="browse")return;
    if(r.url&&!/^http:\/\/127\.0\.0\.1:\d+\/#operator=[\w-]+$/.test(r.url))throw Error("Invalid workspace link");
    if(current&&!leave())return;
    if(r.url)location.assign(r.url+"&view=Supervisor");
    else location.hash="Supervisor";
  }finally{
    select.disabled=false;
    if(byId("message").textContent==="Opening workspace…")notice("");
  }
}

async function projects(){
  const select=byId("projectPicker");
  if(!select||select.disabled||document.activeElement===select)return;
  const list=await api("/api/workspaces");
  if(!list.projects||select.disabled||document.activeElement===select)return;
  const signature=JSON.stringify(list);
  if(select.signature===signature)return;
  select.signature=signature;
  select.replaceChildren();
  const option=(id,label)=>{const o=node("option",label);o.value=id;select.append(o);};
  for(const p of list.projects){
    const duplicate=list.projects.some(other=>other.id!==p.id&&other.name===p.name);
    option(p.id,p.name+(duplicate?" · "+p.anchor+" · "+p.id.slice(0,5):""));
  }
  option("browse","Open control folder…");
  select.value=list.current;
  select.title=select.selectedOptions[0]?.textContent||"Choose project";
  select.onchange=async()=>{
    approvalFollow=null;
    try{await openWorkspace(select.value);}
    catch(e){byId("message").textContent=e.message;}
    finally{select.value=list.current;}
  };
}

function nav() {
  const n=byId("navigation");
  if(n.dataset.page===selected)return;
  const picker=byId("projectPicker").parentElement;
  n.dataset.page=selected;n.replaceChildren();
  n.append(node("div","This computer","nav-label"));
  const icons=["◈","▤","⚙","☵","▦","⌘","✓","▥"];
  sections.forEach((s,i)=>{
    if(s==="Supervisor Chat")n.append(node("div","Workspace","nav-label nav-group"),picker);
    const b=node("button",null,"nav-button"+(s===selected?" selected":""));
    b.append(node("span",icons[i]),document.createTextNode(s));
    if(s===selected)b.setAttribute("aria-current","page");
    b.onclick=()=>{location.hash=s;};n.append(b);
  });
}
let lastPaint="",polling=false;
function paintSignature(value){
  return JSON.stringify(value,(key,item)=>key==="observed_at"?undefined:item);
}
// Finish asynchronous reads before touching the visible view. Synchronous edits
// then paint together. Keep the same DOM on ticks with no meaningful change.
function beginView(generation,model){
  if(generation!==renderGeneration||dirty)return false;
  const root=byId("content"), key=JSON.stringify([selected,route().record,selected==="Infrastructure"?[infraResource,infraTab]:null]);
  const signature=paintSignature([key,model]);
  const same=root.dataset.view===key;
  if(same&&signature===lastPaint)return false;
  const active=document.activeElement;
  if(same&&root.contains(active)&&active.matches("input,textarea,select")&&!active.dataset?.chat)return false;
  const panels=new Map();
  if(same)for(const d of root.querySelectorAll("details"))panels.set(d.querySelector("summary")?.textContent,d.open);
  const offsets=same?[...root.querySelectorAll(".table-scroll,.infra-layout aside")].map(el=>[el.scrollTop,el.scrollLeft]):[];
  const previous=same&&root.querySelector(".agent-thread");
  const scroll=previous?previous.scrollTop:null;
  const position=window.scrollY;
  const focused=same&&root.contains(active)&&active.matches("button,summary")?active.textContent:null;
  root.dataset.view=key;lastPaint=signature;
  root.replaceChildren();
  queueMicrotask(()=>{
    if(generation!==renderGeneration||!same)return;
    for(const d of root.querySelectorAll("details")){
      const label=d.querySelector("summary")?.textContent;
      if(panels.has(label))d.open=panels.get(label);
    }
    root.querySelectorAll(".table-scroll,.infra-layout aside").forEach((el,i)=>{
      if(offsets[i])[el.scrollTop,el.scrollLeft]=offsets[i];
    });
    const chat=root.querySelector(".agent-thread");
    if(chat&&scroll!==null)chat.scrollTop=scroll;
    if(focused)[...root.querySelectorAll("button,summary")].find(el=>el.textContent===focused)?.focus({preventScroll:true});
    if(window.scrollY!==position)window.scrollTo({top:position,behavior:"instant"});
  });
  return true;
}
async function poll(){
  if(!operatorReady||document.hidden||polling||(dirty&&selected!=="Onboarding"))return;
  polling=true;
  try{await refresh();}finally{polling=false;}
}
function referenceList(value){
  const refs=[];
  let field="",quoted=false;
  for(let i=0;i<value.length;i++){
    const ch=value[i];
    if(ch==='"'){
      if(quoted&&value[i+1]==='"'){field+='"';i++;}
      else quoted=!quoted;
    }else if((ch===","||ch==="\n")&&!quoted){
      if(field.trim())refs.push(field.trim());
      field="";
    }else field+=ch;
  }
  if(quoted)throw Error("Close the quotation mark around the reference.");
  if(field.trim())refs.push(field.trim());
  return refs;
}

// A sprint snapshot already includes the validated project projection. Share
// concurrent reads, but never reuse a settled promise for another poll.
let workspaceRead=null;
async function workspaceView(){
  if(workspaceRead)return workspaceRead;
  const read=(async()=>{
    const view=await api("/api/snapshot");
    if(view.sprint_position&&!view.stale&&!view.sprint_position.final&&
        !view.release_ready&&!view.completion&&!view.blocker?.user_request&&
        !["completed","delivered"].includes(view.status)){
      return [{progress:view,source:view.project},view];
    }
    // Preserve live delivery validation, full owner requests and legacy fields.
    return [await api("/api/status"),view];
  })();
  workspaceRead=read;
  try{return await read;}finally{if(workspaceRead===read)workspaceRead=null;}
}

async function refresh(){
  const generation=++renderGeneration;
  try {
    const globalPage=["Onboarding","Infrastructure","Engine"].includes(selected);
    const data=globalPage?[selected==="Onboarding"?await api("/api/onboarding"):{},{}]:
      await workspaceView();
    if(generation!==renderGeneration)return;
    [statusData,snap]=data;
    projects().then(()=>readStatus("projects",generation),e=>readStatus("projects",generation,e));
    lastStatusAt=Date.now()/1000;

    const progress=statusData.progress||{};
    if(selected!=="Infrastructure")byId("freshness").textContent=selected==="Engineering Teams"?"Design the workflow for future projects on this computer.":selected==="Onboarding"?
      "Onboarding may take several minutes. Some issues may need your approval below.":
      [globalPage?"This computer":statusData.source||"Local project",
      globalPage?null:progress.status||"Not running",
      progress.cycle!=null?"Cycle "+progress.cycle:null,"Updated "+new Date().toLocaleTimeString(),
      snap.stale?"Records stale":null].filter(Boolean).join(" · ");
    // A different tab may have started onboarding while this form was being edited.
    if(selected==="Onboarding"&&statusData.queue?.length){
      const draft=drafts.get(selected);
      const composer=(draft||byId("content")).querySelector(".project-composer");
      if(composer){
        if((draft||dirty)&&!composer.querySelector(".project-send").disabled)drafts.set("new-project",composer);
        composer.remove();drafts.delete(selected);dirty=false;
      }
    }
    if(!dirty){
      if(drafts.has(selected)){
        const fragment=drafts.get(selected);drafts.delete(selected);
        nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;
        lastPaint="";delete byId("content").dataset.view;byId("content").replaceChildren(fragment);dirty=true;
      } else await render(generation);
    }
    if(generation!==renderGeneration)return;
    if(dirty && selected==="Onboarding"){
      const card=byId("onboarding-progress");
      if(card)onboardingProgress(statusData.intake||{},statusData.jobs,card);
    }
    readStatus("view",generation);
    const record=route().record;
    if(record && selected==="Engineering Teams"){
      const evidence=await api("/api/evidence/"+encodeURIComponent(record));
      if(generation!==renderGeneration)return;
      const old=byId("content").querySelector("[data-evidence-panel]");
      if(old&&old.signature===paintSignature(evidence))return;
      old?.remove();
      const p=panel("Evidence "+record);p.signature=paintSignature(evidence);p.dataset.evidencePanel="true";details(p,"Candidate evidence",evidence);
    }
  }catch(e){readStatus("view",generation,e);}
}
for(const event of ["input","change"])byId("content").addEventListener(event,e=>{
  if(e.target.dataset.prompt||e.target.dataset.autoTask||e.target.dataset.chat||e.target.type==="search")return;
  dirty=true;
});
window.addEventListener("hashchange",()=>{
  approvalFollow=null;
  notice("");
  if(dirty){
    const fragment=document.createDocumentFragment();
    while(byId("content").firstChild)fragment.append(byId("content").firstChild);
    drafts.set(selected,fragment);
  }
  dirty=false;lastPaint="";selected=route().section;
  if(sections.includes(selected)&&byId("navigation").dataset.page!==selected){
    nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;
    byId("freshness").textContent="Loading "+selected+"…";
    const content=byId("content");delete content.dataset.view;content.replaceChildren();
  }
  refresh();
});
let operatorReady=false;
async function startOperatorSession(){
  const params=new URLSearchParams(location.hash.slice(1));
  const capability=params.get("operator");
  if(capability){
    selected=["Supervisor","Infrastructure","Independent QA","Engine","Engineering Teams"].includes(params.get("view"))?params.get("view"):"Onboarding";
    history.replaceState(null,"",location.pathname+"#"+encodeURIComponent(selected));
    try{
      const response=await fetch("/api/bootstrap",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({capability})});
      if(!response.ok)throw Error("Operator link expired or already used. Request a new operator link.");
    }catch(error){byId("message").textContent=error instanceof TypeError?"Cannot reach Supervisor. Open a new operator link.":error.message;return;}
  }
  try{await api("/api/session");}
  catch(error){byId("message").textContent="Open a new operator link using supervisor.py operator-link.";return;}
  operatorReady=true;
  byId("refresh").onclick=()=>{notice("");return refresh();};
  await refresh();
}
startOperatorSession();
setInterval(poll,15000);
setInterval(()=>{
  if(!document.hidden && selected==="Onboarding")updateIntakeTime();
  if(!document.hidden&&selected==="Infrastructure"&&byId("content").dataset.pollInfra){
    for(const elapsed of byId("content").querySelectorAll("[data-job-started]"))
      elapsed.textContent="Elapsed "+duration(Math.max(0,Date.now()/1000-elapsed.dataset.jobStarted));
    poll();
  }
},1000);
let readingQA=false;
setInterval(async()=>{
  if(!operatorReady||document.hidden||selected!=="Independent QA"||readingQA||!byId("content").querySelector(".qa-live"))return;
  readingQA=true;
  try{await qaView(renderGeneration);}
  catch(e){byId("message").textContent=e.message;}
  finally{readingQA=false;}
},4000);
/* Operations views */
function badge(value) {
  const s=value==="owner_checked"?"OWNER CHECKED":String(value||"unknown").replaceAll("_"," ");
  return node("span",s,"status-pill "+(/fail|block|regress|stop/i.test(s)?"bad":/owner checked|deliver|accept|pass|ready|verified/i.test(s)?"good":""));
}
function latestOnboardingJob(jobs=[]) {
  return jobs.find(j=>["submit","clarify","approve","retry-review","decision-options","auto-plan","local-plan"].includes(j.operation));
}
function duration(seconds) {
  const total=Math.max(0,Math.floor(seconds));
  return [Math.floor(total/3600),Math.floor(total/60)%60,total%60]
    .map(n=>String(n).padStart(2,"0")).join(":");
}
function updateIntakeTime() {
  const clock=byId("intake-time");
  if(!clock)return;
  const now=Date.now()/1000;
  const {created,finished,step,observed}=clock.dataset;
  const stale=!finished && now-Math.min(lastStatusAt,Number(observed))>45;
  const end=finished?Number(finished):stale?Math.min(lastStatusAt,Number(observed)):now;
  clock.textContent=(finished?"Duration ":stale?"Last confirmed elapsed ":"Elapsed ")+duration(end-created);
  const detail=byId("intake-activity");
  detail.textContent=stale?"Status unavailable · waiting for an update":
    step?"Last step change "+duration(now-step)+" ago":"";
  detail.classList.toggle("stale",stale);
}
function onboardingStage(intake,job) {

  const running=["starting","running"].includes(job?.state);
  const failed=["failed","interrupted"].includes(job?.state);
  const preparing=job?.operation==="submit" && job.intake_id && job.intake_id!==intake.intake_id;
  const steps={source:[1,"Inspecting source and context"],draft:[2,"Drafting project contract"],
    updating:[3,"Checking the saved review and source"],amending:[3,"Applying your answers to the plan"],
    rechecking:[3,"Rechecking changed source or context"],options:[3,"Preparing choices for your review"],
    correcting:[3,"Correcting the independent review form"],checks:[3,"Checking scope and acceptance criteria"],revising:[3,"Revising the draft after review"]};
  const phases={clarification:[3,intake.auto_pending?"Preparing automatic planning choices":"Your answers are needed"],review:[4,"Ready for your review"],
    approved:[5,"Onboarding complete"]};
  let [value,label]=phases[intake.phase] || steps[intake.step] || [0,"Ready to start"];
  if(!running&&intake.planning_only&&intake.phase==="review")return {value:4,label:"Planning only · Local execution excluded",preparing,running,stopped:false,failed:false};
  if(preparing && (running||failed)) [value,label]=[0,"Preparing project"];
  else if(running && job.operation==="approve") [value,label]=[4,"Applying approval"];
  else if(running && job.operation==="decision-options") [value,label]=[3,"Preparing choices for your review"];
  else if(running && job.operation==="local-plan") [value,label]=[3,"Reviewing proposed local execution"];
  else if(running && job.operation==="auto-plan") [value,label]=[3,"Checking the recommended plan"];
  else if(running && job.operation==="clarify" && intake.current_review_sha256 &&
          (intake.phase!=="investigating" || value<3)) [value,label]=[3,"Updating your existing review"];
  else if(running && intake.phase!=="investigating") [value,label]=[1,"Preparing review"];
  else if(intake.phase==="error" && !intake.step) label="Preparing review";
  if(!preparing && intake.review_pass && intake.review_limit && ["checks","revising"].includes(intake.step))
    label+=" · Pass "+intake.review_pass+" of "+intake.review_limit;
  const stopped=failed || (!running && intake.phase==="error");
  if(stopped){
    if(job?.operation==="approve") [value,label]=[4,"Approval did not complete"];
    label="Stopped · "+label;
  }
  return {value,label,preparing,running,stopped,failed};
}
function onboardingProgress(intake,jobs=[],card=null) {
  const job=latestOnboardingJob(jobs);
  const {value,label,preparing,running,stopped,failed}=onboardingStage(intake,job);
  const signature=paintSignature([intake,job]);
  if(card&&card.signature===signature){
    const clock=byId("intake-time");
    if(clock)clock.dataset.observed=statusData.observed_at??lastStatusAt;
    updateIntakeTime();return;
  }
  const p=card||panel("Onboarding");p.signature=signature;
  p.id="onboarding-progress";
  if(card)p.replaceChildren(node("h3","Onboarding"));
  const status=node("div",null,"intake-status");
  status.setAttribute("role","status");
  status.append(node("span",label),node("span",value+" of 5 stages"));
  const bar=node("progress",null,"progress"+(stopped?" break-fix":""));
  bar.max=5;bar.value=value;
  bar.setAttribute("aria-label","Onboarding progress");
  bar.setAttribute("aria-valuetext",label+" · "+value+" of 5 stages");
  p.append(status,bar);
  if(Number.isFinite(job?.created) && (running || Number.isFinite(job.finished))){
    const line=node("div",null,"intake-timing");
    const clock=node("span"), detail=node("span");
    clock.id="intake-time";clock.setAttribute("role","timer");
    clock.dataset.created=job.created;
    clock.dataset.observed=statusData.observed_at??lastStatusAt;
    if(!running)clock.dataset.finished=job.finished;
    else if(!preparing && intake.phase==="investigating" && intake.step_started>=job.created)
      clock.dataset.step=intake.step_started;
    detail.id="intake-activity";
    line.append(clock,detail);p.append(line);
    updateIntakeTime();
  }
  if(stopped)p.append(node("p",job?.error||job?.reconciliation||intake.error||"Check the latest job for details.","intake-error"));
}
function stats(entries) {
  const box=node("section",null,"stat-grid");
  for(const [label,value,caption] of entries){
    const card=node("article",null,"stat-card");
    card.append(node("div",label,"stat-label"),node("strong",value??"—"),node("small",caption||"Current project"));
    box.append(card);
  }
  byId("content").append(box);
}
function table(title,items,columns,open) {
  const p=panel(title), list=Array.isArray(items)?items:[];
  const bar=node("div",null,"table-tools"), search=node("input");
  search.type="search"; search.placeholder="Search "+title.toLowerCase(); search.setAttribute("aria-label",search.placeholder);
  const key="supervisor-query:"+selected+":"+title;
  try{search.value=localStorage.getItem(key)||"";}catch(e){}
  const count=node("small"), body=node("div",null,"table-scroll"), pages=node("div",null,"pagination");
  bar.append(search,count);p.append(bar,body,pages);
  let page=0;
  function draw(){
    const filtered=list.filter(x=>JSON.stringify(x).toLowerCase().includes(search.value.toLowerCase()));
    const size=15, max=Math.max(1,Math.ceil(filtered.length/size));page=Math.min(page,max-1);
    count.textContent=filtered.length+(filtered.length===1?" record":" records");
    body.replaceChildren();pages.replaceChildren();
    if(!filtered.length){body.append(node("p","No matching records.","empty-state"));return;}
    const t=node("table"), head=node("thead"), hr=node("tr"), tb=node("tbody");
    for(const [label] of columns)hr.append(node("th",label));
    if(open)hr.append(node("th","Details"));
    head.append(hr);t.append(head,tb);body.append(t);
    for(const row of filtered.slice(page*size,(page+1)*size)){
      const tr=node("tr");
      for(const [,fn] of columns){
        const td=node("td"), v=fn(row);
        if(v instanceof Node)td.append(v);else td.textContent=v==null?"—":String(v);
        tr.append(td);
      }
      if(open){const td=node("td");button(td,"View",()=>open(row));tr.append(td);}
      tb.append(tr);
    }
    if(max>1){
      const prev=node("button","Previous","secondary"), next=node("button","Next","secondary");
      prev.disabled=page===0;next.disabled=page===max-1;
      prev.onclick=()=>{page--;draw();};next.onclick=()=>{page++;draw();};
      pages.append(prev,node("small",(page+1)+" / "+max),next);
    }
  }
  search.oninput=()=>{page=0;try{localStorage.setItem(key,search.value);}catch(e){}draw();};draw();
  return p;
}
function inspectRow(row){
  const d=node("dialog",null,"record-dialog"), h=node("h2",row.id||row.title||"Record");
  d.append(h);
  const dl=node("dl",null,"record-fields");
  for(const [k,v] of Object.entries(row)){
    dl.append(node("dt",k.replaceAll("_"," ")),node("dd",typeof v==="object"?JSON.stringify(v,null,2):v??"—"));
  }
  d.append(dl);button(d,"Close",()=>d.close());document.body.append(d);
  d.onclose=()=>d.remove();d.showModal();
}
function readable(value){
  if(typeof value!=="string")return value||"";
  try{
    const parsed=JSON.parse(value);
    if(parsed && typeof parsed==="object" && !Array.isArray(parsed))
      return [parsed.feature,parsed.expected||parsed.input].filter(Boolean).join(" · ")||value;
  }catch(e){}
  if(value.startsWith("{")){
    const extract=key=>{
      const match=value.match(new RegExp('"'+key+'"\\s*:\\s*("(?:[^"\\\\]|\\\\.)*")'));
      try{return match?JSON.parse(match[1]):"";}catch(e){return "";}
    };
    const summary=[extract("feature"),extract("expected")||extract("input")].filter(Boolean).join(" · ");
    if(summary)return summary;
  }
  return value;
}
const colId=["ID",r=>r.id], colTitle=["Description",r=>readable(r.title||r.text||r.summary)], colStatus=["Status",r=>badge(r.status)];
function projectSummary(panel,summary){
  const {objective,delivery,outcomes,authority}=summary;
  panel.append(node("p",objective,"review-objective"));
  if(delivery.form)panel.append(node("p",[delivery.form,...(delivery.targets||[])].join(" \u00b7 ")));
  const details=node("details",null,"details-panel"),list=node("ul");
  details.append(node("summary","What the build must do ("+outcomes.length+")"),list);
  for(const outcome of outcomes)list.append(node("li",outcome));
  panel.append(details);
  const scope=authority.editable_paths||[];
  if(scope.length)panel.append(node("p","Editable scope \u00b7 "+scope.map(path=>path==="."?"Project folder":path).join(", ")));
  if(authority.excluded_paths?.length)panel.append(node("p","Excluded \u00b7 "+authority.excluded_paths.join(", ")));
  for(const key of ["external_actions","destructive_actions"]){
    for(const entry of authority[key]||[])panel.append(node("strong",
      (key==="external_actions"?"External action":"Destructive action")+" \u00b7 "+entry.operation+" "+entry.target));
  }
}

function reviewDecisions(plan,intake){
  const questions=intake.questions?.length?intake.questions:[intake.question];
  const suggestions=intake.decisions;
  const form=node("form",null,"review-decisions");
  if(suggestions){
    form.append(node("p","The onboarding agent recommends one answer per decision. Change any selection before sending."));
  }else{
    plan.append(node("p",intake.decision_error||"This saved review has no suggested answers yet."));
    button(plan,"Ask the onboarding agent for options",()=>act("decision-options",{
      intake_id:intake.intake_id,reviewed_sha256:intake.current_review_sha256}));
  }
  const answers=questions.map((question,index)=>{
    const suggestion=suggestions?.[index];
    const title=suggestion?.question||question;
    const choices=suggestion?[suggestion.recommended,...suggestion.alternatives]:[];
    const group=node("fieldset"),legend=node("legend");
    legend.append(node("span",index+1,"decision-index"),document.createTextNode(title));
    group.append(legend);
    if(title!==question){
      const context=node("details");
      context.append(node("summary","Why this came up"),node("p",question));
      group.append(context);
    }
    if(suggestion)group.append(node("p",suggestion.reason,"decision-reason"));
    const custom=node("textarea");
    custom.placeholder="Describe your preference without passwords or keys";
    custom.setAttribute("aria-label","Custom answer for "+title);
    custom.hidden=!!suggestion;custom.required=!suggestion;
    custom.oninput=()=>custom.setCustomValidity("");
    const options=[...choices,"Write my own answer"].map((label,i)=>{
      const row=node("label",null,"decision-option"),radio=node("input");
      radio.type="radio";radio.name="decision-"+index;radio.value=String(i);
      radio.checked=i===0;
      radio.onchange=()=>{
        custom.hidden=i!==choices.length;
        custom.required=!custom.hidden;
        custom.setCustomValidity("");
        if(!custom.hidden)custom.focus();
      };
      row.append(radio,node("span",label));
      if(suggestion&&i===0)row.append(node("small","Recommended"));
      if(suggestion)group.append(row);
      return radio;
    });
    group.append(custom);form.append(group);
    return ()=>{
      const i=options.findIndex(r=>r.checked);
      if(i===choices.length&&!custom.value.trim()){
        custom.setCustomValidity("Enter your answer or select an option.");
        custom.reportValidity();
        return null;
      }
      return (index+1)+". "+(choices[i]??custom.value.trim());
    };
  });
  const extra=node("details"),notes=node("textarea");
  notes.setAttribute("aria-label","Other corrections");
  extra.append(node("summary","Add other corrections (optional)"),notes);
  const send=node("button","Send answers for review","primary");
  send.type="submit";
  const notice=node("p","Supervisor will update the plan for your review. This does not approve the project, start work or grant access.");
  const error=node("p",null,"intake-error");error.setAttribute("role","alert");
  form.append(extra,notice,send,error);
  form.onsubmit=async event=>{
    event.preventDefault();
    if(send.disabled)return;
    const lines=answers.map(read=>read());
    if(lines.includes(null)||!lines.length)return;
    if(notes.value.trim())lines.push("Other corrections\n"+notes.value.trim());
    send.disabled=true;error.textContent="";
    try{
      await act("clarify",{intake_id:intake.intake_id,reviewed_sha256:intake.current_review_sha256,
        answer:"Planning preferences only. No new permissions. Answers to the current review, in order\n"+lines.join("\n")});
    }catch(e){send.disabled=false;error.textContent=e.message;}
  };
  plan.append(form);
}
function autoMode(parent,item){
  const label=node("label",null,"auto-mode"),box=node("input");
  box.type="checkbox";box.checked=item?.auto===true;
  label.append(box,node("strong","Auto mode"));parent.append(label);
  if(item){
    box.dataset.autoTask=item.intake_id;
    box.setAttribute("aria-label","Auto mode for "+item.name);
    box.onchange=async()=>{
      box.disabled=true;
      try{await act("queue-auto",{intake_id:item.intake_id,enabled:box.checked});}
      catch(e){box.checked=!box.checked;}
      finally{box.disabled=false;}
    };
  }
  return box;
}
function projectComposer(){
  const p=panel("Start a new project");
  if(drafts.has("new-project")){
    p.append(drafts.get("new-project"));drafts.delete("new-project");dirty=true;
    return;
  }
  const form=node("form",null,"project-composer"),sessionId=crypto.randomUUID().replaceAll("-","");
  form.setAttribute("aria-label","Start a new project");
  const projectName=node("input",null,"project-name"),objective=node("textarea",null,"project-objective");
  projectName.placeholder="Project name";projectName.maxLength=80;
  objective.placeholder="What would you like to build?";objective.rows=3;
  for(const field of [projectName,objective]){
    field.required=true;field.setAttribute("aria-label",field.placeholder);
    const prompt=field===projectName?"Enter a project name.":"Describe what you want to build.";
    field.oninput=()=>field.setCustomValidity(field.value&&!field.value.trim()?prompt:"");
  }
  projectName.onkeydown=e=>{
    if(e.key==="Enter"&&!e.isComposing){e.preventDefault();objective.focus();}
  };
  const tools=node("div",null,"project-tools"),plus=node("button","+","project-plus");
  const options=node("div",null,"project-options form-grid");
  options.id="project-options";
  plus.type="button";plus.title="Project options";
  plus.setAttribute("aria-label",plus.title);plus.setAttribute("aria-controls",options.id);
  function expand(open){
    options.hidden=!open;plus.setAttribute("aria-expanded",String(open));
  }
  expand(false);
  plus.onclick=()=>expand(options.hidden);
  form.onkeydown=e=>{
    if(e.key==="Escape"&&!options.hidden){e.preventDefault();expand(false);plus.focus();}
  };
  const locationField=node("input"),references=node("textarea"),attachments=node("input"),target=node("select");
  for(const [value,label] of [["","No additional target"],["windows","Windows"],["linux","Linux"],["any","Any platform"]]){
    const option=node("option",label);option.value=value;target.append(option);
  }
  references.placeholder="Separate paths or URLs with commas or new lines. Quote a path that contains a comma.";
  references.rows=2;
  references.oninput=()=>{
    try{referenceList(references.value);references.setCustomValidity("");}
    catch(e){references.setCustomValidity(e.message);}
  };
  references.oninvalid=()=>expand(true);
  attachments.type="file";attachments.multiple=true;
  for(const [title,input] of [["Local root or GitHub repository URL",locationField],["Requested application target",target],
                             ["Reference paths or URLs",references],["Supporting files",attachments]]){
    const label=node("label",title);label.append(input);options.append(label);
  }
  const count=node("span",null,"project-option-count");
  options.oninput=()=>{
    const used=[locationField.value.trim(),target.value,references.value.trim(),attachments.files.length].filter(Boolean).length;
    count.textContent=used?String(used):"";
    plus.title=used?"Project options ("+used+" selected)":"Project options";
  };
  plus.append(count);tools.append(plus);
  const qaLabel=node("label",null,"auto-mode"),independent=node("input");
  independent.type="checkbox";independent.checked=true;
  qaLabel.append(independent,node("strong","Independent QA"));tools.append(qaLabel);
  qaLabel.title="Require independent verification before delivery. Leave off for an unverified local build.";
  const auto=autoMode(tools);
  auto.title="Use recommended planning choices. Only you can approve and start work.";
  const submit=node("button","↑","project-send");
  submit.type="submit";submit.title="Submit project (Enter)";submit.setAttribute("aria-label","Submit project");
  tools.append(submit);form.append(projectName,objective,tools,options);p.append(form);
  objective.title="Enter to send, Shift+Enter for a new line";
  objective.onkeydown=e=>{
    if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){
      e.preventDefault();if(!e.repeat&&!submit.disabled)form.requestSubmit(submit);
    }
  };
  form.onsubmit=async e=>{
    e.preventDefault();
    if(submit.disabled)return;
    submit.focus();submit.disabled=true;
    try{
      const refs=referenceList(references.value);
      const session=await api("/api/session"),uploads=[];
      for(const file of attachments.files){
        uploads.push(await api("/api/intake-attachment",{method:"POST",headers:{"X-Supervisor-CSRF":session.csrf,"X-Onboarding-Session":sessionId,"X-Attachment-Name":encodeURIComponent(file.name)},body:file}));
      }
      await act("queue-submit",{session_id:sessionId,auto:auto.checked,independent_qa:independent.checked,project_name:projectName.value.trim(),objective:objective.value,
        ...(locationField.value?{location:locationField.value}:{}),...(target.value?{target_platform:target.value}:{}),
        references:refs,attachments:uploads});
    }catch(e){byId("message").textContent=e.message;submit.disabled=false;}
  };
}
async function render(generation){
  if(!sections.includes(selected))selected="Onboarding";
  if(byId("navigation").dataset.page!==selected){
    nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;
  }
  if(selected==="Engine")return settingsView(generation);
  if(selected==="Infrastructure")return infrastructureView(generation);
  if(!statusData.compatibility_notice){
    if(selected==="Independent QA")return qaView(generation);
    if(selected==="KPIs")return kpiView(generation);
  }
  const workflow=selected==="Engineering Teams"&&!statusData.compatibility_notice?await api("/api/engineering-workflow"):null;
  const prompts=selected==="Supervisor"&&snap.sprint_position?await api("/api/department-prompts"):null;
  if(generation!==renderGeneration)return;
  const model=selected==="Onboarding"?[statusData.intake,statusData.jobs,statusData.queue,statusData.compatibility_notice]:
    [workflow?.revision,workflow?.model,prompts?.revision,snap,statusData.progress===snap?null:statusData.progress,statusData.completion,statusData.compatibility_notice,statusData.intake?.error];
  if(!beginView(generation,model)){
    const card=byId("onboarding-progress");
    if(selected==="Onboarding"&&card)onboardingProgress(statusData.intake||{},statusData.jobs,card);
    return;
  }
  const m=snap.metrics||{};
  if(statusData.compatibility_notice){
    const compatibility=panel("Compatible release required");
    compatibility.append(node("p",statusData.compatibility_notice));
    if(statusData.legacy_status)compatibility.append(node("p","Recorded legacy state: "+statusData.legacy_status));
    return;
  }
  if(selected==="Onboarding"){
    const intake=statusData.intake||{};
    const deciding=intake.phase==="clarification"&&!!intake.current_review_sha256;
    const busy=["starting","running"].includes(latestOnboardingJob(statusData.jobs)?.state);
    const queue=statusData.queue||[],active=queue[0];
    const resolving=deciding&&!busy&&active?.auto;
    if(!active&&!busy)projectComposer();
    onboardingProgress(intake,statusData.jobs);
    if(active){
      const p=panel("Onboarding queue");
      const list=node("ol",null,"onboarding-queue");
      queue.forEach((item,index)=>{
        const row=node("li");
        row.append(node("strong",item.name),node("span",index?"Waiting · "+index+" ahead":"Current"));
        if(index||!["review","approved","error"].includes(intake.phase))autoMode(row,item);
        list.append(row);
      });
      p.append(list);
      if(queue.length>1)p.append(node("p","The next project starts after approval. Each project has its own workspace and review."));
      if(!busy&&deciding&&active.notice)p.append(node("p",active.notice));
      if(!busy&&statusData.can_set_aside){
        button(p,"Set failed task aside",()=>confirm("Keep the failed records and continue to the next project?")&&
          act("queue-set-aside",{intake_id:active.intake_id}));
      }
    }
    if(intake.current_review_sha256){
      const count=intake.questions?.length||1;
      const plan=panel(deciding&&!busy&&!resolving?count+(count===1?" decision":" decisions")+" to review · "+intake.project_name:"Project review");
      if(deciding)plan.append(node("p",intake.objective,"review-objective"));
      if(intake.phase==="review"&&intake.summary)projectSummary(plan,intake.summary);
      if(intake.auto_answers?.length){
        plan.append(node("h4","Auto mode suggestions for your review"));
        for(const row of intake.auto_answers)plan.append(node("p",row.question+" "+row.preference));
      }
      const link=node("a","Open contract review");link.href="/api/intake-review?queue=1&intake_id="+encodeURIComponent(intake.intake_id)+"&sha256="+encodeURIComponent(intake.current_review_sha256);
      link.target="_blank";link.rel="noopener";link.className="review-link";plan.append(link);
      const identity=node("details",null,"review-identity");
      identity.append(node("summary","Review fingerprint"),node("p",intake.current_review_sha256));plan.append(identity);
      if(resolving)plan.append(node("p","Auto mode will apply planning defaults and send the revision for checking. Turn it off to answer manually."));
      if(deciding&&!busy&&!resolving)reviewDecisions(plan,intake);
      if(intake.phase==="review"&&!busy&&intake.planning_only){
        plan.append(node("p","This draft excludes local execution. No approval was recorded. Request a new review that proposes local development after approval. All other restrictions stay in place."));
        button(plan,"Request local execution plan",()=>act("local-plan",{intake_id:intake.intake_id,reviewed_sha256:intake.current_review_sha256}));
      }else if(intake.phase==="review"&&!busy){
        plan.append(node("p","Approval starts local work within this contract."));
        plan.append(node("p",intake.independent_qa===false?
          "Independent QA is off. Delivery will be local and unverified.":
          "Independent QA is on. Supervisor coordinates the build, checks, repairs and final verification before delivery.","review-objective"));
        const runtime=node("input");runtime.placeholder="Authorized reviewed runtime profile path (optional)";
        runtime.setAttribute("aria-label",runtime.placeholder);const runtimeLabel=node("label","Confirm runtime profile when required");runtimeLabel.append(runtime);plan.append(runtimeLabel);
        button(plan,"Approve and Start Project",()=>approveProject(active,{intake_id:intake.intake_id,sha256:intake.current_review_sha256,
          ...(runtime.value?{runtime_profile:runtime.value}:{})}));
      }
    }
    if(intake.intake_id&&!deciding&&!busy&&["review","error"].includes(intake.phase)){
      const c=panel("Request changes"), answer=node("textarea");answer.placeholder="Correct or clarify the project";
      answer.setAttribute("aria-label","Correction or clarification");
      if(intake.question)c.append(node("p",intake.question));
      c.append(answer);
      button(c,"Send corrections for review",()=>act("clarify",{intake_id:intake.intake_id,answer:answer.value,
        ...(intake.current_review_sha256?{reviewed_sha256:intake.current_review_sha256}:{})}));
    }
    if(statusData.jobs?.length)table("Persistent jobs",statusData.jobs,[colId,["Operation",r=>r.operation],["Status",r=>badge(r.state)]],inspectRow);
  } else if(selected==="Supervisor Chat"){
    agentHistory();
  } else if(selected==="Supervisor"){
    workflowDecision(snap.workflow_decision);
    if(snap.prepared&&!snap.sprint_position)stats([["Completion",m.completion==null?null:m.completion+"%","Verified requirements"],["Requirements",m.requirements],[snap.sprint_position?"Sprints":"Tasks",m.tasks],[snap.sprint_position?"Accepted sprints":"Completed tasks",m.completed_tasks]]);
    const applicability=sprintPanel();
    if(statusData.progress?.release_ready!==undefined){
      const progress=statusData.progress;
      if(progress.release_ready||progress.status==="delivered"||snap.sprint_position?.final)
        applicability.append(node("p",progress.release_ready?"Release ready":progress.independent_qa===false?"Independent QA off · Unverified":"Verification required"));
      if(progress.reason&&!snap.sprint_position?.blocked&&
          (!snap.sprint_position||snap.sprint_position.final||progress.status==="blocked"))
        applicability.append(node("p",progress.reason));
      const staged=statusData.progress.unverified_delivery;
      if(staged){
        applicability.append(node("p",staged.warning,"intake-error"));
        details(applicability,"Unverified sprint handoff and testing gaps",staged);
      }
      if(progress.status==="delivered"&&progress.independent_qa===false){
        details(applicability,"Local build · Unverified",progress.completion.delivery);
      }else if(canRetest(progress)){
        retestButton(applicability);
      }else if(statusData.completion)details(applicability,"Verified delivery details",statusData.completion);
    }

    if(snap.prepared){
      const p=panel("Coordinator controls");p.append(node("p","Controls apply to the current project."));
      for(const a of ["pause","resume","stop","release-check"])button(p,a.replace("-"," "),()=>confirm("Confirm "+a+"?")&&act(a));
      const blocker=statusData.progress?.blocker;
      if(blocker?.user_request){
        const request=blocker.user_request, recovery=panel("Current blocker request");
        details(recovery,"Bound request",request);
        const response=node("input");response.placeholder="Nonsecret answer or protected resource reference";
        response.setAttribute("aria-label",response.placeholder);recovery.append(response);
        button(recovery,"Resolve this blocker",()=>act("resolve-blocker",{
          request_id:request.request_id,blocker_id:request.blocker_id,contract_sha256:request.contract_sha256,
          operation_id:request.operation_id,checkpoint_manifest_sha256:request.checkpoint_manifest_sha256,
          candidate_manifest_sha256:request.candidate_manifest_sha256??null,
          response_id:crypto.randomUUID().replaceAll("-",""),answer_or_resource_ref:response.value
        }));
      }
      if(prompts?.functions?.length)promptEditor(prompts);
    }
  } else if(selected==="Engineering Teams"){
    workflowDecision(snap.workflow_decision);
    workflowDesigner(workflow);
    if(snap.engineering_team!==undefined && snap.criterion_projection?.length){
      const checks=snap.criterion_projection;
      const verified=checks.filter(c=>["passed","owner_checked"].includes(c.ledger?.status)).length;
      const p=panel("Current project · "+verified+" of "+checks.length+" criteria satisfied");
      if(snap.engineering_team){
        const summary=node("details",null,"details-panel"),diagram=node("div");
        summary.append(node("summary","Adopted workflow for "+snap.project),diagram);
        workflowPreview(snap.engineering_team,diagram,workflow.methods,snap.feedback_units||[]);p.append(summary);
      }else p.append(node("p",snap.blocker?.reason||"Waiting for Engineering to propose a roadmap."));
      projectRequirements();
      if(!snap.sprint_position)return;
      sprintPanel();sprintWork();sprintRoadmap();
      return;
    }
    if(!snap.sprint_position&&!snap.sprints?.length&&!snap.requirements?.length)return;
    if(snap.sprint_position){
      sprintPanel();
      sprintWork();
      sprintRoadmap();
      projectRequirements();
      return;
    }
    stats([["Tasks",m.tasks],["Completed",m.completed_tasks],["Remaining",m.remaining_tasks],["Attempts",(snap.sprints||[]).length,"Recent records"]]);
    table("Role assignments",snap.roles,[["Role",r=>r.name||r.id],["Assignment",r=>r.engine||r.status]],inspectRow);
    table("Task board",snap.tasks,[colId,colTitle,colStatus],inspectRow);
    projectRequirements();
    table("Attempt timeline",snap.sprints,[colId,colStatus,["Sprint",r=>r.task],["Started",r=>r.started]],r=>{
      if(r.cycle_id)recordLink(r.cycle_id);else inspectRow(r);
    });

  }
}

function workflowDecision(decision){
  if(!decision)return;
  const p=panel("Engineering paused for your decision");
  p.classList.add("flow-pause");
  p.append(node("p",decision.role+" requested another change after "+decision.revisions+
    (decision.revisions===1?" revision.":" revisions.")),node("blockquote",decision.finding),
    node("p","Work unit "+decision.sprint_id+" · Candidate "+decision.candidate_sha256.slice(0,12)+
      " · Neither choice grants acceptance."));
  function choose(choice){
    const message=choice==="revise"?"Allow one more revision and repeat the review?":
      "Send this candidate to Supervisor with the finding recorded? All required QA still applies.";
    if(confirm(message))return act("workflow-decision",{choice,id:decision.id,candidate_sha256:decision.candidate_sha256});
  }
  button(p,"Allow one more revision",()=>choose("revise"));
  button(p,"Send to Supervisor",()=>choose("handoff"));
}

// Save the instructions themselves. A pinned plan must keep working if a preset changes later.
function workflowMethod(team,methods){
  const preset=methods.find(m=>m.team.methodology===team.methodology);
  if(!preset||team.max_revisions!=null||team.workflow.length!==preset.team.workflow.length)return null;
  return team.workflow.every((s,i)=>{
    const ref=preset.team.workflow[i];
    return !s.branch&&!s.id&&s.phase===ref.phase&&s.role===ref.role&&s.responsibility===ref.responsibility;
  })?preset:null;
}

function methodPicker(methods,onSelect){
  const field=node("label",null,"flow-picker"),select=node("select");
  field.append(node("span","Methodology"),select);
  for(const m of methods){
    const option=node("option",m.name);option.value=m.name;select.append(option);
  }
  const custom=node("option","Custom");custom.value="";custom.disabled=true;select.append(custom);
  select.onchange=()=>{
    const method=methods.find(m=>m.name===select.value);
    if(method)onSelect(method.team);
  };
  return {field,show(team,waiting){
    const method=workflowMethod(team,methods);
    const base=methods.find(m=>m.team.methodology===team.methodology);
    custom.textContent=base?"Custom \u00b7 "+base.name:"Custom";
    custom.hidden=!!method;select.value=method?.name||"";select.disabled=waiting;
  }};
}

function agentControls(body,step,index,steps,editor){
  const edit=node("details",null,"flow-edit");
  edit.append(node("summary","Edit agent"));
  for(const [key,label,max] of [["role","Agent name",80],["responsibility","Responsibility",2000]]){
    const field=node("label",label),input=node(key==="role"?"input":"textarea");
    input.value=step[key];input.maxLength=max;input.required=true;
    if(key==="responsibility")input.rows=3;
    let started=false;
    input.oninput=()=>{
      editor.change(index,key,input.value,!started);started=true;
      body.querySelector(key==="role"?".flow-heading strong":"p").textContent=input.value;
    };
    input.onblur=()=>{started=false;};
    field.append(input);edit.append(field);
  }
  if(step.phase==="plan"||step.phase==="build"){
    edit.append(node("small","This required role can be renamed or reassigned."));
  }else{
    const linked=step.id&&steps.some(s=>s.branch&&[s.branch.yes,s.branch.no].includes(step.id));
    if(linked)edit.append(node("small","Ask Supervisor to redirect the incoming branch before removing this agent."));
    else button(edit,"Remove agent",()=>editor.remove(index));
  }
  body.append(edit);
}

function workflowPreview(team,container,methods,adopted=null,editor=null){
  container.replaceChildren();
  const steps=team.workflow,labels={research:"Research",plan:"Plan",advise:"Advise",build:"Build",review:"Review"};
  const loops=steps.some(s=>s.phase==="review"&&(!s.branch||[s.branch.yes,s.branch.no].includes("revise")));
  const base=methods.find(m=>m.team.methodology===team.methodology);
  const qa=(snap.independent_qa??statusData.progress?.independent_qa??statusData.intake?.independent_qa)!==false;
  const method=node("p",base?.summary||team.methodology,"flow-method");
  const count=node("small",steps.length+" Engineering agents \u00b7 "+(qa?"Independent QA on":"Independent QA off"));
  container.append(method,count);
  const list=node("ol",null,"flow-track");
  const label=s=>(steps.indexOf(s)+1)+" · "+s.role+" ("+labels[s.phase]+")";
  function destination(step,key){
    if(key==="revise")return "↩ Repeat build & review";
    const i=steps.indexOf(step);
    const to=key==="end"?steps.slice(i+1).find(t=>t.phase!==step.phase):
      key==="next"?steps[i+1]:steps.find(t=>t.id===key);
    return to?"→ "+label(to):"→ Supervisor";
  }
  for(const [i,s] of steps.entries()){
    const item=node("li",null,"flow-node"),body=node("div",null,"flow-body");
    item.append(node("span",i+1,"flow-index"),body);
    const title=node("div",null,"flow-heading");
    title.append(node("strong",s.role),node("span",labels[s.phase],"flow-phase"));
    body.append(title,node("p",s.responsibility));
    if(s.phase==="plan"||s.phase==="build")
      body.append(node("small",s.phase==="plan"?"Once after approval · Supervisor validates the plan":"Per work unit · Can edit staged files"));
    if(s.branch||s.phase==="review"){
      const branch=s.branch||{question:"Are changes needed?",yes:"revise",no:"next"};
      const fork=node("div",null,"flow-fork");
      fork.append(node("strong",branch.question));
      for(const arm of ["yes","no"]){
        const row=node("div",null,"flow-route"+(branch[arm]==="revise"?" loop":""));
        row.append(node("b",arm==="yes"?"Yes":"No"),node("span",destination(s,branch[arm])));
        fork.append(row);
      }
      body.append(fork);
    }
    if(editor)agentControls(body,s,i,steps,editor);
    list.append(item);
  }
  function checkpoint(title,tag,detail){
    const item=node("li",null,"flow-node flow-checkpoint"),body=node("div",null,"flow-body");
    const header=node("div",null,"flow-heading");
    header.append(node("strong",title),node("span",tag,"flow-phase"));
    body.append(header,node("p",detail));item.append(node("span",list.children.length+1,"flow-index"),body);
    list.append(item);
  }
  if(qa){
    const each=methods.some(m=>m.feedback_each_unit&&m.name===team.methodology.split(/\r?\n/)[0]);
    const feedback=adopted?
      (adopted.length?"Before promotion for "+adopted.join(", ")+".":"On Engineering request."):
      (each?"Before promoting each work unit.":"On Engineering request or at a planned checkpoint.");
    checkpoint("Independent QA","Feedback",feedback+" Review code or try a focused check. Findings go back through Supervisor.");
    checkpoint("Independent QA","Final verification","Verify every approved criterion on the finished candidate. Send observations and evidence to Supervisor.");
    checkpoint("Supervisor","Delivery","Check the evidence and candidate. Return confirmed defects to Engineering for repair and recheck.");
  }else{
    checkpoint("Supervisor","Local delivery","Independent QA is off. The delivered result remains unverified.");
  }
  container.append(list);
  if(loops){
    const count=team.max_revisions||1;
    container.append(node("p",team.max_revisions?
      "After "+count+" automatic revision"+(count===1?"":"s")+", another change request pauses for your decision.":
      "One internal revision, then handoff to Supervisor.","flow-limit"));
  }
}

function workflowDesigner(saved){
  const root=byId("content"),grid=node("div",null,"flow-grid");
  const chat=node("article",null,"panel flow-chat"),visual=node("article",null,"panel flow-visual");
  const thread=node("div",null,"flow-thread"),composer=node("form",null,"flow-composer");
  const text=node("textarea"),send=node("button","Send","primary");
  const diagram=node("div"),mark=node("span",null,"flow-phase"),save=node("button","Save workflow","primary");
  const undo=node("button","Undo","secondary"),discard=node("button","Discard draft","secondary");
  const log=[],history=[];
  let team=saved.team,waiting=false;
  const caption=node("div",null,"flow-heading");
  const link=node("a",saved.model+" ↗");link.href="#Engine";link.title="Engineering model settings";
  caption.append(node("h3","Chat with Supervisor"),link);chat.append(caption);
  thread.setAttribute("role","log");thread.setAttribute("aria-live","polite");
  function bubble(who,message){
    const row=node("div",null,"flow-bubble "+who);
    row.append(node("small",who==="user"?"You":"Supervisor"),node("div",message));
    thread.append(row);thread.scrollTop=thread.scrollHeight;return row;
  }
  bubble("assistant","How should Engineering work? Describe who plans, who builds and when to send work back. I’ll show the steps before you save.");
  const samples=node("div",null,"flow-samples");
  for(const [title,prompt] of [
    ["Add a review loop","Add a reviewer after each build. If it finds a concrete defect, send it back for a fix. After two revisions, pause for me if it still fails."],
    ["Branch by risk","Before building, have a researcher flag data or security risks. Only flagged work goes to an architect for advice."],
    ["Keep it simple","Use one Engineer to plan and build small working increments. Remove optional roles and loops."]]){
    const chip=node("button",title,"secondary");chip.type="button";
    chip.onclick=()=>{text.value+=(text.value.trim()?"\n":"")+prompt;dirty=true;text.focus();sync();};
    samples.append(chip);
  }
  text.placeholder="Describe your workflow or ask for a change…";text.setAttribute("aria-label","Message Supervisor");
  text.rows=3;text.maxLength=6000;text.oninput=sync;
  text.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!send.disabled)composer.requestSubmit();}};
  const toolbar=node("div",null,"flow-heading");
  toolbar.append(node("small","Uses the Engineering model · Shift + Enter for a new line"),send);
  composer.append(text,toolbar);chat.append(thread,samples,composer);
  const title=node("div",null,"flow-heading"),actions=node("div",null,"flow-actions");
  title.append(node("h3","Workflow preview"),mark);
  actions.append(undo,discard,save);
  function replaceTeam(next){
    if(waiting)return;
    history.push(team);team=next;log.length=0;
    dirty=true;error.textContent="";paint();
  }
  const picker=methodPicker(saved.methods,replaceTeam);
  const editor={
    change(index,key,value,start){
      if(start)history.push(team);
      const workflow=team.workflow.slice();
      workflow[index]={...workflow[index],[key]:value};
      team={...team,workflow};dirty=true;log.length=0;error.textContent="";sync();
    },
    remove(index){
      replaceTeam({...team,workflow:team.workflow.filter((_,i)=>i!==index)});
    }
  };
  const insert=node("div",null,"flow-actions"),phase=node("select"),add=node("button","Add agent","secondary");
  phase.setAttribute("aria-label","New agent phase");
  const roles={
    research:["Research before planning","Researcher","Identify constraints and reusable components for the planner."],
    advise:["Advice before building","Advisor","Identify implementation risks for the assigned work."],
    review:["Review after building","Reviewer","Check the change for concrete defects and report their impact."]
  };
  for(const [key,[label]] of Object.entries(roles)){
    const opt=node("option",label);opt.value=key;phase.append(opt);
  }
  add.onclick=()=>{
    if(waiting||team.workflow.length>=12)return;
    const key=phase.value,[,role,responsibility]=roles[key];
    const workflow=team.workflow.slice(),step={phase:key,role,responsibility};
    if(team.max_revisions)step.id="agent_"+crypto.randomUUID().slice(0,8);
    const at=key==="review"?workflow.length:workflow.findIndex(s=>s.phase===(key==="research"?"plan":"build"));
    workflow.splice(at,0,step);
    replaceTeam({...team,workflow});
    const edit=diagram.querySelectorAll(".flow-edit")[at];edit.open=true;
    const input=edit.querySelector("input");input.focus();input.select();
  };
  insert.append(phase,add);
  visual.append(title,picker.field,node("small","Choose a method to load its team. Edits create a custom workflow. Undo restores your last change."),
    insert,diagram,actions,node("small","Save for future plans on this computer. Current projects keep their adopted team. Independent QA follows each project\u2019s onboarding setting."));
  grid.append(chat,visual);root.append(grid);
  const error=node("p",null,"intake-error");error.setAttribute("role","alert");chat.append(error);
  function sync(){
    picker.show(team,waiting);
    const changed=JSON.stringify(team)!==JSON.stringify(saved.team);
    const invalid=team.workflow.some(s=>!s.role.trim()||!s.responsibility.trim());
    diagram.inert=waiting;phase.disabled=waiting;
    add.disabled=waiting||team.workflow.length>=12;
    add.title=team.workflow.length>=12?"Up to 12 Engineering agents":"";
    if(invalid)error.textContent="Each agent needs a name and a responsibility.";
    mark.textContent=changed?"Draft":"Saved";
    mark.className="flow-phase"+(changed?" draft":"");
    send.disabled=waiting||invalid||!text.value.trim();save.disabled=waiting||invalid||!changed||!!text.value.trim();
    save.title=text.value.trim()?"Send or clear your unsent message first":"Apply this preview to future plans";
    undo.disabled=waiting||!history.length;discard.disabled=waiting||(!changed&&!history.length&&!log.length&&!text.value);
    for(const chip of samples.children)chip.disabled=waiting;
  }
  function paint(){error.textContent="";workflowPreview(team,diagram,saved.methods,null,editor);sync();}
  undo.onclick=()=>{team=history.pop();bubble("assistant","Restored the previous preview.");log.length=0;paint();};
  discard.onclick=()=>{if(confirm("Discard this conversation and reload the saved workflow?")){dirty=false;lastPaint="";refresh();}};
  composer.onsubmit=async e=>{
    e.preventDefault();
    const request=text.value.trim();
    if(waiting||!request)return;
    dirty=true;waiting=true;error.textContent="";text.value="";text.disabled=true;sync();
    const user=bubble("user",request),pending=bubble("assistant","Preparing a draft…");
    try{
      const data={request,team,history:log.slice(-12)};
      while(data.history.length&&new TextEncoder().encode(JSON.stringify(data)).length>64000)data.history.splice(0,2);
      if(new TextEncoder().encode(JSON.stringify(data)).length>64000)throw Error("Shorten the message or workflow before sending.");
      const reply=await operatorPost("/api/control",{action:"workflow-draft",data});
      log.push({role:"user",text:request},{role:"assistant",text:reply.message});
      if(reply.team){history.push(team);team=reply.team;}
      pending.remove();bubble("assistant",reply.message);
    }catch(exc){
      user.remove();pending.remove();text.value=request;error.textContent=exc.message;
    }finally{waiting=false;text.disabled=false;paint();if(text.isConnected)text.focus({preventScroll:true});}
  };
  save.onclick=async()=>{
    if(save.disabled)return;
    waiting=true;sync();text.disabled=true;
    try{
      const request_id=crypto.randomUUID().replaceAll("-","");
      const result=await operatorPost("/api/control",{action:"workflow-save",request_id,data:{team,revision:saved.revision}});
      saved.team=team;saved.revision=result.revision;history.length=0;log.length=0;
      bubble("assistant","Saved for future Engineering plans.");
      if(grid.isConnected){dirty=false;notice("Saved");}
    }catch(exc){error.textContent=exc.message;}
    finally{waiting=false;text.disabled=false;sync();}
  };
  paint();
}

function projectRequirements(){
  if(snap.milestones?.length)table("Milestones",snap.milestones,[colTitle,["Requirements",r=>(r.requirements||[]).length]],inspectRow);
  if(snap.requirements?.length)table("Requirements",snap.requirements,[colId,colTitle,colStatus],inspectRow);
}

let promptKey="",promptNotice="";
function promptEditor(data){
  const p=panel("Supervisor prompt editor"),rows=data.functions;
  p.classList.add("prompt-editor");
  p.append(node("p","For "+(snap.project||"this project")+" only. Edits apply to future calls. Approval, permissions and evidence checks stay in force. Keep secrets out of prompts.","sprint-meta"));
  const bar=node("div",null,"prompt-bar");
  function picker(title){
    const label=node("label",title),select=node("select");
    select.setAttribute("aria-label",title);select.dataset.prompt="picker";
    label.append(select);bar.append(label);return select;
  }
  function option(select,value,title){
    const item=node("option",title);item.value=value;select.append(item);
  }
  const department=picker("Department"),fn=picker("Function");
  const editor=node("textarea"),actions=node("div",null,"prompt-actions"),note=node("small");
  editor.setAttribute("aria-label","Prompt text");editor.maxLength=data.limit;editor.spellcheck=false;
  note.setAttribute("role","status");
  const save=node("button","Save prompt","primary"),reset=node("button","Restore default","secondary");
  const cancel=node("button","Discard edits","secondary");
  actions.append(save,reset,cancel,note);p.append(bar,editor,actions);
  for(const name of new Set(rows.map(r=>r.department)))option(department,name,name);
  let current=rows.find(r=>r.key===promptKey)||rows[0];
  const original=()=>current.custom??current.default;
  function state(){
    const changed=editor.value!==original();
    save.disabled=!changed||!editor.value.trim();cancel.disabled=!changed;
    reset.disabled=current.custom===null;
    note.textContent=changed?"Unsaved changes":promptNotice||(current.custom===null?"Default prompt":"Custom prompt");
  }
  function show(){
    department.value=current.department;
    fn.replaceChildren();
    for(const r of rows.filter(r=>r.department===current.department))option(fn,r.key,r.title+(r.custom!==null?" · Custom":""));
    fn.value=promptKey=current.key;editor.value=original();state();promptNotice="";
  }
  function choose(next){
    if(editor.value!==original()&&!confirm("Discard unsaved changes to this prompt?")){
      department.value=current.department;fn.value=current.key;return;
    }
    current=next;dirty=false;show();
  }
  department.onchange=()=>choose(rows.find(r=>r.department===department.value));
  fn.onchange=()=>choose(rows.find(r=>r.key===fn.value));
  editor.oninput=state;
  cancel.onclick=()=>{dirty=false;show();};
  async function commit(text){
    save.disabled=reset.disabled=cancel.disabled=editor.disabled=department.disabled=fn.disabled=true;
    try{
      dirty=true;
      promptNotice=text===null?"Default restored":"Saved for this project";
      await act("department-prompt",{key:current.key,text,revision:data.revision});
    }catch(e){promptNotice="";note.textContent=e.message;}
    finally{
      editor.disabled=department.disabled=fn.disabled=false;
      if(p.isConnected){state();if(byId("message").textContent)note.textContent=byId("message").textContent;}
    }
  }
  save.onclick=()=>commit(editor.value);
  reset.onclick=()=>{if(confirm("Restore the default prompt for this function?"))return commit(null);};
  show();
}

function sprintRoadmap(){
  const s=snap.sprint_position,rows=snap.sprints||[];
  const order=snap.execution_overlay?.ordered_sprint_ids;
  const ordered=order?.length?order.map(id=>rows.find(r=>r.id===id)).filter(Boolean):rows;
  table("Sprint plan",ordered.map((r,i)=>({...r,number:i+1})),[
    ["Sprint",r=>r.number],["Goal",r=>r.id===s.id?node("strong",r.task):r.task],
    ...(snap.feedback_units?.length?[["Independent QA",r=>snap.feedback_units.includes(r.id)?"Feedback + final":"Final"]]:[]),
    ["Status",r=>badge(r.id===s.id&&!s.final?(s.blocked?"Blocked":s.upcoming?"Up next":"Current · "+r.status):
      r.status==="ready"?"Upcoming":r.status)]]);
}

function sprintWork(){
  const s=snap.sprint_position;
  const sprint=snap.roadmap?.find(row=>row.id===s.id);
  const checks=(snap.criterion_projection||[]).filter(c=>s.final||c.sprint_id===s.id);
  if(!s.final&&sprint?.outcomes?.length){
    const p=panel("Current sprint outcomes");
    for(const o of sprint.outcomes){
      const row=node("div",null,"sprint-head");
      row.append(node("p",o.outcome),badge(snap.sprint_state?.[s.id]?.outcome_dispositions?.[o.id]||"Pending"));
      p.append(row);
    }
  }
  if(checks.length){
    const p=panel(s.final?"Final acceptance checks":"Sprint acceptance checks");
    for(const c of checks){
      const d=node("details",null,"details-panel"),label=node("summary");
      label.append(badge(c.ledger?.status),node("span"," "+[c.id,c.target?.platform,c.checkpoint].filter(Boolean).join(" · ")));
      d.append(label,node("p",c.expected));
      if(c.ledger?.disposition_reason)d.append(node("small",c.ledger.disposition_reason));
      p.append(d);
    }
  }
}

function sprintPanel(){
  const p=panel("Sprint progress"), s=snap.sprint_position;
  const live=statusData.progress||{}, active=snap.active||live.active;
  const status=live.status||snap.status;
  if(snap.stale&&snap.notice)p.append(node("p",snap.notice,"intake-error"));
  if(!s){
    const cycle=(snap.sprints||[]).find(c=>c.contributions?.some(row=>row.active))||snap.sprints?.[0];
    if(cycle){
      const task=(snap.tasks||[]).find(t=>t.id===cycle.task);
      p.append(node("strong",task?.title||cycle.task||cycle.id),badge(cycle.status));
      const role=cycle.contributions?.find(row=>row.active);
      if(role)p.append(node("p",[role.role,role.phase].filter(Boolean).join(" · ")));
    }else if(statusData.intake?.phase==="error"){
      p.append(node("p","Onboarding stopped before the first sprint.","intake-error"),node("p",statusData.intake.error));
      button(p,"View onboarding",()=>{location.hash="Onboarding";});
    }else if(snap.blocker?.reason){
      p.append(node("p",snap.blocker.reason,"stage-blocker"));
    }else p.append(node("p",snap.prepared?"Waiting for Engineering to plan the approved criteria.":"Engineering will plan the work after approval.","empty-state"));
    return p;
  }
  p.append(node("p",[snap.project,"Onboarding approved",snap.cycle?"Cycle "+snap.cycle:null].filter(Boolean).join(" · "),"sprint-meta"));
  const title=s.final?"Final acceptance":s.number?(s.upcoming?"Up next · ":"")+"Sprint "+s.number+" of "+s.total:"Sprint planning";
  const head=node("div",null,"sprint-head");
  head.append(node("strong",title),badge(snap.stale?"Last recorded":s.blocked?"Blocked":status||s.stage||"Planning"));
  p.append(head);
  if(s.goal)p.append(node("h4",s.goal));
  const blocked=s.blocked||live.blocker?.reason;
  const since=live.blocker?.first_seen_at;
  const activity=snap.stale?"Live activity unknown":live.reconciliation_required?"Activity needs reconciliation":
    active?"Active assignment": "No active assignment";
  const summary=[s.department,activity,blocked&&since?"Blocked since "+new Date(since).toLocaleString():null];
  p.append(node("strong",summary.filter(Boolean).join(" · ")));
  if(blocked){
    p.append(node("p",blocked,"intake-error"));
    const next=live.blocker?.user_request?"Open Supervisor and answer the current blocker request.":
      blocked.includes("Engineering evidence failed trusted verification")?
      "Supervisor could not verify the submitted files against recorded commands. Engineering needs to supply verifiable evidence before this work can be accepted. Review the failed run before resuming.":
      live.blocker?.prerequisite!==blocked?live.blocker?.prerequisite:null;
    if(next)p.append(node("p",next));
  }
  const phase=s.department?null:(s.final?"Delivery checks":s.upcoming?"Awaiting assignment":s.stage?.replaceAll("_"," "));
  const strategy={split:"Working in smaller tasks",redesign:"Revising the design",rearchitect:"Revising the design"}[s.strategy];
  const line=[phase,s.phase?.replaceAll("_"," "),strategy,s.repairs?s.repairs+" repair rounds":null,
    s.started?"Started "+new Date(s.started).toLocaleString():null].filter(Boolean);
  if(line.length)p.append(node("p",line.join(" · "),"sprint-meta"));
  const meters=node("div",null,"sprint-meters");
  function meter(label,value,total){
    if(!total)return;
    const box=node("div"),row=node("div",null,"sprint-head"),bar=node("progress");
    row.append(node("span",label),node("strong",value+" / "+total));
    bar.max=total;bar.value=value;bar.setAttribute("aria-label",label);box.append(row,bar);meters.append(box);
  }
  meter("Sprints accepted",s.accepted,s.total);
  if(!s.final)meter("Outcomes implemented",s.implemented,s.outcomes);
  meter(s.final?"Project criteria verified":"Sprint criteria verified",s.passed,s.checks);
  p.append(meters);
  return p;
}

let historyRole="",historySprint="",chatScope="",archive=null,cleared=new Set();
function chatRows(rows,hidden){
  const stamp=item=>Date.parse(item.received||item.sent)||0;
  return rows.filter(item=>!hidden.has(JSON.stringify(item))).reverse().sort((a,b)=>stamp(b)-stamp(a));
}
function agentHistory(){
  const p=panel("Agent chat history"),scope=snap.contract_sha256||snap.project||snap.source;
  if(chatScope!==scope){
    chatScope=scope;archive=null;cleared.clear();historyRole=historySprint="";
  }
  const recent=snap.agent_history||[];
  const all=[...(archive?.older||[]).filter(i=>!recent.some(r=>r.id===i.id)),...recent];
  const items=chatRows(all,cleared);
  const actions=node("div",null,"chat-filters");
  actions.append(node("small","Newest first · Clear only affects this screen."));
  function repaint(){
    historyRole=historySprint="";
    p.remove();agentHistory();
  }
  button(actions,"Clear",()=>{
    cleared=new Set(recent.map(item=>JSON.stringify(item)));
    archive=null;repaint();
  });
  button(actions,"Show full history",async()=>{
    const history=await api("/api/chat-history");
    if(scope!==chatScope||selected!=="Supervisor Chat")return;
    archive=history;cleared.clear();
    lastPaint="";await refresh();
  });
  p.append(actions);
  if(snap.history_incomplete||archive?.incomplete)p.append(node("p","Some records could not be read.","intake-error"));
  if(!items.length){
    p.append(node("p",cleared.size?"Screen cleared. New exchanges will appear here.":"No agent exchanges recorded yet.","empty-state"));
    return;
  }
  const filters=node("div",null,"chat-filters"),list=node("div",null,"agent-thread"),count=node("small");
  list.setAttribute("role","log");list.setAttribute("aria-label","Supervisor and agent exchanges");
  const key=item=>item.final?"Final QA":item.sprint||"Other";
  function filter(title,values,current){
    const input=node("select");input.dataset.chat="true";input.setAttribute("aria-label",title);
    for(const name of ["",...new Set(values)]){
      const option=node("option",name||title);option.value=name;input.append(option);
    }
    input.value=values.includes(current)?current:"";filters.append(input);return input;
  }
  const role=filter("All agents",items.map(i=>i.role),historyRole);
  const sprint=filter("All sprints",items.map(key),historySprint);
  filters.append(count);p.append(node("p",snap.prepared?(archive?"Full recorded history":"Recorded assignments and reply summaries from the latest 200 cycles."):"Onboarding objectives, proposed goals and independent findings. Drafts still require owner approval.","sprint-meta"),filters,list);
  function draw(){
    historyRole=role.value;historySprint=sprint.value;
    const matching=items.filter(i=>(!historyRole||i.role===historyRole)&&(!historySprint||key(i)===historySprint));
    count.textContent=matching.length+(matching.length===1?" exchange":" exchanges");
    list.replaceChildren();
    for(const item of matching){
      const group=node("article",null,"exchange");
      function turn(who,at,body,outgoing){
        const bubble=node("div",null,outgoing?"chat-turn sent":"chat-turn");
        const meta=node("div",null,"chat-meta");
        meta.append(node("strong",who),node("small",[key(item),at?new Date(at).toLocaleString():null].filter(Boolean).join(" · ")));
        bubble.append(meta,node("p",body));group.append(bubble);
      }
      if(item.reply)turn(item.role+" → Supervisor",item.received,item.reply,false);
      if(item.notice)group.append(node("p",item.notice,"intake-error"));
      turn("Supervisor → "+item.role,item.sent,item.request,true);
      group.append(badge(item.status==="waiting"?"Awaiting reply":item.status));
      list.append(group);
    }
    if(!matching.length)list.append(node("p","No exchanges match these filters.","empty-state"));
    list.scrollTop=0;
  }
  role.onchange=sprint.onchange=draw;draw();
}

function canRetest(progress){
  return progress.independent_qa===true && !progress.active && !progress.reconciliation_required &&
    (progress.retryable_final_qa===true || (!progress.blocker && progress.completion_decision==="qa_required"));
}
function retestButton(panel){
  const run=node("button","Retest missing checks","primary");
  run.onclick=async()=>{
    run.disabled=true;
    try{await act("qa-request");}catch{run.disabled=false;}
  };
  panel.append(run);
}
function recoverySetting(pref){
  const p=panel("Assisted QA");p.classList.add("engine-strip");
  const toggle=node("button",pref.enabled?"On":"Off","qa-toggle");
  toggle.setAttribute("role","switch");
  toggle.setAttribute("aria-label","Assisted QA");
  toggle.setAttribute("aria-checked",String(pref.enabled));
  p.querySelector("h3").append(toggle);
  p.append(node("small","The Blocker recovery agent selected in Engine diagnoses blocked checks and proposes script fixes or approved runtime repairs. Independent QA reruns the check. Unresolved checks block delivery."));
  toggle.onclick=async()=>{
    toggle.disabled=true;
    try{
      await act("qa-recovery",{revision:pref.revision,enabled:!pref.enabled});
      byId("message").textContent="Assisted QA turned "+(pref.enabled?"off":"on")+".";
    }catch{toggle.disabled=false;}
  };
}

function ownerChecklist(progress){
  const record=progress.completion;
  if(!record?.criteria||!progress.historical_completion)return;
  const remaining=record.criteria.filter(r=>r.status==="unverified");
  const checked=record.criteria.filter(r=>r.status==="owner_checked");
  if(!remaining.length&&!checked.length)return;
  const p=panel(remaining.length?"Owner testing · "+remaining.length+" remaining":"Owner testing complete");
  if(remaining.length){
    for(const d of record.delivery){
      p.append(node("h4","Open "+d.location));
      if(d.install)p.append(node("p",d.install));
      if(d.entrypoint){
        const cmd=node("pre",d.entrypoint);
        p.append(node("p","Launch from this folder"),cmd);
        button(p,"Copy launch command",()=>navigator.clipboard.writeText(d.entrypoint));
      }
      if(d.instructions&&d.instructions!==d.entrypoint)p.append(node("p",d.instructions));
    }
    p.append(node("small","Build "+record.candidate.manifest_sha256.slice(0,12)+" · Mark only checks you performed successfully."));
  }
  for(const row of [...remaining,...checked]){
    const box=node("div",null,"owner-check");
    const target=Object.values(row.target).join(" · ");
    box.append(node("strong",row.criterion_id+" · "+target),node("p",row.expected));
    const item=progress.criterion_projection?.find(c=>c.id===row.criterion_id&&c.target_key===row.target_key);
    if(row.status==="owner_checked")box.append(badge(row.status));
    else if(item?.owner_eligible){
      button(box,"Mark OWNER CHECKED",async()=>{
        if(!confirm("I tested "+row.criterion_id+" on "+target+" and observed the expected result. Record OWNER CHECKED?"))return;
        await act("owner-check",{completion:progress.historical_completion.sha256,criterion_id:row.criterion_id,target_key:row.target_key});
        byId("message").textContent=row.criterion_id+" · OWNER CHECKED";
      });
    }else box.append(node("small","Independent evidence required"));
    p.append(box);
  }
}
function desktopPreview(parent,lease){
  const card=node("div",null,"qa-preview"),screen=node("canvas"),caption=node("span","Waiting for the guest display…");
  const label=lease.platform+" · "+lease.id.slice(0,8);
  screen.hidden=true;
  screen.setAttribute("aria-label","Live QA desktop "+label);
  const header=node("div",null,"vm-row");
  header.append(node("strong",label),badge(lease.state));
  if(lease.platform!=="web"&&lease.preview!=="sandbox")button(header,"Observe QA",()=>openConsole({...lease,agency:true}));
  card.append(header,screen,caption);
  parent.append(card);
  let busy=false;
  async function refreshFrame(){
    if(!card.isConnected)return;
    if(!document.hidden&&!document.querySelector(".vm-console[open]")&&!busy){
      busy=true;
      try{
        const session=await api("/api/session");
        const frame=await fetch("/api/console",{method:"POST",headers:{"Content-Type":"application/json","X-Supervisor-CSRF":session.csrf},
          body:JSON.stringify({instance:lease.id,agency:true,op:"frame"})});
        if(!frame.ok)throw Error("Guest display unavailable");
        const image=await createImageBitmap(await frame.blob());
        try{
          screen.width=image.width;screen.height=image.height;
          screen.getContext("2d").drawImage(image,0,0);
          screen.hidden=false;
          caption.textContent="Observe only · Captured "+new Date().toLocaleTimeString();
        }finally{image.close();}
      }catch{
        screen.hidden=true;
        caption.textContent="Waiting for a current frame from this guest…";
      }finally{busy=false;}
    }
    if(card.isConnected)setTimeout(refreshFrame,2500);
  }
  refreshFrame();
}
async function qaView(generation){
  const progress=statusData.progress||{};
  if(progress.independent_qa===false){
    if(beginView(generation,["qa-disabled",progress.status,progress.completion])){
      const off=panel("Independent QA is off");
      off.append(node("p","This project was approved for local delivery without independent verification. Engineering checks still apply. Release approval is withheld."));
      if(progress.completion)details(off,"Local build",progress.completion.delivery);
    }
    return;
  }
  const root=byId("content"), id=route().record;
  const [data,agency]=await Promise.all([api("/api/qa-runs"+(id?"?run="+encodeURIComponent(id):"")),api("/api/agency-leases")]);
  if(generation!==renderGeneration)return;
  const {runs,current,detail:r}=data;
  const prev=root.querySelector(".qa-log"), list=root.querySelector(".qa-list");
  const same=prev && prev.dataset.run===r?.id;
  const expanded=same&&root.querySelector(".qa-grid details")?.open;
  const follow=!same||prev.scrollHeight-prev.clientHeight-prev.scrollTop<8;
  const offset=prev?.scrollTop, listOffset=list?.scrollTop;
  const prevWasFocused=prev&&document.activeElement===prev;
  const focus=prevWasFocused?null:document.activeElement?.dataset.run;
  const retry=!current&&canRetest(progress);
  if(!beginView(generation,[data,retry,snap.qa_matrix,agency,statusData.stages,location.hash,progress.historical_completion,progress.status]))return;
  const labels={running:"Running",passed:"Passed",failed:"Failed",blocked:"Blocked",interrupted:"Interrupted",unavailable:"Report unavailable",pending:"Pending",processed:"Processed",untested:"Untested",unverified:"Unverified"};
  const pill=s=>node("span",labels[s]||"Unknown","status-pill qa-"+s);
  const date=t=>new Date(t).toLocaleString(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit",second:"2-digit"});
  const number=v=>"#"+Number(v.id.split("-")[1]);
  const live=panel(current?"QA is running":"QA is idle");
  live.classList.add("qa-live");
  live.firstChild.prepend(node("span",null,current?"qa-dot active":"qa-dot"));
  const active=runs.find(v=>v.id===current);
  live.append(node("span",active?active.title+" "+number(active)+" · Started "+date(active.started):
    runs.length?"Latest run "+number(runs[0])+" · "+labels[runs[0].status]:"Runs will appear when Supervisor sends work to QA."));
  if(id&&id!==runs[0]?.id)button(live,current?"View live run":"View latest run",()=>{location.hash="Independent QA";});
  if(retry)retestButton(live);
  ownerChecklist(progress);
  recoverySetting(data.qa_recovery);
  if(r?.assisted?.length){
    table("Assisted QA attempts",r.assisted,[
      ["Check",a=>a.criterion],["Model",a=>a.model],["Trigger",a=>a.trigger],
      ["Decisions",a=>String(a.actions)],["Diagnosis",a=>a.status],["QA result",a=>a.verdict||"Pending"]
    ]);
  }
  const desktops=(agency.leases||[]).filter(l=>(["windows","linux"].includes(l.platform)||l.preview==="chromium")&&!l.cancelled);
  if(current&&!desktops.length)
    live.append(node("small","No active test display. Background checks have no desktop. A live preview appears when a guest or browser is ready."));
  if(agency.leases?.length){
    const body=panel("Project test machines");
    const vmId=new URLSearchParams(location.hash.split("?")[1]).get("vm");
    const requested=agency.leases.find(row=>row.id===vmId&&!row.cancelled);
    if(requested&&requested.platform!=="web"&&requested.preview!=="sandbox"&&openedConsole!==vmId){openedConsole=vmId;openConsole({...requested,agency:true}).catch(e=>byId("message").textContent=e.message);}
    const previews=node("div",null,"qa-previews");body.append(previews);
    for(const lease of desktops)desktopPreview(previews,lease);
  table("Agency leases",agency.leases,[colId,["State",r=>badge(r.cancelled?"cancelled":r.state)],["Platform",r=>r.platform]],r=>{
    if(r.cancelled){inspectRow(r);return;}
    const id=prompt("Enter the exact agency lease ID to request cancellation: "+r.id);
    if(id===r.id)return act("agency-lease-cancel",{lease:r.id,confirm:id,revision:agency.revision});
  });
  }
  if(statusData.stages?.resource_plan?.operations?.length||Object.keys(statusData.stages?.capabilities||{}).length){
    table("Project capabilities",Object.entries(statusData.stages?.capabilities||{}).map(([id,row])=>({id,...row})),[colId,colStatus,["Provider",r=>r.provider]],inspectRow);
    table("Reviewed preparation operations",statusData.stages?.resource_plan?.operations||[],[colId,["Operation",r=>r.operation],["Check",r=>r.check]],inspectRow);
  }
  if(!runs.length)return;
  const grid=node("div",null,"qa-grid"), left=node("section",null,"panel qa-history"), right=node("section");
  root.append(grid);grid.append(left,right);
  left.append(node("h3","Run history"));
  const menu=node("div",null,"qa-list");left.append(menu);
  for(const run of runs){
    const b=node("button",null,"qa-run");
    b.dataset.run=run.id;
    b.setAttribute("aria-pressed",String(run.id===r?.id));
    b.append(node("strong",run.title+" "+number(run)),pill(run.status),node("small",date(run.started)));
    b.onclick=()=>recordLink(run.id);
    menu.append(b);
    if(focus===run.id)b.focus({preventScroll:true});
  }
  menu.scrollTop=listOffset||0;
  if(!r){right.append(node("p","This run is outside the recent history. Select another run."));return;}
  const box=node("article",null,"panel qa-detail"), title=node("h3",r.title+" "+number(r));
  title.append(pill(r.status));box.append(title);
  if(r.feedback){
    box.append(node("p",r.feedback+" for Engineering. Final acceptance requires independent verification of the integrated build."));
  }else{
    const n=r.checks.length, count=s=>r.checks.filter(c=>c.status===s).length, done=n-count("pending");
    const bar=node("progress");bar.max=n||1;bar.value=done;bar.setAttribute("aria-label","Checks processed");
    box.append(node("strong",done+" of "+n+" checks processed"),bar);
    const counts=node("div",null,"qa-counts");
    for(const s of ["passed","failed","blocked","untested","processed","unverified","pending"]){
      if(count(s)||["passed","failed","blocked","untested"].includes(s))counts.append(node("span",count(s)+" "+(s==="processed"?"awaiting verdict":s)));
    }
    box.append(counts);
  }
  if(["interrupted","unavailable"].includes(r.status))box.append(node("p","No validated report is available for this run."));
  const events=node("article",null,"panel"), log=node("div",null,"qa-log");
  events.append(node("h3","Activity log"),log);
  log.dataset.run=r.id;log.tabIndex=0;
  log.setAttribute("role","log");log.setAttribute("aria-label","QA activity");
  for(const e of r.log){
    const line=node("div"), time=node("time",new Date(e.at).toLocaleTimeString());
    time.title=date(e.at);line.append(time,node("span",e.message));log.append(line);
  }
  const checks=node("article",null,"panel");checks.append(node("h3","Checks"));
  for(const c of r.checks){
    const line=node("div",null,"qa-check");
    const description=node("span",c.name+" · "+(c.expected||c.target));
    if(c.reason)description.append(node("small",(c.attempted?"Attempted · ":"Could not start · ")+c.reason,"qa-check-reason"));
    line.append(description,node("small",c.target),pill(c.status));checks.append(line);
  }
  right.append(box,events,checks);
  if(same&&prevWasFocused)log.focus({preventScroll:true});
  log.scrollTop=follow?log.scrollHeight:offset;
  if(snap.qa_matrix?.length){
    const more=node("details");more.append(node("summary","Current candidate evidence"));
    const matrix=table("Criterion by platform",snap.qa_matrix,[["Criterion",r=>r.criterion],colTitle,["Platform",r=>r.platform],colStatus,["Candidate",r=>r.candidate]],inspectRow);
    more.open=!!expanded;more.append(matrix);right.append(more);
  }
}

async function settingsView(generation){
  const [s,checks,models]=await Promise.all([api("/api/settings"),api("/api/connections"),api("/api/codex-models").catch(()=>[])]);
  if(!beginView(generation,[s,checks,models]))return;
  const draft=structuredClone(s.settings);
  delete draft.engineering_team;
  const p=panel("Models by department");
  const shortcut=node("a","Design the Engineering workflow ↗","flow-link");
  shortcut.href="#Engineering%20Teams";p.append(shortcut);
  p.append(node("small","Choose a default model and override it where needed. Changes apply to the next call across projects."));
  const matrix=node("div",null,"engine-matrix");
  p.append(matrix);
  const head=node("div",null,"engine-row engine-head");
  const captions={engine:"Engine",provider:"Provider",model:"Native model ID",reasoning_effort:"Reasoning",connection:"Connection",variant:"Variant"};
  for(const caption of ["Role",...Object.values(captions)])head.append(node("span",caption));
  head.setAttribute("aria-hidden","true");
  matrix.append(head);
  const followers=[];
  for(const conflict of s.migration_conflicts||[]){
    p.append(node("p","Conflicting legacy presets for "+(s.role_labels?.[conflict]||conflict)+" currently inherit the default. Review and save the desired override.","stage-blocker"));
  }
  function editor(title,initial,optional,commit){
    const group=node("div",null,"engine-row");
    group.setAttribute("role","group");group.setAttribute("aria-label",title);
    const name=node(optional?"label":"div",null,"engine-role");
    const enabled=node("input");enabled.type="checkbox";enabled.checked=!!initial;
    enabled.setAttribute("aria-label","Override default for "+title);
    if(optional)name.append(enabled);
    name.append(node("strong",title.replaceAll("_"," ")));
    group.append(name);matrix.append(group);
    const base=initial||draft.default;
    const fields={};
    function field(key,label,choices,value){
      const input=node(choices?"select":"input");
      input.setAttribute("aria-label",title+" · "+label);
      if(choices)for(const item of choices){const o=node("option",item||"Default");o.value=item;input.append(o);}
      input.value=value||"";fields[key]=input;
      const wrapper=node("label",null,"engine-field");
      wrapper.append(node("span",captions[key]),input);group.append(wrapper);
    }
    field("engine","Engine",s.engines,base.engine);
    const providers=()=>s.providers.filter(x=>x.engines.includes(fields.engine.value)).map(x=>x.id);
    field("provider","Provider",providers(),base.provider);
    field("model","Native model ID",null,base.model);
    const manual=fields.model;manual.required=true;
    const picker=node("select");
    picker.setAttribute("aria-label",manual.getAttribute("aria-label"));
    function syncModel(){
      const previous=fields.model, value=previous.value;
      const usePicker=fields.engine.value==="codex"&&!fields.connection.value&&models.length;
      const next=usePicker?picker:manual;
      if(usePicker){
        options(picker,[...new Set([value,...models])]);
        const custom=node("option","Enter another ID...");custom.value="";picker.append(custom);
      }
      next.value=value;
      if(previous!==next){previous.replaceWith(next);fields.model=next;}
    }
    picker.onchange=event=>{
      if(picker.value)return;
      event.stopPropagation();
      picker.replaceWith(manual);fields.model=manual;
      manual.disabled=false;manual.value="";
      manual.dispatchEvent(new Event("input",{bubbles:true}));
      manual.focus();
    };
    field("reasoning_effort","Reasoning effort",["",...(s.efforts_by_engine?.[base.engine]||s.efforts||[])],base.reasoning_effort);
    field("connection","Named connection",null,base.connection);
    field("variant","OpenCode variant",null,base.options?.variant);
    function options(el,values){const old=el.value;el.replaceChildren();for(const v of values){const o=node("option",v||"Default");o.value=v;el.append(o);}if(values.includes(old))el.value=old;}
    fields.engine.onchange=()=>{options(fields.provider,providers());options(fields.reasoning_effort,["",...(s.efforts_by_engine?.[fields.engine.value]||s.efforts||[])]);};
    function update(){
      const value={engine:fields.engine.value,provider:fields.provider.value,model:fields.model.value,reasoning_effort:fields.reasoning_effort.value||null};
      if(fields.connection.value)value.connection=fields.connection.value;
      if(fields.variant.value && value.engine==="opencode")value.options={variant:fields.variant.value};
      commit(optional&&!enabled.checked?null:value);
      sync();if(!optional)followers.forEach(fn=>fn());
    }
    function sync(){
      if(optional&&!enabled.checked){
        if(fields.model===picker){picker.replaceWith(manual);fields.model=manual;}
        fields.engine.value=draft.default.engine;
        fields.engine.onchange();
        for(const k of ["provider","model","reasoning_effort","connection"])fields[k].value=draft.default[k]||"";
        fields.variant.value=draft.default.options?.variant||"";
      }
      syncModel();
      for(const [key,f] of Object.entries(fields)){
        f.disabled=(optional&&!enabled.checked)||(key==="variant"&&fields.engine.value!=="opencode");
        f.title=f.value||(key==="reasoning_effort"?"Provider default":f.getAttribute("aria-label"));
      }
    }
    group.onchange=update;if(optional)followers.push(sync);sync();
  }
  editor("Default",draft.default,false,v=>draft.default=v);
  for(const role of s.roles)editor(role==="engineering"?"Engineering":s.role_labels?.[role]||role,draft.areas[role],true,v=>{if(v)draft.areas[role]=v;else delete draft.areas[role];});
  button(p,"Save role settings",()=>{
    if(matrix.querySelector?.("input[required]:invalid"))throw Error("Enter a native model ID before saving.");
    return act("settings",{settings:draft,revision:s.revision});
  });
  const test=panel("Connection checks"), role=node("select");test.classList.add("engine-strip");
  role.setAttribute("aria-label","Saved role");
  role.onchange=e=>e.stopPropagation();
  role.oninput=e=>e.stopPropagation();
  for(const name of ["default",...s.roles]){const o=node("option",s.role_labels?.[name]||name);o.value=name;role.append(o);}
  test.append(role);role.title="Tests use the saved selection and may invoke the native provider.";
  button(test,"Test saved role",()=>confirm("Send one native request?")&&act("connection-test",{role:role.value}));
  button(test,"Discover OpenCode models",()=>confirm("Read the local OpenCode catalog?")&&act("catalog-refresh"));
  table("Connection check history",checks,[["Role",r=>s.role_labels?.[r.role]||r.role],
    ["Model",r=>r.selection?.model],["Status",r=>badge(r.state||r.status)],
    ["Recorded",r=>r.created_at||(r.created?new Date(r.created*1000).toLocaleString():"")],
    ["Next step",r=>r.remediation||r.error||""]],inspectRow);
  if(s.connection_registry){
    const reg=structuredClone(s.connection_registry), cp=panel("Named provider connections");
    cp.append(node("p","Native profiles refer to operator-owned configuration. Credentials stay in the native provider."));
    const list=node("div",null,"engine-connections");cp.append(list);
    function connection(name,item){
      const group=node("div",null,"engine-connection"), grid=group;list.append(group);
      const controls={};
      function input(key,label,values,value){
        const l=node("label",label),f=node(values?"select":"input");
        if(values)for(const v of values){const o=node("option",v);o.value=v;f.append(o);}
        f.value=value||"";controls[key]=f;l.append(f);grid.append(l);
      }
      input("name","Connection name",null,name);
      input("engine","Engine",s.engines,item.engine);
      const providers=()=>s.providers.filter(p=>p.engines.includes(controls.engine.value)).map(p=>p.id);
      input("provider","Provider",providers(),item.provider);
      input("native_profile","Native profile",null,item.native_profile);
      const envLabel=node("label","Environment refs (JSON)");
      const env=node("textarea");env.placeholder='{"OPENAI_API_KEY":"MY_OPENAI_API_KEY"}';
      env.rows=1;env.value=item.environment?JSON.stringify(item.environment):"";
      envLabel.append(env);grid.append(envLabel);
      controls.engine.onchange=()=>{
        controls.provider.replaceChildren();
        for(const v of providers()){const o=node("option",v);o.value=v;controls.provider.append(o);}
      };
      const update=()=>{
        env.setCustomValidity("");
        if(name)delete reg.connections[name];
        name=controls.name.value;
        if(name){
          const entry={engine:controls.engine.value,provider:controls.provider.value,native_profile:controls.native_profile.value};
          if(env.value.trim()){
            try{entry.environment=JSON.parse(env.value);env.setCustomValidity("");}
            catch(e){env.setCustomValidity("Enter a JSON object of variable names.");env.reportValidity();return;}
          }
          reg.connections[name]=entry;
        }
      };
      group.onchange=update;
      button(group,"Remove",()=>{delete reg.connections[name];group.remove();dirty=true;});
    }
    for(const [name,item] of Object.entries(reg.connections))connection(name,item);
    button(cp,"Add connection",()=>{connection("",{engine:s.engines[0],provider:s.providers.find(p=>p.engines.includes(s.engines[0]))?.id});dirty=true;});
    button(cp,"Save connections",()=>{
      for(const input of cp.querySelectorAll("textarea"))if(!input.reportValidity())return;
      return act("provider-connections",{registry:reg,revision:s.connection_revision});
    });
  }
}

let infraResource=null, infraTab="Overview", openedConsole=null;
function infraAction(action){
  return ({"infra.quick":"Provider setup","infra.check":"Check readiness","infra.setup":"Set up provider","infra.install_qemu":"Install QEMU",
    "infra.start":"Start VM","infra.stop":"Shut down VM","infra.restart":"Restart VM","infra.force_stop":"Force stop"})[action]
    ||action.replace("infra.","").replaceAll("_"," ");
}
const providers={sandbox:"Windows Sandbox",windows:"Windows",linux:"Linux",static_web:"Local Chromium",web:"Docker web",android:"Android",ios:"iOS"};
function infraInput(parent,title,value="",placeholder="",type="text"){
  const label=node("label",title), field=node("input");
  field.type=type; field.value=value;field.placeholder=placeholder;
  field.oninput=()=>dirty=true;
  label.append(field);parent.append(label);return field;
}
async function openConsole(vm){
  const session=await api("/api/session"), dialog=node("dialog",null,"vm-console"), screen=node("canvas");
  const toolbar=node("div",null,"vm-tools"), status=node("span","Connecting…");
  screen.tabIndex=0;screen.setAttribute("aria-label","Guest desktop");
  toolbar.append(node("strong",vm.platform+" / "+vm.id.slice(0,8)),status);
  const ticket=crypto.randomUUID().replaceAll("-","");
  let control=false, chain=Promise.resolve(), running=true, lastMove=0;
  async function send(data){
    const r=await fetch("/api/console",{method:"POST",headers:{"Content-Type":"application/json","X-Supervisor-CSRF":session.csrf},
      body:JSON.stringify({instance:vm.id,agency:!!vm.agency,session:ticket,...data})});
    if(!r.ok)throw Error("Console unavailable. Check VM power and reconnect.");
    return r;
  }
  function input(data){
    if(!control)return;
    chain=chain.then(()=>send(data)).catch(e=>{status.textContent=e.message;});
  }
  if(!vm.agency)button(toolbar,"Toggle control",()=>{control=!control;status.textContent=control?"Keyboard and mouse active":"Observe only";screen.focus();});
  if(vm.agency)button(toolbar,"Take over / release",async()=>{
    if(control){control=false;await send({op:"release"});dialog.close();return;}
    if(!confirm("Pause this visual test for up to 90 seconds? The interrupted test will be discarded and must run again."))return;
    try{await send({op:"takeover",confirm:vm.id});control=true;screen.focus();
      if(!running)await send({op:"release"});
    }catch{alert("Takeover requires an active visual interaction. The VM may still be starting or the test may have finished.");}
  });
  button(toolbar,"Ctrl+Alt+Del",()=>input({op:"keys",codes:["ctrl","alt","delete"]}));
  button(toolbar,"Full screen",()=>document.fullscreenElement?document.exitFullscreen():dialog.requestFullscreen());
  button(toolbar,"Capture",()=>{const link=node("a");link.href=screen.toDataURL();link.download="desktop.png";link.click();});
  button(toolbar,"Close",()=>dialog.close());
  const live=node("div","Reading guest counters…","vm-counters");
  async function counters(){
    if(!running)return;
    try{
      const m=await (await send({op:"metrics"})).json();
      live.textContent=[m.power,m.cpus+" vCPUs",m.memory+" MiB RAM",m.read+" MiB read",m.written+" MiB written"].join("   ·   ");
    }catch{live.textContent="Guest counters unavailable";}
    setTimeout(counters,5000);
  }
  if(!route().record)button(toolbar,"New tab",()=>window.open(vm.agency?
    "/#Independent%20QA?vm="+encodeURIComponent(vm.id):"/#Infrastructure?record="+vm.id,"_blank","noopener"));
  counters();
  dialog.append(toolbar,screen,live);document.body.append(dialog);dialog.showModal();
  dialog.onclose=()=>{running=false;if(control&&vm.agency)send({op:"release"}).catch(()=>{});dialog.remove();};
  const keys={Enter:"ret",Space:"spc",Escape:"esc",Period:"dot",Quote:"apostrophe",BracketLeft:"bracket_left",BracketRight:"bracket_right",Backquote:"grave"};
  screen.onkeydown=e=>{
    if(!control||["Shift","Control","Alt","Meta"].includes(e.key))return;
    e.preventDefault();
    const code=keys[e.code]||e.code.replace(/^(Key|Digit|Arrow)/,"").toLowerCase();
    input({op:"keys",codes:[e.ctrlKey&&"ctrl",e.altKey&&"alt",e.shiftKey&&"shift",code].filter(Boolean)});
  };
  function pointer(e,button,down){
    const r=screen.getBoundingClientRect(), norm=f=>Math.round(Math.min(1,Math.max(0,f))*32767);
    input({op:"pointer",x:norm((e.clientX-r.left)/r.width),y:norm((e.clientY-r.top)/r.height),button,down});
  }
  screen.oncontextmenu=e=>e.preventDefault();
  screen.onpointerdown=e=>{screen.focus();screen.setPointerCapture(e.pointerId);pointer(e,["left","middle","right"][e.button],true);};
  screen.onpointerup=e=>pointer(e,["left","middle","right"][e.button],false);
  screen.onpointermove=e=>{if(Date.now()-lastMove>80){lastMove=Date.now();pointer(e);}};
  screen.onwheel=e=>{if(control){e.preventDefault();const b=e.deltaY>0?"wheel-down":"wheel-up";pointer(e,b,true);pointer(e,b,false);}};
  async function frame(){
    if(!running)return;
    try{
      if(!document.hidden){
        const r=await send({op:"frame"}), bitmap=await createImageBitmap(await r.blob());
        screen.width=bitmap.width;screen.height=bitmap.height;screen.getContext("2d").drawImage(bitmap,0,0);bitmap.close();
        status.textContent=control?"Keyboard and mouse active":"Observe only";
      }
      setTimeout(frame,300);
    }catch(e){
      screen.getContext("2d").clearRect(0,0,screen.width,screen.height);
      status.textContent=e.message;
      if(vm.agency&&running){
        try{
          const data=await api("/api/agency-leases");
          if(!data.leases.some(l=>l.id===vm.id&&!l.cancelled)){
            status.textContent="This QA desktop has closed. Close the viewer to see current desktops.";
            running=false;return;
          }
        }catch{}
      }
      setTimeout(frame,2000);
    }
  }
  frame();
}
function locationField(parent,title,value,kind="folder",hint=""){
  const row=node("div",null,"location-field");
  parent.append(row);
  const input=infraInput(row,title,value,hint||"Browse or paste an absolute path");
  const browse=node("button","Browse…","secondary");browse.type="button";row.append(browse);
  const error=node("small",null,"intake-error");row.append(error);
  browse.onclick=async()=>{
    browse.disabled=true;browse.textContent="Choosing…";error.textContent="";dirty=true;
    try{
      const choice=await operatorPost("/api/browse",{kind});
      if(choice.path){input.value=choice.path;input.dispatchEvent(new Event("input",{bubbles:true}));}
    }catch(e){error.textContent=e.message;}
    finally{browse.disabled=false;browse.textContent="Browse…";}
  };
  return input;
}
function installationPanel(parent,v){
  const box=node("details",null,"location-panel"),summary=node("summary",v.configured?
    (v.shared?"Shared infrastructure":"Workspace installation")+" · "+v.installation:"Storage and imports");
  box.open=!v.configured;box.append(summary);parent.append(box);

  if(!v.switchable){box.append(node("p","This workspace has an existing project binding. Use a new workspace to change the shared installation."));return;}
  const error=node("p",null,"intake-error");error.setAttribute("role","alert");
  const connect=async(path,create=false,verify=null)=>{
    if(!path.trim()){error.textContent="Choose a folder first.";return;}
    if(v.shared_root&&path!==v.shared_root&&!confirm("Change the shared installation for all unpinned projects? Existing files will stay in place."))return;
    try{
      error.textContent="Connecting…";infraTab="Summary";
      const connected=await act("infrastructure-installation",{root:path.trim(),create,verify,revision:v.selection_revision});
      byId("message").textContent=connected?.verification?"Connected. Verifying the registered desktop…":"Shared infrastructure connected.";
    }catch(e){error.textContent=e.message;error.scrollIntoView({block:"nearest"});}
  };
  if(v.configured&&!v.shared&&v.installation!==v.shared_root)
    button(box,"Share this installation",()=>connect(v.installation));
  if(v.shared_root&&!v.shared)button(box,"Use shared installation",()=>connect(v.shared_root));
  const ordered=[...(v.discovered||[])].sort((a,b)=>Number(b.platforms.includes(infraResource))-Number(a.platforms.includes(infraResource)));
  const others=node("details");others.append(node("summary","Other installations"));
  box.append(node("h3","Existing installations and golden images"));
  for(const inst of ordered){
    const card=node("div",null,"found-install");
    card.append(node("strong",inst.platforms.map(k=>providers[k]||k).join(" · ")),node("p",inst.path));
    for(const item of inst.images){
      card.append(node("small",item.disk||"Disk path unavailable"));
      if(item.missing.length)card.append(node("p","Missing disk dependencies. Restore these files before verification.","intake-error"),...item.missing.map(path=>node("small",path)));
      else card.append(node("p",inst.path===v.installation&&v.inventory?.[item.platform]?.status==="ready"?"Verified and ready":"Registered disk found. Verification uses disposable VMs."));
    }
    if(inst.path===v.installation)card.append(badge("Connected"));
    else if(inst.images.length!==inst.platforms.length||inst.images.some(i=>!i.missing.length)){
      const target=inst.images.find(i=>i.platform===infraResource&&!i.missing.length);
      if(target){

        button(card,"Connect and verify "+providers[target.platform],()=>connect(inst.path,false,target.platform));
      }else button(card,"Use existing installation",()=>connect(inst.path));
    }
    (inst.platforms.includes(infraResource)?box:others).append(card);
  }
  if(others.children.length>1)box.append(others);
  if(!v.discovered?.length)box.append(node("p","No registered images found in known locations. Browse to an existing managed folder or create one below."));
  const more=node("details");more.append(node("summary","Browse or create a different installation"));more.open=!v.configured&&!ordered.length;
  box.append(more);
  const existing=locationField(more,"Other existing installation","");
  button(more,"Connect folder",()=>connect(existing.value));
  more.append(node("h3","Create a shared installation"));
  const path=locationField(more,"Storage folder",v.default_root);
  button(more,"Create and connect",()=>connect(path.value,true));
  box.append(error);
}
function setupForm(p,v,run,hostInfo){
  const key=infraResource,desktop=["windows","linux"].includes(key),h=v.host;
  const form=node("div",null,"setup-flow");
  if(desktop&&v.inventory[key].registered){
    p.append(node("h3",providers[key]+" image connected"),
      node("p","Use the enrolled image for testing. Reverification does not rebuild it."));
    button(p,"Reverify existing image",()=>confirm("Run the disposable desktop, negative, guest and build checks?")?run("infra.check",{platform:key}):null);
    const more=node("details");
    more.append(node("summary",key==="windows"?"Advanced · Use another Windows ISO or a prepared disk":"Advanced · Use a different Linux disk"),
      node("p","Automatic downloads are offered in installations without a registered "+providers[key]+" image. Use a separate installation for a new build to keep this registration."),form);
    p.append(more);
  }else p.append(form);
  const note=node("p",null,"setup-note");note.setAttribute("role","status");
  const metrics=node("p",hostInfo);metrics.id="provider-host";
  form.append(node("h3","Host tools"),metrics);
  const info=v.inventory[key];
  if(info.registered&&!desktop)form.append(node("p","Already registered. Use Summary to verify this provider without reinstalling. Only choose new media to change it."));
  let media,qemu,tools,index,accel,browser,docker,installDocker,mode,evaluation;
  const guided=()=>mode?.value==="guided";
  const show=(message,field)=>{
    note.textContent=message;note.className="setup-note intake-error";
    field?.focus({preventScroll:true});note.scrollIntoView({block:"nearest"});
  };
  if(desktop){
    form.append(node("p",h.qemu?"QEMU detected · Both tools found":"QEMU missing · Choose a folder containing qemu-img and qemu-system-x86_64."));
    qemu=locationField(form,"QEMU folder",h.qemu||h.defaults.qemu);
    if(!h.qemu&&h.winget)button(form,"Install QEMU with WinGet",async()=>{
      if(confirm("Install QEMU in the selected folder and accept package and source agreements?")){
        try{await run("infra.install_qemu",{platform:"qemu",directory:qemu.value.trim(),authorize:true,licenses:true});}
        catch(e){show(e.message,qemu);}
      }
    });
    const label=node("label","Acceleration");accel=node("select");
    for(const a of [h.accel,"tcg"]){const o=node("option",a==="tcg"?"Software (slower)":a.toUpperCase());o.value=a;accel.append(o);}
    if(!h.accelerated)accel.value="tcg";
    label.append(accel);form.append(label,node("h3","Prepare a new "+providers[key]+" image"));
    const method=node("label","Image source");mode=node("select");method.append(mode);form.append(method);
    const guide=node("div"),local=node("div");
    if(!info.registered){
      const option=node("option",key==="windows"?"Prepare Windows Server 2022 Evaluation":"Download Debian 12 and prepare an XFCE desktop");
      option.value="guided";mode.append(option);
      if(key==="windows"){
        guide.append(node("p","English x64 · 180-day evaluation · Desktop Experience, index 2. Windows setup needs Windows Hypervisor Platform and 6 GiB guest RAM. Supervisor verifies the ISO, downloads pinned tools and drivers, and caches the base."));
        const link=node("a","Register at Microsoft Evaluation Center");
        link.href="https://www.microsoft.com/en-us/evalcenter/evaluate-windows-server-2022";
        link.target="_blank";link.rel="noopener noreferrer";guide.append(link);
        evaluation=infraInput(guide,"I registered with Microsoft and am authorized to use this evaluation.","","","checkbox");
      }else guide.append(node("p","Supervisor verifies the Debian cloud image and tools, then starts a temporary networked VM to install XFCE and the QEMU guest agent. The prepared base is cached locally."));
    }
    const custom=node("option",key==="windows"?"Use my Windows ISO or prepared disk":"Use my prepared Linux disk");custom.value="local";mode.append(custom);
    local.append(node("p",key==="windows"?"Fast setup uses a trusted, powered-off BIOS disk with QEMU Guest Agent and the VirtIO serial driver. VHD and VHDX are converted once. Windows 11 requires UEFI and a virtual TPM, which this profile lacks.":"Choose a graphical disk running QEMU Guest Agent and a ZIP containing appimagetool."));
    form.append(guide,local);
    media=locationField(local,key==="windows"?"Windows ISO, QCOW2, VHD or VHDX":"Graphical Linux QCOW2 disk","","media");
    if(key==="windows"){
      index=infraInput(local,"Windows edition index","1","","number");index.min=1;index.max=256;
      const update=()=>index.parentElement.hidden=!/\.iso$/i.test(media.value.trim());
      media.addEventListener("input",update);update();
    }else tools=locationField(local,"Guest tools ZIP","","tools");
    const toggle=()=>{local.hidden=guided();guide.hidden=!guided();};
    mode.onchange=toggle;toggle();
  }else if(key==="static_web")browser=locationField(form,"Chromium executable","","browser","Leave blank for automatic discovery");
  else if(key==="web"){
    form.append(node("p",h.docker?"Docker CLI detected. Start Docker Desktop before checking readiness.":"Choose an existing Docker folder or authorize installation."));
    docker=locationField(form,"Docker folder",h.docker||h.defaults.docker);
    if(!h.docker)installDocker=infraInput(form,"Install Docker here if the CLI is missing.","","","checkbox");
  }else form.append(node("p","Enroll the testing node with native_setup before verification."));
  const consent=infraInput(form,"I authorize setup, downloads and disposable tests, and accept applicable licenses.","","","checkbox");
  const go=node("button","Set up and verify","primary");form.append(note,go);
  const hint=()=>{
    note.className="setup-note";
    go.textContent=guided()?(key==="windows"?"Prepare Windows and verify":"Download, prepare and verify"):"Set up and verify";
    note.textContent=desktop&&!guided()&&!media.value.trim()?"Choose installation media above or connect an existing installation.":!consent.checked?"Review the permissions above before starting.":"Ready to submit setup.";
  };
  form.addEventListener("input",hint);hint();
  go.onclick=async()=>{
    if(desktop&&!qemu.value.trim())return show("Choose the folder containing both QEMU tools.",qemu);
    if(guided()&&evaluation&&!evaluation.checked)return show("Register with Microsoft and confirm eligibility, or choose your own ISO.",evaluation);
    if(key==="windows"&&(guided()||/\.iso$/i.test(media.value.trim()))&&(!h.accelerated||h.accel!=="whpx"||accel.value!=="whpx"))return show("Windows ISO builds require Windows Hypervisor Platform and WHPX.",accel);
    if(desktop&&!guided()&&!media.value.trim())return show("Choose "+(key==="windows"?"a Windows ISO, QCOW2, VHD or VHDX.":"a graphical Linux QCOW2 disk."),media);
    if(desktop&&!guided()&&!(key==="windows"?/\.(iso|qcow2|vhd|vhdx)$/i:/\.qcow2$/i).test(media.value.trim()))return show("This file type is not supported for "+providers[key]+".",media);
    if(key==="linux"&&!guided()&&!tools.value.trim()&&!info.registered)return show("Choose a guest tools ZIP or use the guided Debian download.",tools);
    if(!guided()&&index&&!index.parentElement.hidden&&(!index.value||!index.checkValidity()))return show("Choose a Windows edition index between 1 and 256.",index);
    if(!consent.checked)return show("Check the authorization box before starting setup.",consent);
    go.disabled=true;note.textContent="Submitting setup…";
    try{
      await run("infra.setup",{platform:key,guided:guided(),evaluation:!!evaluation?.checked,qemu:qemu?.value.trim(),accel:accel?.value,media:guided()?undefined:media?.value.trim(),index:guided()?undefined:index?.value,
        tools:guided()?undefined:tools?.value.trim(),browser:browser?.value.trim(),docker:docker?.value.trim(),install_docker:!!installDocker?.checked,authorize:true,licenses:true});
    }catch(e){go.disabled=false;show(e.message);}
  };
}
const infraGroups=[
  ["Windows Sandbox",["sandbox"]],
  ["QEMU desktops",["windows","linux"]],
  ["Web testing",["static_web","web"]],
  ["Devices",["android","ios"]]
];
const compactInfra="/api/infrastructure?compact=1";
const activeJob=j=>["queued","preparing","running"].includes(j?.state);
function providerJob(v,key){
  const jobs=v.jobs.filter(j=>j.target===key);
  return jobs.find(activeJob)||jobs[0];
}
function providerReady(v,key){
  const job=providerJob(v,key);
  if(activeJob(job)||job?.error)return false;
  if(key==="qemu")return !!v.host.qemu;
  if(key==="web"&&!v.host.docker)return false;
  if(["windows","linux"].includes(key)&&!providerReady(v,"qemu"))return false;
  return v.inventory?.[key]?.status==="ready";
}
function infrastructureStatus(v){
  const header=byId("freshness");
  header.replaceChildren();
  for(const [label,keys] of infraGroups){
    const ok=keys.every(key=>providerReady(v,key));
    const chip=node("span",label,"infra-chip "+(ok?"is-ready":"needs-setup"));
    chip.title=label+(ok?" ready":" needs attention");
    chip.setAttribute("aria-label",chip.title);
    header.append(chip);
  }
}
let admissions=Promise.resolve();
async function queueProvider(view,key){
  let v=await api(compactInfra);
  if(view.configured?v.selection_revision!==view.selection_revision:
      v.configured?v.installation!==view.default_root:v.selection_revision!==view.selection_revision)
    throw Error("The installation changed. Refresh before setup.");
  if(!v.configured){
    if(v.shared_root||!v.switchable)throw Error("Reconnect the saved installation in Advanced.");
    await act("infrastructure-installation",{root:"@managed",revision:v.selection_revision});
    v=await api(compactInfra);
    if(!v.configured||v.installation!==view.default_root)throw Error("Check the installation in Advanced.");
  }
  if(activeJob(providerJob(v,key)))return;
  const check=!!v.inventory?.[key]?.registered;
  if(check!==!!view.inventory?.[key]?.registered)throw Error("Registration changed. Refresh before setup.");
  const payload=check?{platform:key,check:true}:{platform:key,authorize:true,licenses:true,
    evaluation:key==="windows",install_docker:key==="web"&&!view.host.docker};
  await act("infrastructure",{action:"infra.quick",payload,revision:v.revision});
  byId("message").textContent="";
}
function requestSetup(v,keys){
  const pending=keys.filter(key=>!activeJob(providerJob(v,key)));
  const fresh=pending.filter(key=>!v.inventory?.[key]?.registered);
  const approvals=[];
  if(fresh.includes("sandbox"))approvals.push("Enable Windows Sandbox if needed. Windows may request administrator approval. Supervisor will never restart your computer.");
  if(fresh.includes("windows"))approvals.push("I registered with Microsoft for Windows Server 2022 Evaluation and accept its evaluation terms.");
  if(fresh.includes("web")&&!v.host.docker)approvals.push("Install Docker Desktop and accept its license.");
  if(!v.host.qemu&&fresh.some(k=>["qemu","windows","linux"].includes(k)))
    approvals.push("Install QEMU with WinGet and accept the source and package agreements.");
  if(approvals.length&&!confirm(approvals.join("\n\n")))return;
  for(const key of pending){
    admissions=admissions.then(()=>queueProvider(v,key)).catch(e=>byId("message").textContent=e.message);
  }
}
function setupProgress(box,v,job){
  byId("content").dataset.pollInfra="yes";
  const steps=job.steps||[], step=steps.at(-1);
  const bar=node("progress"), label=step?.label||"Queued";
  bar.setAttribute("aria-label",label);
  const milestone=steps.findLast(s=>s.percent!=null);
  const elapsed=node("small","Elapsed "+duration(Math.max(0,Date.now()/1000-job.updated)));
  elapsed.dataset.jobStarted=job.updated;
  let estimate="";
  if(step?.total>0){
    bar.max=step.total;bar.value=step.received;
    estimate=" · "+Math.floor(100*bar.value/bar.max)+"%";
    if(step.remaining>0)estimate+=" · ~"+duration(Math.ceil(step.remaining))+" left to download";
  }else{
    if(milestone){bar.max=100;bar.value=milestone.percent;}
    const prior=v.jobs.find(j=>j.target===job.target&&j.action===job.action&&j.state==="completed"&&
      j.steps?.[0]?.label===steps[0]?.label&&j.steps?.length);
    const left=prior&&prior.updated-prior.steps[0].at-(Date.now()/1000-job.updated);
    if(left>0)estimate=" · ~"+duration(Math.ceil(left))+" left based on last run";
  }
  box.append(node("span",label+estimate),bar,elapsed);
}
function overviewButton(text,click,disabled=false){
  const b=node("button",text,"secondary");b.disabled=disabled;b.onclick=click;return b;
}
function groupControl(v,label,keys){
  const desktops=keys.includes("windows");
  const targets=desktops?["qemu"]:keys.filter(k=>!providerReady(v,k));
  const installed=desktops?providerReady(v,"qemu")&&v.host.qemu_verified:!targets.length;
  if(installed)return node("strong","Installed ✓","is-ready");
  const busy=[...keys,...targets].some(k=>activeJob(providerJob(v,k)));
  const setup=overviewButton("Setup",()=>requestSetup(v,targets),keys.includes("ios")||busy);
  setup.setAttribute("aria-label","Setup "+label);
  return setup;
}
function windowsChoice(v,key){
  const preferred=v.inventory?.sandbox?.preferred||"sandbox";
  const backend=key==="sandbox"?"sandbox":"qemu";
  if(preferred===backend)return node("span","QA default","qa-default");
  return overviewButton("Make default",async()=>{
    try{
      await act("infrastructure",{action:"infra.quick",payload:{platform:"sandbox",prefer:backend},revision:v.revision});
      dirty=false;await refresh();
    }catch(e){byId("message").textContent=e.message;}
  },!providerReady(v,key)||activeJob(providerJob(v,key))||activeJob(providerJob(v,"sandbox")));
}
function sandboxPanel(v,parent,manage){
  const box=node("section",null,"panel infra-group sandbox-card"),line=node("div",null,"infra-line");
  const job=providerJob(v,"sandbox"),info=v.inventory?.sandbox||{},ok=providerReady(v,"sandbox");
  const busy=activeJob(job),restart=info.status==="Requires restart",unsupported=info.status==="unsupported";
  const status=busy?"Checking…":restart?"Requires restart":unsupported?"Unsupported":ok?"Installed ✓":job?.error?"Failed":"Not set up";
  const actions=node("div",null,"sandbox-actions"),choice=windowsChoice(v,"sandbox");
  line.append(node("h3","Windows Sandbox"),node("strong",status,ok?"is-ready":"needs-setup"));
  if(choice.tagName==="BUTTON")actions.append(choice);
  else line.append(choice);
  line.append(actions);
  const check=info.registered?"Check":"Setup";
  const action=overviewButton(check,()=>requestSetup(v,["sandbox"]),busy||restart||unsupported);
  action.setAttribute("aria-label",check+" Windows Sandbox");
  if(!ok||!manage)actions.append(action);
  if(manage)actions.append(overviewButton("Manage",()=>manage("sandbox")));
  box.append(line);parent.append(box);
  if(busy)setupProgress(box,v,job);
  else if(job?.error)box.append(node("small",job.error,"intake-error"));
  else if(unsupported)box.append(node("small","Requires a supported Windows 11 24H2 or newer host."));
  else if(restart)box.append(node("small","Restart Windows when convenient, then run Setup again."));
}
function infrastructureOverview(v){
  const overview=node("div",null,"infra-overview");
  byId("content").append(overview);
  const manage=key=>{infraResource=key;infraTab="Summary";dirty=false;refresh();};
  for(const [label,keys] of infraGroups){
    if(keys.includes("sandbox")){sandboxPanel(v,overview,manage);continue;}
    const devices=keys.includes("ios"), desktops=keys.includes("windows");
    const group=node("section",null,"panel infra-group"), head=node("div",null,"infra-line");
    head.append(node("h3",label),groupControl(v,label,keys));
    group.append(head);overview.append(group);
    if(desktops){
      const job=providerJob(v,"qemu");
      if(activeJob(job))setupProgress(group,v,job);
      else if(job?.error)group.append(node("small",job.error,"intake-error"));
      else if(v.host.qemu&&!v.host.qemu_verified)head.append(node("small","QEMU detected"));
    }
    for(const key of keys){
      const row=node("div",null,"infra-line"), name=providers[key], job=providerJob(v,key);
      const info=v.inventory?.[key], ok=providerReady(v,key), busy=activeJob(job);
      const status=busy?"In progress":ok?"Ready":job?.error||info?.status==="error"?"Failed":
        info?.registered?"Needs attention":"Not set up";
      row.append(node("strong",name),node("span",status,ok?"is-ready":"needs-setup"));
      if(key==="windows")row.append(windowsChoice(v,key));
      group.append(row);
      if(!devices){
        const action=info?.registered?"Check":"Setup";
        const b=overviewButton(action,()=>requestSetup(v,[key]),busy);
        b.setAttribute("aria-label",action+" "+name);
        if(!ok)row.append(b);
        row.append(overviewButton("Manage",()=>manage(key)));
      }
      if(busy)setupProgress(group,v,job);
      else if(job?.error||info?.reason)group.append(node("small",job?.error||info.reason,"intake-error"));
    }
  }
  const footer=node("div",null,"infra-line");
  footer.append(overviewButton("Advanced",()=>manage(infraResource)));
  const link=node("a","Microsoft evaluation registration");
  link.href="https://www.microsoft.com/en-us/evalcenter/evaluate-windows-server-2022";
  link.target="_blank";link.rel="noopener";
  footer.append(link,node("small","Setup authorizes downloads, disposable tests and applicable licenses."));overview.append(footer);
}
async function infrastructureView(generation){
  const v=await api(infraTab==="Overview"&&!route().record?compactInfra:"/api/infrastructure");
  if(generation!==renderGeneration)return;
  if(!infraResource)infraResource=v.inventory?.sandbox?.preferred==="qemu"?"windows":"sandbox";
  const requested=route().record;
  if(requested&&openedConsole!==requested){
    openedConsole=requested;
    const match=v.instances.find(m=>m.id===requested);
    if(match){infraResource=match.platform;infraTab="Console";await openConsole(match);}
  }
  infrastructureStatus(v);
  const hostInfo=v.host.cpu+" logical CPUs · "+v.host.ram+" GiB available · "+v.host.disk+" GiB free on control drive";
  const metrics=byId("provider-host");
  if(metrics&&metrics.textContent!==hostInfo)metrics.textContent=hostInfo;
  const {ram,disk,...stableHost}=v.host;
  if(!beginView(generation,[{...v,host:stableHost}]))return;
  delete byId("content").dataset.pollInfra;
  if(infraTab==="Overview")return infrastructureOverview(v);
  button(byId("content"),"← All providers",()=>{infraTab="Overview";dirty=false;return refresh();});
  const p=panel("Infrastructure"), tree=node("aside"), body=node("div",null,"infra-body"), layout=node("div",null,"infra-layout");
  p.querySelector("h3").remove();p.classList.add("infra");layout.append(tree,body);p.append(layout);
  tree.append(node("h4","Local computer"));
  const choose=(key,label,status)=>{
    const b=node("button",null,"resource"+(key===infraResource?" current":""));
    b.append(node("span","●",providerReady(v,key)?"healthy":"unhealthy"),node("span",label));
    b.title=status;b.onclick=()=>{infraResource=key;infraTab=v.configured?"Summary":"Configure";dirty=false;refresh();};tree.append(b);
  };
  for(const [key,name] of Object.entries(providers)){
    if(["windows","static_web","android"].includes(key))tree.append(node("h5",key==="windows"?"QEMU desktops":key==="static_web"?"Web testing":"Devices"));
    const row=v.inventory?.[key];
    choose(key,name,row?.status||"not configured");
    for(const vm of v.instances.filter(m=>m.platform===key&&m.state!=="off")){
      const b=node("button","↳  "+vm.id.slice(0,8)+"  ·  "+vm.state,"resource guest-item");
      b.onclick=()=>openConsole(vm);tree.append(b);
    }
  }
  const key=infraResource, info=v.inventory?.[key]||{status:"not configured"}, desktop=["windows","linux"].includes(key);
  const title=node("div",null,"infra-title");
  title.append(node("h2",providers[key]),badge(info.status));
  if(key==="windows")title.append(windowsChoice(v,key));
  if(key!=="sandbox")body.append(title);
  const settings=node("details",null,"infra-settings");
  settings.id="infra-installation";
  settings.append(node("summary","Installation & paths"));
  settings.open=!v.configured;
  settings.append(node("p","QEMU · "+(v.host.qemu||"Not detected")+"   |   Docker CLI · "+(v.host.docker||"Not detected"),"tool-summary"));
  const enrolled=v.discovered?.find(item=>item.path===v.installation)?.images.find(i=>i.platform===key);
  if(enrolled?.disk)settings.append(node("p","Enrolled image · "+enrolled.disk,"tool-summary"));
  installationPanel(settings,v);
  body.append(settings);
  if(key==="sandbox"){
    sandboxPanel(v,body);
    body.append(node("p","Hidden desktop per test. Watch from Independent QA without opening a Sandbox window.","sprint-meta"));
    if(info.checked)body.append(node("small","Verified "+new Date(info.checked*1000).toLocaleString()));
    return;
  }
  if(!v.configured)return;
  const run=async(action,payload)=>{
    const prior=infraTab;
    if(["infra.setup","infra.check","infra.install_qemu"].includes(action))infraTab="Monitor";
    try{
      const result=await act("infrastructure",{action,payload,revision:v.revision});
      if(result?.state==="queued")byId("message").textContent=infraAction(action)+" queued.";
      return result;
    }catch(e){infraTab=prior;throw e;}
  };
  const tabs=node("div",null,"infra-tabs");body.append(tabs);
  for(const name of ["Summary","Monitor","Configure","Console","Events"]){
    const b=node("button",name,name===infraTab?"current":"");b.onclick=()=>{infraTab=name;dirty=false;refresh();};tabs.append(b);
  }
  const currentJob=providerJob(v,key)||(desktop&&providerJob(v,"qemu"));
  const busy=activeJob(currentJob);
  if(info.reverify&&!busy)body.append(node("p","This desktop was verified by an older version. Reverify the registered image here without reinstalling or selecting media."));
  if(currentJob&&(busy||infraTab==="Monitor"||info.status==="error"||!info.registered)){
    const panel=node("div",null,"job-progress"), j=currentJob;
    panel.setAttribute("role","status");
    panel.append(node("strong",infraAction(j.action)+" · "+j.state));
    if(busy){
      const bar=node("progress");bar.setAttribute("aria-label","Operation in progress");
      const elapsed=node("small","Elapsed "+duration(Math.max(0,Date.now()/1000-j.updated)));
      elapsed.dataset.jobStarted=j.updated;panel.append(bar,elapsed);
      byId("content").dataset.pollInfra="yes";
    }
    for(const step of j.steps||[])panel.append(node("p",new Date(step.at*1000).toLocaleTimeString()+" · "+step.label));
    if(j.error&&!(j.action==="infra.check"&&(!info.registered||info.reverify&&j.error.startsWith("Registration could not be verified"))))panel.append(node("p",j.error,"intake-error"));
    if(key==="windows"&&j.action==="infra.check"&&j.error==="Restricted guest command failed (exit 1)"){
      panel.append(node("p","The restricted Windows build check failed inside the disposable VM. The previous registration was retained. Reverify the existing image to retry. No reinstall is required for this check."));
    }
    body.append(panel);
  }

  if(!info.registered&&!busy)body.append(node("p","No "+providers[key]+" provider registered here. Connect a previously configured folder or choose Configure to set up a new provider."));
  if(info.reason&&info.reason!==currentJob?.error&&!busy&&info.registered&&!(info.reverify&&info.reason.startsWith("Registration could not be verified")))body.append(node("p",info.reason,"intake-error"));
  const machines=v.instances.filter(r=>r.platform===key);
  function machinesView(){
    if(!desktop||(!machines.length&&(info.status!=="ready"||busy)))return;
    body.append(node("h3","Manual virtual machines"));
    if(info.status==="ready"&&!busy)button(body,"Start VM",()=>run("infra.start",{platform:key}));
    for(const m of machines){
      const row=node("div",null,"vm-row");row.append(node("strong",m.id.slice(0,8)+"  ·  "+m.memory+" MiB"),badge(m.state));
      if(["booting","ready"].includes(m.state))button(row,"Open console",()=>openConsole(m));
      if(m.state==="off"){
        if(m.retained)button(row,"Restart retained overlay",()=>run("infra.restart",{instance:m.id}));
      }else{
        button(row,"Shut down",()=>run("infra.stop",{instance:m.id,retain:true}));
        button(row,"Discard overlay",()=>confirm("Stop and discard this disposable VM?")&&run("infra.stop",{instance:m.id,retain:false}));
        button(row,"Force stop",()=>prompt("Enter the exact instance ID to force stop "+m.id)===m.id&&run("infra.force_stop",{instance:m.id,confirm:m.id,retain:true}));
      }
      body.append(row);
    }
  }
  if(infraTab==="Configure"&&!busy)setupForm(body,v,run,hostInfo);
  if(infraTab==="Console"){
    body.append(node("p",desktop?"Observe first. Toggle control to send keyboard and mouse input. Manual sessions never count as QA evidence.":"Browser console requires a QEMU desktop."));
    machinesView();
  }
  if(["Summary","Monitor"].includes(infraTab)){
    if(infraTab==="Monitor")body.append(node("p","Managed installation · "+v.installation));
    body.append(node("p",info.checked?"Last check "+new Date(info.checked*1000).toLocaleString():"No recent verification. Configure a provider or check an existing registration."));
    if(!busy&&info.registered)button(body,desktop?"Reverify existing image":"Check readiness",()=>!desktop||confirm("Run disposable desktop, negative, guest and build checks on the registered image?")?run("infra.check",{platform:key}):null);
    if(!busy)button(body,"Configure provider",()=>{infraTab="Configure";return refresh();});
    const caps=v.capacity,grid=node("div",null,"infra-metrics");
    for(const [label,value] of [["Host slots",caps.active+" / "+caps.max_active],["Reserved memory",caps.memory_mb+" MiB"],["Manual VMs",machines.length]]){
      const card=node("div");card.append(node("small",label),node("strong",value));grid.append(card);
    }
    body.append(grid);
    if(info.roles?.length)body.append(node("p",info.roles.join("   ·   "),"tool-summary"));
    machinesView();
  }
  if(infraTab==="Events"){
    const history=v.jobs.filter(j=>j.target===key||(desktop&&j.target==="qemu")||machines.some(m=>m.id===j.target));
    if(!history.length)body.append(node("p","No recorded events for this provider."));
    for(const j of history){
      const entry=node("details");entry.append(node("summary",new Date(j.updated*1000).toLocaleString()+"   "+infraAction(j.action)+"   "+j.state));
      for(const step of j.steps||[])entry.append(node("p",new Date(step.at*1000).toLocaleTimeString()+" · "+step.label));
      if(j.error)entry.append(node("p",j.error,"intake-error"));
      body.append(entry);
    }
  }
  if(infraTab==="Events")table("Recent tasks",v.jobs.slice(0,12),[["Operation",r=>infraAction(r.action)],["Target",r=>r.target],["Status",r=>badge(r.state)],["Updated",r=>new Date(r.updated*1000).toLocaleString()]],inspectRow);

  if(infraTab!=="Configure"||!desktop||!info.registered||busy)return;
  const recipe=panel("Image recipe"), source=node("select"), timeout=node("input");
  const sourceLabel=node("label","Approved source"), timeoutLabel=node("label","Provision timeout (seconds)");
  const first=node("option","Registered image");first.value="";source.append(first);
  for(const item of v.sources||[]){const o=node("option",item.id);o.value=item.id;source.append(o);}
  timeout.type="number";timeout.min="60";timeout.max="900";timeout.value="240";
  sourceLabel.append(source);timeoutLabel.append(timeout);const rg=node("div",null,"form-grid");rg.append(sourceLabel,timeoutLabel);recipe.append(rg);
  const payload=()=>({platform:infraResource,source:source.value||null,provision_timeout:Number(timeout.value)});
  for(const [action,label] of [["infra.image_preview","Preview recipe"],["infra.image_recipe","Save recipe"],["infra.image_repair","Repair managed role"],["infra.image_import","Import approved image"]]){
    button(recipe,label,()=>{if(action==="infra.image_preview"||confirm(label+"?"))return run(action,payload());});
  }
  table("Image version inventory",v.images,[["Platform",r=>r.platform],["Version",r=>r.version],["Status",r=>badge(r.selected?"Selected":r.verified?"Verified":"Attention")]],r=>{
    const d=node("dialog",null,"record-dialog");d.append(node("h2",r.platform+" image "+r.version));
    for(const [k,val] of Object.entries(r))d.append(node("p",k.replaceAll("_"," ")+" · "+(typeof val==="object"?JSON.stringify(val):val)));
    button(d,"Select this version",()=>{if(confirm("Activate this compatible version?")){d.close();return run("infra.image_select",{platform:r.platform,version:r.version});}});
    button(d,"Close",()=>d.close());document.body.append(d);d.onclose=()=>d.remove();d.showModal();
  });

}

let kpiFilters={};
async function kpiView(generation){
  const query=new URLSearchParams(Object.entries(kpiFilters).filter(([,v])=>v));
  for(const key of ["since","until"]){
    const date=query.get(key);
    if(date && /^\d{4}-\d{2}-\d{2}$/.test(date))query.set(key,date+"T00:00:00Z");
  }
  const k=await api("/api/kpis"+(query.size?"?"+query:""));
  if(!beginView(generation,[kpiFilters,k]))return;
  const filters=panel("Measurement window and cohort");
  const form=node("form",null,"form-grid"), fields={};
  for(const [key,label] of [["since","Since (UTC)"],["until","Until (UTC, exclusive)"],
      ["task","Task ID"],["queue","Queue"],["attempt","Attempt ID"],["outcome","Outcome"],
      ["role","Role"],["engine","Engine"],["provider","Provider"],["connection","Connection"],
      ["model","Model"],["settings_revision","Settings revision"]]){
    const l=node("label",label), input=node("input");
    input.type=key==="since"||key==="until"?"date":"text";
    input.value=kpiFilters[key]||"";fields[key]=input;l.append(input);form.append(l);
  }
  const apply=node("button","Apply filters","primary");apply.type="submit";form.append(apply);
  form.onsubmit=e=>{e.preventDefault();kpiFilters=Object.fromEntries(Object.entries(fields).map(([key,input])=>[key,input.value]));dirty=false;refresh();};
  button(form,"Clear filters",()=>{kpiFilters={};dirty=false;return refresh();});
  filters.append(form,node("p",(k.scope||"Recorded observations")+" · "+(k.sample_count??0)+" attempts in window."));
  const stageMetrics=statusData.stages||{};
  const seconds=v=>v==null?"Unknown":v.toFixed(2);
  table("Onboarding measurements",stageMetrics.measurements||[],[["Stage",r=>r.stage],["Transitions",r=>r.recorded_transitions],["Wall (s)",r=>seconds(r.elapsed_checkpoint_seconds)],["Active (s)",r=>seconds(r.active_operation_seconds)],["Wait (s)",r=>seconds(r.wait_seconds)],["Unknown (s)",r=>seconds(r.unknown_seconds)]],inspectRow);
  const observed=stageMetrics.operator_measurements||{};
  const count=v=>v==null?"Unknown":String(v);
  stats([["Operator actions",count(observed.operator_actions),observed.cohort||"Unknown"],["Evidence reused",count(observed.evidence_reused),"Accepted receipts"],["Evidence fresh",count(observed.evidence_fresh),"Accepted receipts"],["Resource reuse",count(observed.resource_reuse),"Verified receipts"]]);
  table("Recorded planning calls",(stageMetrics.planning_calls||[]).map((r,i)=>({id:i+1,...r})),[colId,["Outcome",r=>r.outcome],["Seconds",r=>r.seconds],["Model",r=>r.model||"Unknown"]],inspectRow);
  const metrics=k.metrics||[];
  const primary=["requirement_coverage","throughput","first_pass","retry_rate","cycle_median","command_pass"];
  const selectedMetrics=primary.map(id=>metrics.find(m=>m.id===id)).filter(Boolean);
  const value=m=>m.value==null?"Unknown":String(m.value)+(m.unit==="%"||m.unit==="percent"?"%":" "+(m.unit||""));
  stats(selectedMetrics.map(m=>[m.label,value(m),m.samples+" samples"]));
  const scorecard=k.scorecard?.categories||[];
  table("Efficiency scorecard",scorecard,[["Category",r=>r.label],
    ["Recorded measures",r=>r.metrics.map(m=>m.label+": "+value(m)).join(" | ")],
    ["Unrecorded measures",r=>r.unavailable.join(", ").replaceAll("_"," ")]],inspectRow);
  const p=panel("Delivery over time"), series=k.series||[];
  if(!series.length)p.append(node("p","No observations in this window.","empty-state"));
  else {
    const max=Math.max(1,...series.map(x=>(x.accepted||0)+(x.failed||0)+(x.blocked||0)));
    const chart=node("div",null,"bar-chart");chart.setAttribute("role","img");chart.setAttribute("aria-label","Accepted, failed and blocked attempts by date");
    for(const row of series.slice(-30)){
      const col=node("div",null,"bar-column"), stack=node("div",null,"bar-stack");
      col.title=row.date+" · "+(row.accepted||0)+" accepted, "+(row.failed||0)+" failed, "+(row.blocked||0)+" blocked";
      for(const [key,cls] of [["accepted","accepted"],["failed","failed"],["blocked","blocked"]]){
        const segment=node("div",null,cls);segment.style.height=(100*(row[key]||0)/max)+"%";stack.append(segment);
      }
      col.append(stack,node("small",String(row.date||"").slice(5,10)));chart.append(col);
    }
    p.append(chart,node("p","Green · accepted     Red · failed     Amber · blocked"));
  }
  table("Metric dictionary",metrics,[["Metric",r=>r.label],["Family",r=>r.family],["Value",value],["Samples",r=>r.samples],["Coverage",r=>r.coverage]],inspectRow);
  table("Invocation cohorts",k.invocations,[["Role",r=>r.role],["Engine",r=>r.engine],["Provider",r=>r.provider],["Model",r=>r.model],["Calls",r=>r.calls]],inspectRow);
  if(k.limitations?.length){const limits=panel("Data coverage");for(const l of k.limitations)limits.append(node("p",l));}
}
