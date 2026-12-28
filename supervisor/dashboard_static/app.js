"use strict";
const sections = ["Onboarding","Supervisor","Engineering Teams","Independent QA","Infrastructure","KPIs","Settings"];
function route(){
  const [name,query=""]=location.hash.slice(1).split("?");
  return {section:decodeURIComponent(name||"Onboarding"),record:new URLSearchParams(query).get("record")};
}
let selected = route().section, snap = {}, statusData = {};
let dirty=false;
let renderGeneration=0, lastStatusAt=0;
const drafts=new Map();
function recordLink(id){location.hash=encodeURIComponent(selected)+"?record="+encodeURIComponent(id);}
const byId = id => document.getElementById(id);
const node = (tag, text, cls) => {const n=document.createElement(tag); if(text!=null)n.textContent=String(text); if(cls)n.className=cls; return n;};
async function api(path, options) {
  const r=await fetch(path,options); const v=await r.json();
  if(!r.ok)throw Error(v.error || r.statusText); return v;
}
async function act(action,data={}) {
  try {
    const session=await api("/api/session");
    const request_id=crypto.randomUUID().replaceAll("-","");
    const options={method:"POST",headers:{"Content-Type":"application/json","X-Supervisor-CSRF":session.csrf},body:JSON.stringify({action,data,request_id})};
    let v;
    try { v=await api("/api/control",options); }
    catch(e){if(!(e instanceof TypeError))throw e;v=await api("/api/control",options);}
    dirty=false;
    byId("message").textContent=["submit","clarify","approve"].includes(action)?"":"Request recorded: "+JSON.stringify(v);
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
function nav() {
  const n=byId("navigation");n.replaceChildren();
  n.append(node("div","Workspace","nav-label"));
  const icons=["◈","▦","⌘","✓","▤","▥","⚙"];
  sections.forEach((s,i)=>{
    if(s==="Settings")n.append(node("div","Administration","nav-label nav-group"));
    const b=node("button",null,"nav-button"+(s===selected?" selected":""));
    b.append(node("span",icons[i]),document.createTextNode(s));
    if(s===selected)b.setAttribute("aria-current","page");
    b.onclick=()=>{location.hash=s;};n.append(b);
  });
}
async function refresh(){
  const generation=++renderGeneration;
  try {
    const data=await Promise.all([api("/api/status"),api("/api/snapshot")]);
    if(generation!==renderGeneration)return;
    [statusData,snap]=data;
    lastStatusAt=Date.now()/1000;
    if(!location.hash && snap.prepared)selected="Supervisor";
    const progress=statusData.progress||{};
    const job=latestOnboardingJob(statusData.jobs);
    const summary=selected==="Onboarding" && job ?
      "Onboarding "+job.state : progress.status||"Not running";
    byId("freshness").textContent=[statusData.source||"Local project",summary,
      progress.cycle!=null?"Checkpoint "+progress.cycle:null,"Updated "+new Date().toLocaleTimeString(),
      snap.stale?"Records stale":null].filter(Boolean).join(" · ");
    if(!dirty){
      if(drafts.has(selected)){
        const fragment=drafts.get(selected);drafts.delete(selected);
        nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;
        byId("content").replaceChildren(fragment);dirty=true;
      } else await render(generation);
    }
    if(generation!==renderGeneration)return;
    if(dirty && selected==="Onboarding"){
      const card=byId("onboarding-progress");
      if(card)onboardingProgress(statusData.intake||{},statusData.jobs,card);
    }
    const record=route().record;
    if(record && selected==="Engineering Teams"){
      const evidence=await api("/api/evidence/"+encodeURIComponent(record));
      if(generation!==renderGeneration)return;
      for(const old of byId("content").querySelectorAll("[data-evidence-panel]"))old.remove();
      const p=panel("Evidence "+record);p.dataset.evidencePanel="true";details(p,"Candidate evidence",evidence);
    }
  }catch(e){byId("message").textContent=e.message;}
}
for(const event of ["input","change"])byId("content").addEventListener(event,e=>{
  if(selected!=="Independent QA"||e.target.type!=="search")dirty=true;
});
window.addEventListener("hashchange",()=>{
  if(dirty){
    const fragment=document.createDocumentFragment();
    while(byId("content").firstChild)fragment.append(byId("content").firstChild);
    drafts.set(selected,fragment);
  }
  dirty=false;selected=route().section;refresh();
});
let operatorReady=false;
async function startOperatorSession(){
  const params=new URLSearchParams(location.hash.slice(1));
  const capability=params.get("operator");
  if(capability){
    history.replaceState(null,"",location.pathname);
    try{
      const response=await fetch("/api/bootstrap",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({capability})});
      if(!response.ok)throw Error("Operator link expired or already used. Request a new operator link.");
    }catch(error){byId("message").textContent=error.message;return;}
  }
  try{await api("/api/session");}
  catch(error){byId("message").textContent="Open a new operator link using supervisor.py operator-link.";return;}
  operatorReady=true;
  byId("refresh").onclick=refresh;
  await refresh();
}
startOperatorSession();
setInterval(()=>{
  if(operatorReady && !document.hidden && (!dirty || selected==="Onboarding"))refresh();
},15000);
setInterval(()=>{
  if(!document.hidden && selected==="Onboarding")updateIntakeTime();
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
  const s=String(value||"unknown").replaceAll("_"," ");
  return node("span",s,"status-pill "+(/fail|block|regress|stop/i.test(s)?"bad":/deliver|accept|pass|ready|verified/i.test(s)?"good":""));
}
function latestOnboardingJob(jobs=[]) {
  return jobs.find(j=>["submit","clarify","approve"].includes(j.operation));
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
function onboardingProgress(intake,jobs=[],card=null) {
  const job=latestOnboardingJob(jobs);
  const running=["starting","running"].includes(job?.state);
  const failed=["failed","interrupted"].includes(job?.state);
  const preparing=job?.operation==="submit" && job.intake_id && job.intake_id!==intake.intake_id;
  const steps={source:[1,"Inspecting source and context"],draft:[2,"Drafting project contract"],
    checks:[3,"Checking scope and acceptance criteria"],revising:[3,"Revising the draft after review"]};
  const phases={clarification:[3,"Waiting for clarification"],review:[4,"Ready for your review"],
    approved:[5,"Onboarding complete"]};
  let [value,label]=phases[intake.phase] || steps[intake.step] || [0,"Ready to start"];
  if(preparing && (running||failed)) [value,label]=[0,"Preparing project"];
  else if(running && job.operation==="approve") [value,label]=[4,"Applying approval"];
  else if(running && intake.phase!=="investigating") [value,label]=[1,"Preparing review"];
  else if(intake.phase==="error" && !intake.step) label="Preparing review";
  if(!preparing && intake.review_pass && intake.review_limit && ["checks","revising"].includes(intake.step))
    label+=" · Pass "+intake.review_pass+" of "+intake.review_limit;
  const stopped=failed || (!running && intake.phase==="error");
  if(stopped){
    if(job?.operation==="approve") [value,label]=[4,"Applying approval"];
    label="Stopped · "+label;
  }
  const p=card||panel("Onboarding");
  p.id="onboarding-progress";
  if(card)p.replaceChildren(node("h3","Onboarding"));
  const status=node("div",null,"intake-status");
  status.setAttribute("role","status");
  status.append(node("span",label),node("span",value+" of 5 milestones"));
  const bar=node("progress",null,"progress"+(stopped?" break-fix":""));
  bar.max=5;bar.value=value;
  bar.setAttribute("aria-label","Onboarding progress");
  bar.setAttribute("aria-valuetext",label+" · "+value+" of 5 milestones");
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
async function render(generation){
  if(selected==="Independent QA"&&!statusData.compatibility_notice){
    nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;
    if(!byId("content").querySelector(".qa-live"))byId("content").replaceChildren();
    return qaView(generation);
  }
  byId("content").replaceChildren();
  nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;
  if(selected==="Settings"){await settingsView(generation);return;}
  if(selected==="Infrastructure"){await infrastructureView(generation);return;}
  if(!sections.includes(selected))selected="Onboarding";
  nav();byId("heading").textContent=selected;byId("crumb").textContent=selected;byId("content").replaceChildren();
  const m=snap.metrics||{};
  if(statusData.compatibility_notice){
    const compatibility=panel("Compatible release required");
    compatibility.append(node("p",statusData.compatibility_notice));
    if(statusData.legacy_status)compatibility.append(node("p","Recorded legacy state: "+statusData.legacy_status));
    return;
  }
  if(selected==="Onboarding"){
    const intake=statusData.intake||{};
    onboardingProgress(intake,statusData.jobs);
    const p=panel("Project intake");
    const form=node("form",null,"form-grid");
    const objective=node("textarea"); objective.required=true;
    const locationField=node("input"), references=node("input"), attachments=node("input"), target=node("select");
    for(const [value,label] of [["","No additional target"],["windows","Windows"],["linux","Linux"],["any","Any platform"]]){
      const option=node("option",label);option.value=value;target.append(option);
    }
    attachments.type="file";attachments.multiple=true;
    for(const [title,input] of [["What would you like to build?",objective],["Local root or GitHub repository URL (optional)",locationField],["Requested application target (optional)",target],["Reference path or URL (optional)",references],["Supporting files (optional)",attachments]]){
      const l=node("label",title);l.append(input);form.append(l);
    }
    const submit=node("button","Submit intake","primary");submit.type="submit";form.append(submit);p.append(form);
    form.onsubmit=async e=>{
      e.preventDefault();submit.disabled=true;
      try{
        const session=await api("/api/session"), uploads=[];
        for(const file of attachments.files){
          uploads.push(await api("/api/intake-attachment",{method:"POST",headers:{"X-Supervisor-CSRF":session.csrf,"X-Attachment-Name":encodeURIComponent(file.name)},body:file}));
        }
        await act("submit",{objective:objective.value,...(locationField.value?{location:locationField.value}:{}),
          ...(target.value?{target_platform:target.value}:{}),
          references:references.value?[references.value]:[],attachments:uploads});
      }catch(e){byId("message").textContent=e.message;submit.disabled=false;}
    };
    if(intake.current_review_sha256){
      const plan=panel("Project review");
      plan.append(node("p","Exact reviewed contract: "+intake.current_review_sha256));
      const link=node("a","Open contract review");link.href="/api/intake-review?intake_id="+encodeURIComponent(intake.intake_id)+"&sha256="+encodeURIComponent(intake.current_review_sha256);
      link.target="_blank";link.rel="noopener";plan.append(link);
      if(intake.phase==="review"){
        const runtime=node("input");runtime.placeholder="Authorized reviewed runtime profile path (optional)";
        runtime.setAttribute("aria-label",runtime.placeholder);const runtimeLabel=node("label","Confirm runtime profile when required");runtimeLabel.append(runtime);plan.append(runtimeLabel);
        button(plan,"Approve and Start Project",()=>act("approve",{intake_id:intake.intake_id,sha256:intake.current_review_sha256,
          ...(runtime.value?{runtime_profile:runtime.value}:{})}));
      }
    }
    if(intake.intake_id&&intake.phase!=="approved"){
      const c=panel("Corrections and clarification"), answer=node("textarea");answer.placeholder="Correct or clarify the project";
      answer.setAttribute("aria-label","Correction or clarification");
      if(intake.question)c.append(node("p",intake.question));
      c.append(answer);
      button(c,"Update review",()=>act("clarify",{intake_id:intake.intake_id,answer:answer.value,
        ...(intake.current_review_sha256?{reviewed_sha256:intake.current_review_sha256}:{})}));
    }
    table("Persistent jobs",statusData.jobs,[colId,["Operation",r=>r.operation],["Status",r=>badge(r.state)]],inspectRow);
    const blocker=statusData.progress?.blocker;
    if(blocker?.user_request){
      const p=panel("Current blocker request");details(p,"Bound request",blocker.user_request);
      const response=node("input");response.placeholder="Nonsecret answer or protected resource reference";
      response.setAttribute("aria-label",response.placeholder);p.append(response);
      button(p,"Resolve this blocker",()=>act("resolve-blocker",{
        request_id:blocker.user_request.request_id,blocker_id:blocker.user_request.blocker_id,
        contract_sha256:blocker.user_request.contract_sha256,operation_id:blocker.user_request.operation_id,
        checkpoint_manifest_sha256:blocker.user_request.checkpoint_manifest_sha256,
        candidate_manifest_sha256:blocker.user_request.candidate_manifest_sha256??null,
        response_id:crypto.randomUUID().replaceAll("-",""),answer_or_resource_ref:response.value
      }));
    }
  } else if(selected==="Supervisor"){
    stats([["Completion",m.completion==null?null:m.completion+"%","Verified requirements"],["Requirements",m.requirements],["Tasks",m.tasks],["Completed tasks",m.completed_tasks]]);
    const applicability=panel("Current gate applicability");
    if(statusData.progress?.release_ready!==undefined){
      applicability.append(node("p",statusData.progress.release_ready?"Release ready":statusData.progress.status==="delivered"?"Delivered with testing gaps":"Release pending"));
      applicability.append(node("p",statusData.progress.reason||""));
      const staged=statusData.progress.unverified_delivery;
      if(staged){
        applicability.append(node("p",staged.warning,"intake-error"));
        details(applicability,"Unverified sprint handoff and testing gaps",staged);
      }
      if(statusData.progress.status==="delivered"){
        details(applicability,"Local delivery and unverified criteria",statusData.progress.completion);
        button(applicability,"Retry missing tests",()=>act("qa-request"));
      }else if(statusData.completion)details(applicability,"Verified delivery details",statusData.completion);
    }
    applicability.append(node("p","Current verified requirements: "+(m.delivered??"Unknown")+" of "+(m.requirements??"Unknown")+". Historical task acceptance does not establish current requirement verification."));
    applicability.append(node("p","Coordinator: "+(snap.status||statusData.progress?.status||"Not started")+". "+(snap.notice||"")));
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
    table("Milestones",snap.milestones,[colTitle,["Requirements",r=>(r.requirements||[]).length]],inspectRow);
    table("Requirements",snap.requirements,[colId,colTitle,colStatus],inspectRow);
  } else if(selected==="Engineering Teams"){
    stats([["Tasks",m.tasks],["Completed",m.completed_tasks],["Remaining",m.remaining_tasks],["Attempts",(snap.sprints||[]).length,"Recent records"]]);
    table("Role assignments",snap.roles,[["Role",r=>r.name||r.id],["Assignment",r=>r.engine||r.status]],inspectRow);
    table("Task board",snap.tasks,[colId,colTitle,colStatus],inspectRow);
    table("Attempt timeline",snap.sprints,[colId,colStatus,["Sprint",r=>r.task],["Started",r=>r.started]],r=>{
      if(r.cycle_id)recordLink(r.cycle_id);else inspectRow(r);
    });
  } else if(selected==="KPIs"){
    await kpiView(generation);
    return;
  }
}

function recoverySetting(pref){
  const p=panel("QA recovery agent");
  const toggle=node("button",pref.enabled?"On":"Off","qa-toggle");
  toggle.setAttribute("role","switch");
  toggle.setAttribute("aria-label","QA recovery agent");
  toggle.setAttribute("aria-checked",String(pref.enabled));
  p.querySelector("h3").append(toggle);
  p.append(node("p","When QA gets stuck, a separate agent can diagnose testing problems and repair VM interaction scripts. Supervisor handles product fixes. Turning this off prevents new calls and lets work in progress finish."));
  p.append(node("small","Choose a different model under the Recovery role below. The switch saves immediately."));
  toggle.onclick=async()=>{
    if(dirty){byId("message").textContent="Save your model or connection edits before changing QA recovery.";return;}
    toggle.disabled=true;
    try{
      await act("qa-recovery",{revision:pref.revision,enabled:!pref.enabled});
      byId("message").textContent="QA recovery turned "+(pref.enabled?"off":"on")+".";
    }catch{toggle.disabled=false;}
  };
}

async function qaView(generation){
  const root=byId("content"), id=route().record;
  const data=await api("/api/qa-runs"+(id?"?run="+encodeURIComponent(id):""));
  if(generation!==renderGeneration)return;
  const {runs,current,detail:r}=data;
  const prev=root.querySelector(".qa-log"), list=root.querySelector(".qa-list");
  const same=prev && prev.dataset.run===r?.id;
  const expanded=same&&root.querySelector(".qa-grid details")?.open;
  const follow=!same||prev.scrollHeight-prev.clientHeight-prev.scrollTop<8;
  const offset=prev?.scrollTop, listOffset=list?.scrollTop;
  const focus=document.activeElement?.dataset.run;
  const progress=statusData.progress||{};
  const retry=["qa_required","delivered"].includes(progress.completion_decision)&&!progress.active&&!progress.blocker;
  const signature=JSON.stringify([data,retry,snap.qa_matrix]);
  if(prev && (prev.signature===signature || (same && root.querySelector(".qa-grid input:focus"))))return;
  root.replaceChildren();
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
  if(retry)button(live,"Request outstanding QA",()=>act("qa-request"));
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
  const n=r.checks.length, count=s=>r.checks.filter(c=>c.status===s).length, done=n-count("pending");
  const bar=node("progress");bar.max=n||1;bar.value=done;bar.setAttribute("aria-label","Checks processed");
  box.append(node("strong",done+" of "+n+" checks processed"),bar);
  const counts=node("div",null,"qa-counts");
  for(const s of ["passed","failed","untested","processed","unverified","pending"]){
    if(count(s)||["passed","failed","untested"].includes(s))counts.append(node("span",count(s)+" "+(s==="processed"?"awaiting verdict":s)));
  }
  box.append(counts);
  if(["interrupted","unavailable"].includes(r.status))box.append(node("p","No validated report is available for this run."));
  const events=node("article",null,"panel"), log=node("div",null,"qa-log");
  events.append(node("h3","Activity log"),log);
  log.dataset.run=r.id;log.signature=signature;log.tabIndex=0;
  log.setAttribute("role","log");log.setAttribute("aria-label","QA activity");
  for(const e of r.log){
    const line=node("div"), time=node("time",new Date(e.at).toLocaleTimeString());
    time.title=date(e.at);line.append(time,node("span",e.message));log.append(line);
  }
  const checks=node("article",null,"panel");checks.append(node("h3","Checks"));
  for(const c of r.checks){
    const line=node("div",null,"qa-check");
    line.append(node("span",c.expected||c.name),node("small",c.target),pill(c.status));checks.append(line);
  }
  right.append(box,events,checks);
  log.scrollTop=follow?log.scrollHeight:offset;
  if(snap.qa_matrix?.length){
    const more=node("details");more.append(node("summary","Current candidate evidence"));
    const matrix=table("Criterion by platform",snap.qa_matrix,[["Criterion",r=>r.criterion],colTitle,["Platform",r=>r.platform],colStatus,["Candidate",r=>r.candidate]],inspectRow);
    more.open=!!expanded;more.append(matrix);right.append(more);
  }
}

async function settingsView(generation){
  const s=await api("/api/settings"), draft=structuredClone(s.settings);
  if(generation!==renderGeneration)return;
  recoverySetting(s.qa_recovery);
  stats([["Native engines",s.engines.length,"Available routes"],["Role overrides",Object.keys(draft.areas).length],["Settings revision",s.revision?.slice(0,8)||"—","Effective on next invocation"]]);
  const p=panel("Native role settings");
  p.append(node("p","Choose the exact engine, provider and native model for each department. Overrides inherit the default until enabled."));
  for(const conflict of s.migration_conflicts||[]){
    p.append(node("p","Conflicting legacy presets for "+(s.role_labels?.[conflict]||conflict)+" currently inherit the default. Review and save the desired override.","stage-blocker"));
  }
  function editor(title,initial,optional,commit){
    const group=node("fieldset"), legend=node("legend",title.replaceAll("_"," "));group.append(legend);p.append(group);
    const enabled=node("input");enabled.type="checkbox";enabled.checked=!!initial;
    if(optional){const l=node("label","Override default ");l.append(enabled);group.append(l);}
    const base=initial||draft.default, grid=node("div",null,"form-grid");group.append(grid);
    const fields={};
    function field(key,label,choices,value){
      const l=node("label",label), input=node(choices?"select":"input");
      if(choices)for(const item of choices){const o=node("option",item||"Provider default");o.value=item;input.append(o);}
      input.value=value||"";fields[key]=input;l.append(input);grid.append(l);return input;
    }
    field("engine","Engine",s.engines,base.engine);
    const providers=()=>s.providers.filter(x=>x.engines.includes(fields.engine.value)).map(x=>x.id);
    field("provider","Provider",providers(),base.provider);
    field("model","Native model ID",null,base.model);
    field("reasoning_effort","Reasoning effort",["",...(s.efforts_by_engine?.[base.engine]||s.efforts||[])],base.reasoning_effort);
    field("connection","Named connection",null,base.connection);
    field("variant","OpenCode variant",null,base.options?.variant);
    function options(el,values){const old=el.value;el.replaceChildren();for(const v of values){const o=node("option",v||"Provider default");o.value=v;el.append(o);}if(values.includes(old))el.value=old;}
    fields.engine.onchange=()=>{options(fields.provider,providers());options(fields.reasoning_effort,["",...(s.efforts_by_engine?.[fields.engine.value]||s.efforts||[])]);};
    function update(){
      const value={engine:fields.engine.value,provider:fields.provider.value,model:fields.model.value,reasoning_effort:fields.reasoning_effort.value||null};
      if(fields.connection.value)value.connection=fields.connection.value;
      if(fields.variant.value && value.engine==="opencode")value.options={variant:fields.variant.value};
      commit(optional&&!enabled.checked?null:value);
      for(const f of Object.values(fields))f.disabled=optional&&!enabled.checked;
    }
    group.onchange=update;for(const f of Object.values(fields))f.disabled=optional&&!enabled.checked;
  }
  editor("Default",draft.default,false,v=>draft.default=v);
  for(const role of s.roles)editor(s.role_labels?.[role]||role,draft.areas[role],true,v=>{if(v)draft.areas[role]=v;else delete draft.areas[role];});
  button(p,"Save role settings",()=>act("settings",{settings:draft,revision:s.revision}));
  const test=panel("Native connection checks"), role=node("select");
  role.setAttribute("aria-label","Saved role");
  for(const name of ["default",...s.roles]){const o=node("option",s.role_labels?.[name]||name);o.value=name;role.append(o);}
  test.append(node("p","Checks use the saved selection and may invoke the native provider."),role);
  button(test,"Test saved role",()=>confirm("Send one native request?")&&act("connection-test",{role:role.value}));
  button(test,"Discover OpenCode models",()=>confirm("Read the local OpenCode catalog?")&&act("catalog-refresh"));
  const checks=await api("/api/connections");
  if(generation!==renderGeneration)return;
  table("Connection check history",checks,[["Role",r=>r.role],colStatus,["Recorded",r=>r.created_at||r.created]],inspectRow);
  if(s.connection_registry){
    const reg=structuredClone(s.connection_registry), cp=panel("Named provider connections");
    cp.append(node("p","Native profiles refer to operator-owned configuration. Credentials stay in the native provider."));
    const list=node("div");cp.append(list);
    function connection(name,item){
      const group=node("fieldset"),grid=node("div",null,"form-grid");group.append(node("legend",name||"New connection"),grid);list.append(group);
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
      const envLabel=node("label","Environment variable references (JSON)");
      const env=node("textarea");env.placeholder='{"OPENAI_API_KEY":"MY_OPENAI_API_KEY"}';
      env.value=item.environment?JSON.stringify(item.environment,null,2):"";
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

let infraResource="windows", infraTab="Summary", openedConsole=null;
function infraAction(action){
  return ({"infra.check":"Check readiness","infra.setup":"Set up provider","infra.install_qemu":"Install QEMU",
    "infra.start":"Start VM","infra.stop":"Shut down VM","infra.restart":"Restart VM","infra.force_stop":"Force stop"})[action]
    ||action.replace("infra.","").replaceAll("_"," ");
}
const providers={windows:"Windows",linux:"Linux",static_web:"Local Chromium",web:"Docker web",android:"Android",ios:"iOS"};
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
  if(!route().record)button(toolbar,"New tab",()=>window.open("/#Infrastructure?record="+vm.id,"_blank","noopener"));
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
    }catch(e){status.textContent=e.message;setTimeout(frame,2000);}
  }
  frame();
}
function setupForm(p,v,run){
  const key=infraResource,desktop=["windows","linux"].includes(key),h=v.host;
  p.append(node("h3","1   Check this host"),node("p",h.cpu+" logical CPUs  ·  "+h.ram+" GiB available memory  ·  "+h.disk+" GiB free on control drive  ·  "+(h.qemu||"QEMU not detected")));
  const grid=node("div",null,"form-grid");
  p.append(node("h3","2   Prepare "+providers[key]),grid);
  let qemu,media,index,tools,browser,accel;
  if(desktop){
    qemu=infraInput(grid,"QEMU directory",h.qemu,"Folder containing qemu-img and qemu-system-x86_64");
    const label=node("label","Acceleration");accel=node("select");
    for(const name of [h.accel,"tcg"]){const o=node("option",name==="tcg"?"Software (slower)":name.toUpperCase());o.value=name;accel.append(o);}
    label.append(accel);grid.append(label);
    if(!h.accelerated){
      accel.value="tcg";
      p.append(node("p","Hardware acceleration unavailable. Enable "+h.accel.toUpperCase()+" for faster VMs or use software mode."));
    }
    if(!h.qemu&&h.winget)button(p,"Install QEMU with WinGet",()=>confirm("Install SoftwareFreedomConservancy.QEMU on this host and accept the package and source agreements?")&&run("infra.install_qemu",{platform:"qemu",authorize:true,licenses:true}));
    media=infraInput(grid,key==="windows"?"Licensed ISO or clean QCOW2":"Clean graphical QCOW2","","Absolute path on this host");
    if(key==="windows")index=infraInput(grid,"Windows edition index for ISO","1","","number");
    else tools=infraInput(grid,"Linux guest tools ZIP","","ZIP containing appimagetool for guest preparation");
    const link=node("a","Get QEMU for your host ↗");link.href="https://www.qemu.org/download/";link.target="_blank";link.rel="noopener";
    p.append(link,node("p","Install both QEMU tools. Use trusted installation media. For a prepared disk, enable the QEMU guest agent before sealing. Setup hashes the media, prepares guest roles and checks isolation."));
  }else if(key==="static_web")browser=infraInput(grid,"Chromium executable","","Leave blank for automatic discovery");
  else p.append(node("p",key==="web"?"Install Docker and start the engine before setup.":"Prepare the device and enroll its testing node with native_setup before running verification."));
  p.append(node("h3","3   Authorize and verify"));
  const consent=infraInput(p,"I authorize setup, downloads and disposable tests, and accept applicable licenses.","","","checkbox");
  button(p,"Set up and verify",async()=>{
    if(!consent.checked)throw Error("Review setup permissions and licenses first.");
    if(desktop&&(!media.value||!qemu.value))throw Error("Supply the QEMU directory and installation media.");
    await run("infra.setup",{platform:key,qemu:qemu?.value,accel:accel?.value,media:media?.value,index:index?.value,
      tools:tools?.value,browser:browser?.value,authorize:true,licenses:true});
    infraTab="Monitor";await refresh();
  });
}
async function infrastructureView(generation){
  const [v,agency]=await Promise.all([api("/api/infrastructure"),api("/api/agency-leases")]);
  if(generation!==renderGeneration)return;
  const requested=route().record;
  if(requested&&openedConsole!==requested){
    openedConsole=requested;
    const match=v.instances.find(m=>m.id===requested)||(agency.leases||[]).map(m=>({...m,agency:true})).find(m=>m.id===requested);
    if(match){infraResource=match.platform;infraTab="Console";await openConsole(match);}
  }
  const p=panel("Infrastructure"), tree=node("aside"), body=node("div",null,"infra-body"), layout=node("div",null,"infra-layout");
  p.querySelector("h3").remove();p.classList.add("infra");layout.append(tree,body);p.append(layout);
  tree.append(node("h4","Local computer"));
  const choose=(key,label,status)=>{
    const b=node("button",null,"resource"+(key===infraResource?" current":""));
    b.append(node("span","●",status==="ready"?"healthy":status==="error"?"unhealthy":status==="attention"?"attention":""),node("span",label));
    b.title=status;b.onclick=()=>{infraResource=key;infraTab=v.configured?"Summary":"Configure";dirty=false;refresh();};tree.append(b);
  };
  for(const [key,name] of Object.entries(providers)){
    if(["windows","static_web","android"].includes(key))tree.append(node("h5",key==="windows"?"QEMU desktops":key==="static_web"?"Web testing":"Devices"));
    choose(key,name,v.inventory?.[key]?.status||"not configured");
    for(const vm of v.instances.filter(m=>m.platform===key&&m.state!=="off")){
      const b=node("button","↳  "+vm.id.slice(0,8)+"  ·  "+vm.state,"resource guest-item");
      b.onclick=()=>openConsole(vm);tree.append(b);
    }
  }
  const key=infraResource, info=v.inventory?.[key]||{status:"not configured"}, desktop=["windows","linux"].includes(key);
  body.append(node("small","LOCAL COMPUTER   /   "+(desktop?"QEMU":"TEST PROVIDERS")),node("h2",providers[key]),badge(info.status));
  if(!v.configured){
    body.append(node("h3","Connect your first testing environment"),node("p","Create a managed installation here, then follow the setup steps. Existing installations can be reused."));
    button(body,"Create managed installation",()=>{infraTab="Configure";return act("infrastructure-installation",{root:"@managed",revision:v.revision});});
    const path=infraInput(body,"Existing installation","","Managed installation directory");
    button(body,"Select installation",()=>act("infrastructure-installation",{root:path.value,revision:v.revision}));return;
  }
  const run=(action,payload)=>act("infrastructure",{action,payload,revision:v.revision});
  const tabs=node("div",null,"infra-tabs");body.append(tabs);
  for(const name of ["Summary","Monitor","Configure","Console","Events"]){
    const b=node("button",name,name===infraTab?"current":"");b.onclick=()=>{infraTab=name;dirty=false;refresh();};tabs.append(b);
  }
  for(const job of v.jobs.filter(j=>[key,"qemu"].includes(j.target)).slice(0,1)){
    if(job.error)body.append(node("p",job.error,"intake-error"));
    if(["queued","running"].includes(job.state))body.append(node("p","In progress · "+infraAction(job.action)+" · "+duration(Date.now()/1000-job.updated)));
  }
  if(info.reason)body.append(node("p",info.reason,"intake-error"));
  const machines=v.instances.filter(r=>r.platform===key);
  function machinesView(){
    if(!desktop)return;
    for(const lease of (agency.leases||[]).filter(l=>l.platform===key&&!l.cancelled)){
      const live=node("div",null,"vm-row");
      live.append(node("strong","QA / "+lease.id.slice(0,8)),badge(lease.state));
      button(live,"Observe QA",()=>openConsole({...lease,agency:true}));body.append(live);
    }
    body.append(node("h3","Manual virtual machines"));
    button(body,"Start VM",()=>run("infra.start",{platform:key}));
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
  if(infraTab==="Configure")setupForm(body,v,run);
  if(infraTab==="Console"){
    body.append(node("p",desktop?"Observe first. Toggle control to send keyboard and mouse input. Manual sessions never count as QA evidence.":"Browser console requires a QEMU desktop."));
    machinesView();
  }
  if(["Summary","Monitor"].includes(infraTab)){
    if(infraTab==="Monitor")body.append(node("p","Managed installation · "+v.installation));
    body.append(node("p",info.checked?"Last check "+new Date(info.checked*1000).toLocaleString():"No recent verification. Configure a provider or check an existing registration."));
    button(body,"Check readiness",()=>!desktop||confirm("Run a disposable application test, negative control and guest check?")?run("infra.check",{platform:key}):null);
    button(body,"Configure provider",()=>{infraTab="Configure";return refresh();});
    const caps=v.capacity,grid=node("div",null,"infra-metrics");
    for(const [label,value] of [["Host slots",caps.active+" / "+caps.max_active],["Reserved memory",caps.memory_mb+" MiB"],["Manual VMs",machines.length]]){
      const card=node("div");card.append(node("small",label),node("strong",value));grid.append(card);
    }
    body.append(grid,node("h3","Verified capabilities"),node("p",info.roles?.join("   ·   ")||"Run readiness checks to verify capabilities."));
    machinesView();
  }
  if(infraTab==="Events"){
    const history=v.jobs.filter(j=>j.target===key||machines.some(m=>m.id===j.target));
    if(!history.length)body.append(node("p","No recorded events for this provider."));
    for(const j of history)body.append(node("p",new Date(j.updated*1000).toLocaleString()+"   "+infraAction(j.action)+"   "+j.state));
  }
  table("Recent tasks",v.jobs.slice(0,12),[["Operation",r=>infraAction(r.action)],["Target",r=>r.target],["Status",r=>badge(r.state)],["Updated",r=>new Date(r.updated*1000).toLocaleString()]],inspectRow);
  table("Agency leases",agency.leases,[colId,["State",r=>badge(r.cancelled?"cancelled":r.state)],["Platform",r=>r.platform]],r=>{
    if(r.cancelled){inspectRow(r);return;}
    const id=prompt("Enter the exact agency lease ID to request cancellation: "+r.id);
    if(id===r.id)return act("agency-lease-cancel",{lease:r.id,confirm:id,revision:agency.revision});
  });
  if(infraTab==="Monitor"){
    table("Project capabilities",Object.entries(statusData.stages?.capabilities||{}).map(([id,row])=>({id,...row})),[colId,colStatus,["Provider",r=>r.provider]],inspectRow);
    table("Reviewed preparation operations",statusData.stages?.resource_plan?.operations||[],[colId,["Operation",r=>r.operation],["Check",r=>r.check]],inspectRow);
  }
  if(infraTab!=="Configure"||!desktop)return;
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
  if(generation!==renderGeneration)return;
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
