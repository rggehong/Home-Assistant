"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const fixture={window:{}};
for(const file of ["rules","tasks","history","plans"]){
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../app/static/admin",file+".js"),"utf8"),fixture);
}
const {pcPlanner,AdminGrid}=fixture.window;

test("planner: nested scene, linked devices and explicit action semantics",()=>{
  const d={device_id:"plug",name:"插座",properties:[{key:"on",label:"开关",type:"bool"}]};
  const o={type:"branch",condition:{operator:"AND",items:[{device_id:"plug",property:"on",value:false,operator:"EQ"}]},
    then_nodes:[{type:"scene",scene_id:"sleep"}],else_nodes:[{type:"delay",amount:15,unit:"minutes"}]};
  assert.ok(pcPlanner.matches(o,"plug"));
  assert.ok(pcPlanner.references(o,"scene_id","sleep"));
  assert.equal(pcPlanner.references(o,"scene_id","other"),false);
  const p=pcPlanner.planner({esc:String},{devices:[d],scenes:[{id:"sleep",name:"睡眠"}]});
  const s=p.describe(o);
  assert.match(s,/插座.*关闭.*睡眠.*否则.*15 分钟/);
  assert.match(p.describe({type:"device_off",device_id:"purifier"}),/加热/);
});

test("planner: duration uses recorded times only; rejected negatives or invalid dates",()=>{
  const r={executed_at:"2026-03-02T10:00:00Z",finished_at:"2026-03-02T18:00:02.350+08:00"};
  assert.equal(AdminGrid.elapsed(r),2350);
  assert.equal(AdminGrid.elapsed({started_at:r.finished_at,finished_at:r.executed_at}),null);
  assert.equal(AdminGrid.elapsed({}),null);
  assert.equal(AdminGrid.elapsed({duration_ms:0}),0);
  assert.equal(AdminGrid.elapsed({duration_ms:-10}),null);
});

test("planner: period preview distinguishes workdays and overnight, delay ownership",()=>{
  const p=pcPlanner.planner({esc:String},{});
  assert.match(p.describe({operator:"TIME_RANGE",time_windows:[{start_time:"22:00",end_time:"05:00",weekdays:[1,2,3,4,5]}]}),/工作日.*22:00.*次日.*05:00/);
  assert.match(p.describe({type:"parallel",actions:[{type:"notify",title:"提醒"},{type:"delay",delay_seconds:300}]}),/并行.*提醒.*300/);
});

test("planner: matching equipment grouped by verified IDs, not names",()=>{
  const dev={device_id:"plug",name:"灯"};
  const p=pcPlanner.planner({esc:String},{devices:[dev],condition_devices:[dev]});
  const nested={then_nodes:[{device_id:"plug"}],actions:[{device_id:"plug"}]};
  assert.equal(p.linked(nested).length,1);
  assert.equal(p.linked({name:"灯"}).length,0);
  assert.equal(p.linked({device_id:"old"}).length,0);
});
