"use strict";
const sections = ["Onboarding","Supervisor","Engineering Teams","Independent QA","Infrastructure","KPIs","Settings"];
function route(){
  const [name,query=""]=location.hash.slice(1).split("?");
  return {section:decodeURIComponent(name||"Onboarding"),record:new URLSearchParams(query).get("record")};
}
let selected = route().section, snap = {}, statusData = {};
let dirty=false;
let renderGeneration=0;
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
    byId("message").textContent="Request recorded: "+JSON.stringify(v);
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
    if(!location.hash && snap.prepared)selected="Supervisor";
    const progress=statusData.progress||{};
    byId("freshness").textContent=[statusData.source||"Local project",progress.status||"Not running",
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
    const record=route().record;
    if(record && (selected==="Independent QA"||selected==="Engineering Teams")){
      const evidence=await api("/api/evidence/"+encodeURIComponent(record));
      if(generation!==renderGeneration)return;
      for(const old of byId("content").querySelectorAll("[data-evidence-panel]"))old.remove();
      const p=panel("Evidence "+record);p.dataset.evidencePanel="true";details(p,"Candidate evidence",evidence);
    }
  }catch(e){byId("message").textContent=e.message;}
}
for(const event of ["input","change"])byId("content").addEventListener(event,()=>{dirty=true;});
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
setInterval(()=>{if(operatorReady&&!document.hidden&&!dirty)refresh();},15000);
/* Operations views */
function badge(value) {
  const s=String(value||"unknown").replaceAll("_"," ");
  return node("span",s,"status-pill "+(/fail|block|regress|stop/i.test(s)?"bad":/deliver|accept|pass|ready|verified/i.test(s)?"good":""));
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
    count.textContent=filtered.length+" records";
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
    const o=statusData.onboarding||{};
    const intake=statusData.intake||{};
    stats([["Intake stage",intake.phase||"Not started","Project review"],["Jobs",(statusData.jobs||[]).length,"Recorded jobs"]]);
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
      if(intake.error)c.append(node("p",intake.error));
      c.append(answer);
      button(c,"Update review",()=>act("clarify",{intake_id:intake.intake_id,answer:answer.value,
        ...(intake.current_review_sha256?{reviewed_sha256:intake.current_review_sha256}:{})}));
    }
    table("Persistent jobs",statusData.jobs,[colId,colTitle,colStatus],inspectRow);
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
      applicability.append(node("p",statusData.progress.release_ready?"Release ready":"Release pending"));
      applicability.append(node("p",statusData.progress.reason||""));
      if(statusData.completion)details(applicability,"Verified delivery details",statusData.completion);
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
  } else if(selected==="Independent QA"){
    stats([["Requirements",m.requirements],["Verified",m.delivered],["Review records",(snap.sprints||[]).length,"Recent records"]]);
    const p=panel("Independent review");p.append(node("p","Supervisor commissions independent QA for sprint and outstanding final criteria."));
    if(statusData.progress?.completion_decision==="qa_required"&&!statusData.progress.active&&!statusData.progress.blocker)
      button(p,"Request outstanding QA",()=>act("qa-request"));
    p.append(node("p","Criterion status applies to the current candidate. Open a row for its recorded evidence and platform."));
    table("Required QA capabilities",Object.entries(statusData.stages?.capabilities||{}).map(([id,row])=>({id,...row})),[colId,colStatus,["Tasks",r=>r.tasks.join(", ")]],inspectRow);
    table("Criterion by platform",snap.qa_matrix,[["Criterion",r=>r.criterion],colTitle,["Platform",r=>r.platform],colStatus,["Candidate",r=>r.candidate]],inspectRow);
    table("Evidence timeline",snap.sprints,[colId,colStatus,["Sprint",r=>r.task]],r=>{
      if(r.cycle_id)recordLink(r.cycle_id);else inspectRow(r);
    });
  } else if(selected==="KPIs"){
    await kpiView(generation);
    return;
  }
}

