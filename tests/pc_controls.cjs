const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const test=require("node:test"),path=require("node:path");
// Evaluate only local view functions. The test context has no fetch or device access.
const window={};
const sandbox=vm.createContext({window});
for(const p of ["purifier.js","admin/controls.js"]){
  vm.runInContext(fs.readFileSync(path.resolve(__dirname,"../app/static",p),"utf8"),sandbox,{filename:p});
}
const tests={
 "ac:master":{capabilities:{vertical_swing:["full"],sleep:true,anti_direct:true},sleep:false,anti_direct:true,mode:"Cool",fan_speed:"Auto"},
 tv:{inputs:[{uri:"test",title:"HDMI"}],volume:54},
 aupu:{modes:[{value:0,label:"待机"},{value:1,label:"弱暖风"}]},
 plug:{on:false,capabilities:["on","physical_lock"],physical_lock:true},
 opple:{color_temperature:4000,brightness:50},
 hotata:{light:false,disinfection:false,best_position:11,full_travel_seconds:90},
 dreame:{capabilities:["dnd","volume","suction_level"],dnd:1,volume:42,suction_level:0},
 purifier:{state:"connected",power:true,control:{heating:false,can_write:true},metrics:[{key:"clean_tds",label:"TDS",value:15}]},
 oven:{modes:[{id:1,name:"高温",min_temp:40,max_temp:240}],door_open:false,can_write:true},
 hood:{power:true,light:false,wind_speed:1},
 tmall:{devices:[{name:"客厅",online:false}]},
 "water-heater":{control_ready:true,gas_safe:true,machine_safe:true,capabilities:["preheat","power","mode"],preheat:true},
 "xiaomi-scale":{advertisement:{weight:71,unit:"kg",has_weight:true}},
 "ais-light":{connected:true,bonded:false,paired:true}
};
async function mount(id,d,{confirm=true, reply={result:"unconfirmed"},failSend=false,resources={}}={}){
 const listeners={},writes=[],reads=[],notices=[];
 const root={innerHTML:"",contains:()=>true,setAttribute(){},removeAttribute(){},replaceChildren(){this.innerHTML=""}};
 const ctx={root,esc:x=>String(x).replaceAll("<","&lt;"),badge:x=>x,current:()=>true,
  on:(target,event,fn)=>listeners[event]=fn,toast:(...args)=>notices.push(args),confirm:async()=>confirm,
  get:async p=>{reads.push(p);return resources[p]??Object.assign({configured:true,online:true,power:false,model:"<unsafe>"},d)},
  send:async(p,b,m)=>{writes.push([p,structuredClone(b),m]);if(failSend)throw failSend;return typeof reply==="function"?reply(b):reply}
 };
 await window.AdminControls(ctx,{device_id:id});
 assert.ok(root.innerHTML.includes("pc-controls"),id);
 assert.ok(!root.innerHTML.includes("<unsafe>"),id);
 assert.equal(writes.length,0,id);
 const find=label=>[...root.innerHTML.matchAll(/<button[^>]*data-act="(\d+)"[^>]*>([^<]*)<\/button>/g)].find(x=>x[2]===label);
 const click=label=>{
  const btn=find(label);
  assert.ok(btn,id+" "+label);
  const el={dataset:{act:btn[1]},disabled:btn[0].includes("disabled")};
  return listeners.click({target:{closest:()=>el}});
 };
 return {ctx,writes,reads,root,find,click,notices};
}
test("14 independent panels render without device writes, including when offline",async()=>{
 for(const [id,d] of Object.entries(tests)){
  await mount(id,d);
  await mount(id,{online:false,configured:false});
 }
});
test("rapid controls POST exactly once, with device-specific payloads",async()=>{
 for(const [id,btn,endpoint,body] of [
  ["purifier","开启","purifier/command",{heating:true}],["ac:master","制热","devices/master/command",{power:true,mode:"heat"}],
  ["tv","IPTV 直播","tv/apps/iptv",{}],["plug","开启","plug/command",{on:true}],["aupu","30 分钟","aupu/timed-mode",{mode:1}],
  ["hotata","上升","hotata/command",{action:"up"}],["dreame","回充","dreame/command",{action:"charge"}],
  ["opple","开启","opple/command",{power:true}],["oven","开启","oven/command",{action:"power_on"}],
  ["hood","2 档","hood/command",{wind_speed:2}],["water-heater","开启","water-heater/command",{power:true}]
 ]){
  const {writes,click,notices}=await mount(id,tests[id]);
  await Promise.all([click(btn),click(btn)]);
  assert.deepEqual(writes,[["/api/"+endpoint,body,"POST"]],id+" "+JSON.stringify(notices));
  if(id==="purifier")assert.match(notices[0][0],/待确认/);
 }
});
test("purifier requires a fresh online powered state with no pending writes",async()=>{
 for(const patch of [{power:false},{power:null},{online:false},{stale:true},{state:"unknown"},{control:{can_write:true,heating:false,pending:true}}]){
  const {writes,click}=await mount("purifier",{...tests.purifier,...patch});await click("开启");assert.equal(writes.length,0);
 }
});
test("purifier cancellation, lost reply and mismatched readback never imply success or replay a POST",async()=>{
 const d=tests.purifier;
 const cancelled=await mount("purifier",d,{confirm:false});
 await cancelled.click("开启");
 assert.equal(cancelled.writes.length,0);
 const cases=[
  {failSend:true},
  {reply:{result:"confirmed",status:{...d,configured:true,online:true}}},
  {reply:{result:"confirmed",status:{...d,configured:true,online:true,control:{pending:true,heating:true}}}}
 ];
 for(const variant of cases){
  const panel=await mount("purifier",d,variant);
  await panel.click("开启");
  assert.equal(panel.writes.length,1);
  assert.equal(panel.reads.length,2);
  assert.equal(panel.notices[0][1],true);
 }
});
test("oven start requires a closed door; capability-specific AC settings do not leak",async()=>{
 const oven=await mount("oven",{...tests.oven,door_open:true});
 assert.match(oven.root.innerHTML,/disabled[^>]*>开始烹饪/);
 const ac=await mount("ac:master",tests["ac:master"]);
 assert.match(ac.root.innerHTML,/防直吹/);
 assert.doesNotMatch(ac.root.innerHTML,/下出风/);
 assert.match(ac.root.innerHTML,/step="0.5"/);
});
test("PC10 presets use one atomic action; each device retains its own telemetry",async()=>{
 for(const [label,brightness,color_temperature] of [["夜灯",8,2700],["暖光",38,2900],["自然",75,4300],["明亮",100,5800]]){
  const panel=await mount("opple",tests.opple);
  await panel.click(label);
  assert.deepEqual(panel.writes,[["/api/opple/command",{power:true,brightness,color_temperature},"POST"]]);
 }
 assert.match((await mount("ac:master",{...tests["ac:master"],steady_heat:true})).root.innerHTML,/8℃保温/);
 assert.match((await mount("plug",{...tests.plug,on:true,electric_power:300,max_power:2000})).root.innerHTML,/15%/);
 assert.match((await mount("dreame",tests.dreame)).root.innerHTML,/type="email"/);
 const scale=await mount("xiaomi-scale",{collector_enabled:true,poll_seconds:120},{
  resources:{"/api/xiaomi-scale/history?limit=2":[{weight:71,unit:"kg"},{weight:140,unit:"jin"}],
   "/api/xiaomi-scale/preferences":{display_unit:"kg",target_weight_kg:68,target_enabled:true}}});
 assert.match(scale.root.innerHTML,/\+1\.00 kg/);
 assert.match(scale.root.innerHTML,/还差 3\.00 kg/);
 assert.match(scale.root.innerHTML,/每 2 分钟/);
});
test("PC10 rejects unsafe heating, offline TV, unknown BLE and capability gaps",async()=>{
 const heater=await mount("water-heater",{...tests["water-heater"],gas_safe:null});
 await heater.click("开启");
 assert.equal(heater.writes.length,0);
 const tv=await mount("tv",{...tests.tv,online:false});
 await tv.click("IPTV 直播");await tv.click("开启");
 assert.equal(tv.writes.length,0);
 const ble=await mount("ais-light",{connected:true,paired:true,bonded:true});
 assert.doesNotMatch(ble.root.innerHTML,/开灯/);
 assert.doesNotMatch((await mount("opple",{...tests.opple,capabilities:["power"]})).root.innerHTML,/暖光/);
});
test("PC10 feedback is based on the response, not successful transport",async()=>{
 for(const [options,label] of [
  [{reply:{ok:true}},/待确认/],[{reply:{ok:false}},/执行失败/],
  [{reply:{confirmed:true,on:false,online:true}},/待确认/],
  [{reply:{on:true,online:true}},/执行成功/],
  [{failSend:Error("响应超时")},/执行超时/],
  [{failSend:{status:403,message:"do-not-display"}},/权限/]]){
  const p=await mount("plug",tests.plug,options);
  await p.click("开启");
  assert.match(p.notices[0][0],label);
  assert.doesNotMatch(p.notices[0][0],/do-not-display/);
  assert.equal(p.writes.length,1);
 }
});
test("PC10 stop may preempt movement exactly once; late response must not overwrite stop",async()=>{
 let release;
 const pending=new Promise(resolve=>{release=resolve});
 const p=await mount("hotata",tests.hotata,{reply:body=>body.action==="up"?pending:{ok:true}});
 const move=p.click("上升");
 await Promise.all([p.click("暂停"),p.click("暂停")]);
 release({ok:false});await move;
 assert.deepEqual(p.writes.map(x=>x[1].action),["up","stop"]);
 assert.equal(p.notices.length,1);
});
