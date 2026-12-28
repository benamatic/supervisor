// Run with node supervisor/tests/dashboard_decisions.cjs. No live requests.
const assert=require("node:assert/strict"),vm=require("node:vm");
const js=require("node:fs").readFileSync(require.resolve("../dashboard_static/app.js"),"utf8");
const calls=[];
function node(tag,text,cls){
  return {tag,text,cls,dataset:{},value:"",children:[],append(...items){this.children.push(...items);},
    setAttribute(){},focus(){},setCustomValidity(msg){this.invalid=msg;},reportValidity(){}};
}
const ctx={node,document:{createTextNode:text=>node("text",text)},act:async(...args)=>calls.push(args)};
vm.runInNewContext(js.slice(js.indexOf("function reviewDecisions"),js.indexOf("async function render(")),ctx);
assert.equal(ctx.autoMode(node("form")).checked,false);
assert.equal(ctx.autoMode(node("li"),{intake_id:"abc",auto:true}).checked,true);
assert.equal(ctx.autoMode(node("form")).checked,false);
const panel=node("article");
vm.runInNewContext(js.slice(js.indexOf("function onboardingStage"),js.indexOf("function onboardingProgress")),ctx);
const running={operation:"clarify",state:"running"};
for(const step of ["source","draft","updating","rechecking","amending","checks","revising","options"]){
  assert.equal(ctx.onboardingStage({current_review_sha256:"abc",phase:"investigating",step},running).value,3);
}
assert.equal(ctx.onboardingStage({current_review_sha256:"abc",phase:"clarification"},running).value,3);
assert.equal(ctx.onboardingStage({phase:"investigating",step:"source"},{operation:"submit",state:"running"}).value,1);
assert.equal(ctx.onboardingStage({phase:"review"},{operation:"clarify",state:"completed"}).value,4);
const rejected=ctx.onboardingStage({phase:"review",planning_only:true},{operation:"approve",state:"failed"});
assert.equal(rejected.value,4);
assert.match(rejected.label,/Planning only/);
assert.equal(rejected.running,false);
assert.equal(ctx.onboardingStage({phase:"investigating",step:"checks"},{operation:"local-plan",state:"running"}).value,3);
const decisions=["Flute","Viola","Cello","Bass","Horn"].map(name=>({
  question:"Who should teach "+name+"?",reason:"Room size",recommended:"Tutor for "+name,
  alternatives:["Class for "+name,"Video for "+name]}));
ctx.reviewDecisions(panel,{questions:decisions.map(d=>d.question+" Additional context"),decisions,
  intake_id:"intake",current_review_sha256:"exact"});
const form=panel.children[0],groups=form.children.filter(e=>e.tag==="fieldset");
assert.equal(groups.length,5);
function radios(group){return group.children.filter(e=>e.tag==="label").map(row=>row.children[0]);}
for(const group of groups){
  const options=radios(group);
  assert.equal(options.filter(r=>r.checked).length,1);
  assert.ok(options[0].checked);
  assert.ok(group.children.at(-1).hidden);
}
function choose(group,index){
  const options=radios(group);
  options.forEach(r=>r.checked=false);
  const selected=options.at(index);selected.checked=true;selected.onchange();
}
choose(groups[1],1);
choose(groups[4],-1);
const input=groups[4].children.at(-1);
assert.equal(input.hidden,false);
const submit=()=>form.onsubmit({preventDefault(){}});
(async()=>{
  assert.equal(calls.length,0);
  input.value="   ";await submit();assert.ok(input.invalid);assert.equal(calls.length,0);
  input.value="Custom preference";input.oninput();
  await submit();await submit();assert.equal(calls.length,1);
  const [action,data]=calls[0];
  assert.equal(action,"clarify");assert.equal(data.intake_id,"intake");assert.equal(data.reviewed_sha256,"exact");
  assert.match(data.answer,/1\. Tutor for Flute/);
  assert.match(data.answer,/2\. Class for Viola/);
  assert.match(data.answer,/3\. Tutor for Cello/);
  assert.match(data.answer,/4\. Tutor for Bass/);
  assert.match(data.answer,/5\. Custom preference/);
  assert.ok(!data.answer.includes("Tutor for Horn"));
  console.log("Decision defaults, alternatives, custom answer, exact revision and single submission passed");
})().catch(err=>{console.error(err);process.exitCode=1;});