async function settingsView(generation){
  const s=await api("/api/settings"), draft=structuredClone(s.settings);
  if(generation!==renderGeneration)return;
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

async function infrastructureView(generation){
  const v=await api("/api/infrastructure"), agency=await api("/api/agency-leases");
  if(generation!==renderGeneration)return;
  stats([["Installation",v.configured?"Connected":"Not selected"],["Manual instances",(v.instances||[]).length],["Image versions",(v.images||[]).length],["Agency leases",(agency.leases||[]).length]]);
  table("Project capabilities",Object.entries(statusData.stages?.capabilities||{}).map(([id,row])=>({id,...row})),[colId,colStatus,["Provider",r=>r.provider],["Tasks",r=>r.tasks.join(", ")]],inspectRow);
  table("Reviewed preparation operations",statusData.stages?.resource_plan?.operations||[],[colId,["Operation",r=>r.operation],["Check",r=>r.check]],inspectRow);
  if(!v.configured){
    const p=panel("Select managed installation"), path=node("input");path.placeholder="Managed installation directory";path.setAttribute("aria-label",path.placeholder);p.append(node("p","Choose an existing managed installation with a verified desktop role."),path);
    button(p,"Select installation",()=>act("infrastructure-installation",{root:path.value,revision:v.revision}));
    return;
  }
  const run=(action,payload)=>act("infrastructure",{action,payload,revision:v.revision});
  const p=panel("Manual virtual machine"), grid=node("div",null,"form-grid"), label=node("label","Platform"), platform=node("select");
  for(const name of ["windows","linux"]){const o=node("option",name);o.value=name;platform.append(o);}
  label.append(platform);grid.append(label);p.append(grid);
  button(p,"Start VM",()=>run("infra.start",{platform:platform.value}));
  table("Owned instances",v.instances,[colId,["Platform",r=>r.platform],["Power / readiness",r=>badge(r.state)]],r=>{
    const d=node("dialog",null,"record-dialog");d.append(node("h2",r.id),badge(r.state));
    const retain=node("input");retain.type="checkbox";retain.checked=true;
    const l=node("label","Retain overlay ");l.append(retain);d.append(l);
    for(const [action,title] of [["infra.stop","Graceful stop"],["infra.restart","Restart retained overlay"],["infra.force_stop","Force stop"]]){
      button(d,title,()=>{
        if(action==="infra.force_stop"){
          const confirmId=prompt("Enter the exact instance ID to force stop");
          if(confirmId===r.id){d.close();return run(action,{instance:r.id,confirm:confirmId,retain:retain.checked});}
        }else if(confirm(title+"?")){d.close();return run(action,{instance:r.id,retain:retain.checked});}
      });
    }
    button(d,"Close",()=>d.close());document.body.append(d);d.onclose=()=>d.remove();d.showModal();
  });
  table("Agency leases",agency.leases,[colId,["State",r=>badge(r.cancelled?"cancelled":r.state)],["Task",r=>r.task]],r=>{
    if(r.cancelled){inspectRow(r);return;}
    const id=prompt("Enter the exact agency lease ID to request cancellation: "+r.id);
    if(id===r.id)return act("agency-lease-cancel",{lease:r.id,confirm:id,revision:agency.revision});
  });
  const recipe=panel("Image recipe"), source=node("select"), timeout=node("input");
  const sourceLabel=node("label","Approved source"), timeoutLabel=node("label","Provision timeout (seconds)");
  const first=node("option","Registered image");first.value="";source.append(first);
  for(const item of v.sources||[]){const o=node("option",item.id);o.value=item.id;source.append(o);}
  timeout.type="number";timeout.min="60";timeout.max="900";timeout.value="240";
  sourceLabel.append(source);timeoutLabel.append(timeout);const rg=node("div",null,"form-grid");rg.append(sourceLabel,timeoutLabel);recipe.append(rg);
  const payload=()=>({platform:platform.value,source:source.value||null,provision_timeout:Number(timeout.value)});
  for(const [action,label] of [["infra.image_preview","Preview recipe"],["infra.image_recipe","Save recipe"],["infra.image_repair","Repair managed role"],["infra.image_import","Import approved image"]]){
    button(recipe,label,()=>{if(action==="infra.image_preview"||confirm(label+"?"))return run(action,payload());});
  }
  table("Image version inventory",v.images,[["Platform",r=>r.platform],["Version",r=>r.version],["Status",r=>badge(r.status||r.state)]],r=>{
    const d=node("dialog",null,"record-dialog");d.append(node("h2",r.platform+" image "+r.version));
    for(const [k,val] of Object.entries(r))d.append(node("p",k.replaceAll("_"," ")+" · "+(typeof val==="object"?JSON.stringify(val):val)));
    button(d,"Select this version",()=>{if(confirm("Activate this compatible version?")){d.close();return run("infra.image_select",{platform:r.platform,version:r.version});}});
    button(d,"Close",()=>d.close());document.body.append(d);d.onclose=()=>d.remove();d.showModal();
  });
  if(v.jobs)table("Infrastructure jobs",v.jobs,[colId,colStatus,["Action",r=>r.action]],inspectRow);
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
