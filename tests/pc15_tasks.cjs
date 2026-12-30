"use strict";
const test=require("node:test"),assert=require("node:assert/strict");
const path=require("node:path"),fs=require("node:fs"),vm=require("node:vm");
const window={AdminPages:{}};
const modules=["history","rules","tasks","plans","analysis"];
const source=name=>fs.readFileSync(path.join(__dirname,"../app/static/admin",name+".js"),"utf8");
for(const name of modules)vm.runInNewContext(source(name),{window,structuredClone});
const {jobs,receipt}=window.AdminGrid;

function fake(){
  const subscriptions=[],reads=[],controller=new AbortController();
  const ctx={root:{querySelectorAll:()=>[]},esc:String,badge:String,signal:controller.signal,
    current:()=>!controller.signal.aborted,live:{
      watch:sub=>subscriptions.push(sub),
      read:async(path,{signal})=>{reads.push({path,signal});return []}
    }};
  return {ctx,reads,subscriptions,controller};
}

test("a timer needs real device receipts, not just acceptance or a checkpoint",()=>{
  const ok={kind:"device",ok:true,confirmed:true};
  const run={status:"success",confirmed:true,results:[ok]};
  assert.equal(receipt(run),"confirmed");
  for(const status of ["waiting_delay","skipped","failed","partial_success","running"])
    assert.equal(receipt({...run,status}),status);
  assert.equal(receipt({...run,confirmed:false}),"unconfirmed");
  assert.equal(receipt({...run,results:[ok,{...ok,confirmed:false}]}),"unconfirmed");
  assert.equal(receipt({...run,results:[{kind:"scene",ok:true,confirmed:true}]}),"unconfirmed");
  assert.equal(receipt({...run,results:[{node_type:"delay",confirmed:true}]}),"completed");
  assert.equal(receipt({...run,results:[]}),"completed");
});

test("step messages do not generate fan-out; terminal updates use the route signal",async()=>{
  const {ctx,subscriptions,reads,controller}=fake();
  const progress=jobs(ctx,["workflow.*"]);
  progress.watch(async read=>read("/api/timers"));
  const [{run,seconds}]=subscriptions;
  assert.equal(seconds,30);
  const event=(type,payload)=>({event_type:"workflow."+type,resource_id:"t",payload});
  await run({initial:true});
  await run({events:[event("started",{status:"running"}),event("step",{action:"delay",step:3,status:"waiting_delay"})]});
  assert.match(progress.content("t"),/第 3 步.*等待延时/);
  assert.equal(reads.length,0);
  await run({signal:ctx.signal,events:[event("finished",{action:"<script>",status:"unconfirmed"})]});
  assert.match(progress.content("t"),/^未确认$/);
  assert.equal(reads.length,1);
  assert.equal(reads[0].signal,ctx.signal);
  controller.abort();
  await run({events:[event("finished",{status:"confirmed"})]});
  assert.equal(reads.length,1);
  assert.match(progress.content("t"),/^未确认$/);
});

test("an older projection cannot replace a newer read or a departed route",async()=>{
  const {ctx,subscriptions,controller}=fake();
  const deferred=[],applied=[];
  jobs(ctx,["automation.*"]).watch(async(_,current)=>{
    const item=await new Promise(resolve=>deferred.push(resolve));
    if(current())applied.push(item);
  });
  const [{run}]=subscriptions;
  const a=run({}),b=run({});
  deferred[1]("new");await b;
  deferred[0]("old");await a;
  const c=run({});controller.abort();
  deferred[2]("left");await c;
  assert.deepEqual(applied,["new"]);
});

test("duplicate or out-of-order events cannot roll back progress; restart drops old state",async()=>{
  const {ctx,subscriptions}=fake();
  const jobsView=jobs(ctx,["automation.*"]);
  jobsView.watch(async()=>{});
  const [{run}]=subscriptions;
  const update=(stream_id,revision,status)=>run({snapshot:{stream_id},events:[{
    revision,event_type:"automation.step",resource_id:"r",payload:{status}
  }]});
  await update("a",10,"waiting_delay");
  await update("a",9,"running");
  await update("a",10,"running");
  assert.equal(jobsView.content("r"),"等待延时");
  await update("b",1,"running");
  assert.equal(jobsView.content("r"),"运行中");
});

test("analysis only reads local projections and does not count skipped runs",async()=>{
  const {ctx,subscriptions,reads}=fake();
  const as_of="2026-01-05T10:00:00+08:00";
  ctx.get=async path=>path.includes("activity")?{as_of,days:[]}:[{started_at:as_of,status:"skipped",confirmed:true}];
  await window.AdminPages.analysis(ctx);
  assert.match(ctx.root.innerHTML,/已确认定时执行<\/span><strong>0</);
  const [{run}]=subscriptions;
  ctx.live.read=async path=>{reads.push(path);throw Error("offline")};
  const before=ctx.root.innerHTML;
  await assert.rejects(run({events:[]}),/offline/);
  assert.equal(ctx.root.innerHTML,before);
  assert.deepEqual(reads,["/api/automations/activity","/api/timers/runs?limit=200"]);
});

test("job pages own no transport, private timer or full page refresh",()=>{
  for(const name of modules)assert.doesNotMatch(source(name),/\b(?:setInterval|setTimeout|EventSource|WebSocket|fetch|refresh)\(|location\.reload/);
});
