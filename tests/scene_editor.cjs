"use strict";
const {test}=require("node:test");
const assert=require("node:assert/strict");
const base="../app/static/";
global.window=globalThis;
require(base+"scene_editor.js");
require(base+"automations.js");
const camera={type:"device_set_value",device_id:"camera:1",property:"privacy_mask"};
const enter={...camera,id:"in",value:true,claim_ownership:true,skip_if_already_active:true,params:{extra:2}};
const end={...camera,id:"out",value:false,require_ownership:true};
const trigger={type:"sensor_value",device_id:"light",property:"power",operator:"EQ",value:true,duration_seconds:17};
const condition={operator:"AND",children:[{operator:"NOT",children:[{...trigger,operator:"STATE_DURATION"}]}]};
const delayedTarget={type:"device_set_value",device_id:"fan",property:"power"};
const delay={type:"delay",delay_seconds:7,then_actions:[{...delayedTarget,value:false,require_ownership:true}]};
const rule={name:"回家",description:"",enabled:false,sort_order:4,priority:71,category:"家庭安防",
  trigger_type:"sensor_value",triggers:[trigger],conditions:condition,
  actions:[{id:"case",type:"condition",condition,then_actions:[enter,{...delayedTarget,value:true,claim_ownership:true},delay],else_actions:[
    {type:"parallel",actions:[{type:"notify",title:"照明",notify_event:"on_partial"}]}]}],
  exit_conditions:{enabled:true,triggers:[{...trigger,value:false}],conditions:condition,actions:[end],
    verify_real_state:true,cancel_delayed_tasks:false},
  execution_policy:{ownership_tracking:true,respect_manual_override:true,max_retries:0,timeout_seconds:32,
    overlap_policy:"restart",cooldown_seconds:4}};

async function h5(input) {
  const events={},sent=[];
  const container={querySelectorAll:()=>[],addEventListener:(type,fn)=>events[type]=fn};
  const api=async(path,opt)=>{
    if(path.endsWith("/validate"))return {valid:true,warnings:[],errors:[]};
    if(opt.method==="PUT")return sent.push(JSON.parse(opt.body));
    if(path==="/api/automations")return [{...structuredClone(input),automation_id:"example",version:9,stats:{}}];
    if(path.endsWith("/capabilities"))return {devices:[]};
    return [];
  };
  await createAutomationsPanel({container,api}).load();
  const click=(selector,dataset)=>events.click({target:{closest:s=>s===selector?{dataset}:null}});
  await click("[data-auto-act]",{autoAct:"edit",id:"example"});
  await click("[data-ed-act]",{edAct:"save"});
  return sent[0];
}

test("H5 no-op save retains the entire branch tree, exit guards, policy and concurrency token",async()=>{
  assert.deepEqual(await h5(rule),{...rule,expected_version:9});
});
test("H5 does not infer unguarded actions from the global tracking flag",async()=>{
  const off={type:"device_off",device_id:"light",require_ownership:false,params:{future:"keep"}};
  const simple={...rule,conditions:null,actions:[{...off,type:"device_on"},{...delay,then_actions:[off]}],
    exit_conditions:{...rule.exit_conditions,actions:[off]}};
  assert.deepEqual(await h5(simple),{...simple,expected_version:9});
});
test("unsafe legacy privacy rules block save until explicitly repaired",async()=>{
  const legacy={...rule,actions:[{...enter,claim_ownership:false}],exit_conditions:{...rule.exit_conditions,actions:[{...end,require_ownership:false}]}};
  assert.equal(await h5(legacy),undefined);
  const copy=structuredClone(legacy);
  SceneEditor.protect(copy);
  assert.equal(copy.actions[0].claim_ownership,true);
  assert.equal(copy.exit_conditions.actions[0].require_ownership,true);
  assert.deepEqual(SceneEditor.inspect(copy).errors,[]);
  assert.equal(legacy.actions[0].claim_ownership,false);
});

test("camera release requires an online-verifiable exit and the matching device",()=>{
  const check=changes=>SceneEditor.inspect({...rule,actions:[enter],exit_conditions:{...rule.exit_conditions,...changes}});
  for(const t of [{type:"time",at_time:"06:00"},{...trigger,type:"device_offline"},{...trigger,property:null},{...trigger,value:null}]){
    assert.match(check({triggers:[t]}).errors.join(""),/在线复核/);
  }
  assert.match(check({actions:[{...end,device_id:"camera:2"}]}).errors.join(""),/同一设备/);
  assert.match(check({verify_real_state:false}).errors.join(""),/复核设备/);
  assert.match(check({actions:[{...delay,then_actions:[end]}]}).errors.join(""),/延时/);
  assert.match(SceneEditor.inspect({...rule,actions:[enter,end]}).errors.join(""),/开始或延时/);
});
test("switch aliases come from capabilities; manual priority and tracking cannot silently disable protection",()=>{
  const cap={devices:[{device_id:"fan",switch_property:"power_switch"}]};
  const linked={actions:[{device_id:"fan",type:"device_on",claim_ownership:true},
    {...delay,then_actions:[{...delayedTarget,property:"power_switch",require_ownership:true,value:false}]}]};
  assert.deepEqual(SceneEditor.inspect(linked,cap).errors,[]);
  assert.ok(SceneEditor.inspect(linked,cap).warnings.length);
  for(const key of ["respect_manual_override","ownership_tracking"]){
    const current={...linked,execution_policy:{[key]:false}};
    assert.ok(SceneEditor.inspect(current,cap).errors.length);
    assert.equal(current.actions[1].then_actions[0].require_ownership,true);
  }
});
test("a disabled exit, date range, multiple actions and custom manual setting survive unchanged",async()=>{
  const current={...rule,conditions:{operator:"OR",children:[
    {operator:"TIME_RANGE",time_windows:[{id:"night",enabled:false,start_time:"19:45",end_time:"04:00",date_end:"2026-08-31"}]}]},
    actions:[{...delayedTarget,value:true}, {...delay,then_actions:[{...delayedTarget,value:false,require_ownership:false}]}],
    exit_conditions:{...rule.exit_conditions,enabled:false,verify_real_state:false,actions:[end,end]},
    execution_policy:{...rule.execution_policy,respect_manual_override:false,ownership_tracking:false}};
  assert.deepEqual(await h5(current),{...current,expected_version:9});
});
