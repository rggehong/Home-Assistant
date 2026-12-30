// node --test tests/pc15_devices.cjs: dependency-free state contracts.
// PLAYWRIGHT_PATH=... node tests/pc15_devices.cjs: also run the offline DOM test.
const assert=require("node:assert/strict"),test=require("node:test");
const fs=require("node:fs"),path=require("node:path"),vm=require("node:vm");
const source=name=>fs.readFileSync(path.join(__dirname,"../app/static",name),"utf8");
const window={AdminPages:{}};
vm.runInNewContext(source("admin/devices.js"),{window});
const {feed,merge}=window.AdminDeviceFeed;
const sample=(state,revision=1,observed_at=100)=>({state,revision,observed_at,online:true,quality:"reported"});
test("PC15 uses per-device revisions, rejects older timestamps and permits a new stream",()=>{
  let watch,alive=true;
  const ctx={current:()=>alive,live:{watch:opts=>{watch=opts}}},seen=[];
  feed(ctx,["plug"],rows=>seen.push(rows[0][1].state.on));
  const push=(plug,stream_id="a",aborted=false)=>watch.run({snapshot:{devices:{plug,tv:sample({volume:22})},stream_id},signal:{aborted}});
  assert.deepEqual([...watch.events],["device.*"]);
  assert.equal(watch.seconds,30);
  push(sample({on:false},2));
  push(sample({on:true},1,102));
  push(sample({on:true},3,99));
  push(sample({on:true},2));
  push(sample({on:true},1),"b");
  push(sample({on:false},2),"b",true);
  alive=false;push(sample({on:false},3),"b");
  assert.deepEqual(seen,[false,true]);
});
test("PC15 preserves zero, false, established capabilities and does not promote permission to actual heating",()=>{
  const plug=merge("plug",{on:true,electric_power:90,can_write:false},sample({on:false,electric_power:0,can_write:true}));
  assert.equal(plug.electric_power,0);
  assert.equal(plug.can_write,false);
  assert.equal(plug.on,false);
  const purifier=merge("purifier",{control:{heating:false,can_write:false},metrics:[{key:"clean_tds",value:50}]},
    sample({power:true,heating:true,heater_running:true,clean_tds:0}));
  assert.equal(purifier.heater_running,undefined);
  assert.equal(purifier.control.heating,true);
  assert.equal(purifier.control.can_write,false);
  assert.equal(purifier.metrics[0].value,0);
  const stale={...sample({power:true}),quality:"stale"};
  assert.equal(merge("ac:master",{power:false},stale).online,null);
  assert.equal(merge("ac:master",{power:false},stale).power,false);
  assert.equal(merge("ezviz:c",{privacy_mask:true},stale).privacy_mask,true);
  assert.equal(merge("ezviz:c",{privacy_mask:false},stale).privacy_mask,null);
  assert.equal(merge("oven",{door_open:false},sample({door_open:null})).door_open,null);
});

if(require.main===module&&!process.env.NODE_TEST_CONTEXT)test("PC15 offline Chrome: keyed rows, editing, safety, privacy and archive",async()=>{
  const {chromium}=require(process.env.PLAYWRIGHT_PATH||"playwright");
  const browser=await chromium.launch({channel:"chrome"});
  try{
    const page=await browser.newPage({serviceWorkers:"block"});
    const errors=[],traffic=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.route("**/*",route=>{
      const u=new URL(route.request().url());
      if(u.origin!=="http://localhost:19288"){errors.push("outbound");return route.abort()}
      if(u.pathname==="/admin/devices")return route.fulfill({contentType:"text/html",body:'<body class="pc"><main></main></body>'});
      traffic.push(u.pathname);
      if(u.pathname==="/api/ezviz/c/live.mjpeg")return route.fulfill({contentType:"image/svg+xml",body:'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>'});
      return route.abort();
    });
    await page.goto("http://localhost:19288/admin/devices");
    await page.evaluate(()=>{window.AdminPages={}});
    for(const name of ["ui_utils.js","purifier.js","admin/devices.js","admin/controls.js","admin/video.js"])
      await page.addScriptTag({content:source(name)});
    await page.evaluate(()=>{
      const root=document.querySelector("main");
      const entries=[["ac:a","ac"],["plug","plug"],["aupu","bath_heater"],["dreame","vacuum"],["purifier","purifier"],["opple","light"],["water-heater","water_heater"],["oven","oven"]]
        .map(([device_id,device_type])=>({name:"测试"+device_id,device_id,device_type}));
      let route,watch,version=0,snapshot;
      window.resources=async patch=>{
        Object.assign(entries.find(e=>e.device_id===patch.device_id),patch);
        for(const w of watch.filter(w=>w.events.includes("resource.*")))
          await w.run({snapshot,events:[{event_type:"resource.updated"}],signal:route.signal});
      };
      window.reads=[];window.sends=[];
      window.push=async(id,state,extra={})=>{
        snapshot={devices:{[id]:{revision:++version,observed_at:Date.now()/1000,quality:"reported",online:true,state,...extra}},stream_id:"mock"};
        for(const w of watch.filter(w=>w.events.includes("device.*")))
          await w.run({snapshot,events:[{resource_id:id}],signal:route.signal});
      };
      window.mount=async(key,id,data,write=true)=>{
        route?.abort();route=new AbortController();watch=[];
        const signal=route.signal;snapshot={devices:{},stream_id:"mock"};
        const ctx={root,id,query:new URLSearchParams(),can:k=>write||k!=="device.control",permitted:()=>true,
          current:()=>!signal.aborted,on:(target,name,fn)=>target.addEventListener(name,fn,{signal}),
          cleanup:fn=>signal.addEventListener("abort",fn,{once:true}),toast:()=>{},confirm:async()=>true,
          esc:SmartHomeUI.escHtml,icon:()=>"",badge:(s,t)=>'<span class="pc-badge '+t+'">'+SmartHomeUI.escHtml(s)+'</span>',
          live:{watch:opts=>{watch.push(opts)},snapshot:()=>snapshot},
          catalog:async()=>structuredClone(entries),
          get:async p=>{reads.push(p);return typeof data==="function"?data(p):{configured:true,online:true,...structuredClone(data)}},
          send:async(p,b)=>{sends.push([p,b]);return {ok:false}}};
        await window.AdminPages[key](ctx);
      };
    });
    const directory=await page.evaluate(async()=>{
      await mount("devices",null,{});
      const search=document.querySelector("input[type=search]");
      search.focus();
      const nodes=[...document.querySelectorAll("tbody tr")];
      await push("plug",{on:true,electric_power:0});
      await push("ac:a",{mode:"Cool",power:true,current_temperature:23,target_temperature:24});
      await push("aupu",{mode:1,light:true});
      await push("dreame",{state_text:"清扫中",battery:69});
      await push("opple",{power:true,brightness:20,color_temperature:3900});
      await push("water-heater",{preheat:false});
      await push("purifier",{power:true,heating:true});
      await resources({device_id:"plug",name:"新名称",room:"卧室"});
      const content=document.querySelector("tbody").innerText;
      const stable=nodes.every(n=>n.isConnected)&&search===document.activeElement;
      document.querySelector("#viewMode").click();
      const tile=document.querySelector("[data-row='1']");
      await push("plug",{on:true,electric_power:30});
      return {stable,content,card:tile.isConnected&&tile.innerText,reads};
    });
    assert.ok(directory.stable);
    for(const value of ["0 W","制冷","23℃","弱暖风","清扫中","3900 K","零冷水关","允许加热","新名称","卧室"])
      assert.ok(directory.content.includes(value),directory.content);
    assert.match(directory.card,/30 W/);
    assert.deepEqual(directory.reads,[]);
    const ac=await page.evaluate(async()=>{
      await mount("devices","ac:a",{power:true,mode:"Cool",current_temperature:22,target_temperature:23,capabilities:{mode_constraints:true}});
      const input=document.querySelector("[name=target_temperature]");
      input.focus();input.value="27";input.dispatchEvent(new Event("input",{bubbles:true}));
      const values=document.querySelector(".pc-dometrics");
      await push("ac:a",{power:true,mode:"Heat",current_temperature:24,target_temperature:25});
      await resources({device_id:"ac:a",room:"客厅"});
      const focused=input===document.activeElement;
      input.blur();await push("ac:a",{target_temperature:25.5});
      const before=values.innerText;
      await push("ac:a",{mode:"Auto"});
      return {focused,edited:input.value,still:values.isConnected,disabled:input.disabled,before,reads,sends};
    });
    assert.ok(ac.focused&&ac.still&&ac.disabled);
    assert.equal(ac.edited,"27");
    assert.match(ac.before,/制热/);assert.match(ac.before,/25.5 ℃/);
    assert.deepEqual(ac.reads,["/api/devices/a"]);
    assert.deepEqual(ac.sends,[]);
    const safety=await page.evaluate(async()=>{
      const form={state:"connected",power:true,control:{heating:false,can_write:true},metrics:[{key:"clean_tds",label:"净水 TDS",value:11}]};
      await mount("devices","purifier",form);
      const details=document.querySelector("details");
      details.open=true;
      const field=details.querySelector("input");
      field.focus();field.value="draft";field.setSelectionRange(2,2);
      await push("purifier",{power:true,heating:true,clean_tds:0});
      const keep=details.open&&field===document.activeElement&&field.value==="draft"&&field.selectionStart===2;
      const purifier=document.querySelector("main").innerText;
      await mount("devices","opple",{power:false,brightness:45,color_temperature:3000},false);
      await push("opple",{power:true,brightness:70,color_temperature:3200});
      const locked=!document.querySelector("main :is(button,input):enabled");
      await mount("devices","oven",{door_open:false,can_write:true,modes:[{id:1,name:"加热",min_temp:40,max_temp:110}]});
      const start=document.querySelector("form button[type=submit]");
      await push("oven",{door_open:true});
      await resources({device_id:"oven",meta:{enabled:false}});
      return {keep,purifier,locked,blocked:start.disabled&&start.isConnected&&document.querySelector("#controlHost").inert};
    });
    assert.ok(safety.keep&&safety.locked&&safety.blocked);
    assert.match(safety.purifier,/允许加热/);
    assert.match(safety.purifier,/无即时反馈/);
    await page.evaluate(async()=>{
      window.camera={id:"c",name:"测试画面",online:true,cloud_linked:true,cloud_online:true,privacy_mask:false,defence:false,
        sd_card_ok:true,capabilities:{privacy_mask:true,defence:true,ptz:true,ptz_left_right:true,live_sub:true,local_capture:true}};
      await mount("video",null,{cameras:[camera]});
      await push("ezviz:c",{privacy_mask:false,defence:true});
    });
    assert.equal(traffic.length,0);
    await page.locator("[data-v=play]").click();
    await page.waitForSelector(".vc-cell img");
    const camera=await page.evaluate(async()=>{
      const img=document.querySelector(".vc-cell img"),stage=document.querySelector(".vc-stage"),speed=document.querySelector(".vc-speed");
      speed.focus();speed.value="2";speed.dispatchEvent(new Event("change",{bubbles:true}));
      await push("ezviz:c",{privacy_mask:false,defence:false,sd_card_ok:false});
      const stable=img.isConnected&&stage.isConnected&&speed===document.activeElement&&speed.value==="2";
      await push("ezviz:c",{privacy_mask:true});
      const blocked=!img.isConnected&&document.querySelector("[data-v=play]").disabled&&
        document.querySelector("[data-v=capture]").disabled&&document.querySelector("[data-dir=left]").disabled;
      await push("ezviz:c",{privacy_mask:false});
      const idle=!document.querySelector(".vc-cell img")&&!document.querySelector("[data-v=play]").disabled;
      await push("ezviz:c",{privacy_mask:null});
      const unknown=document.querySelector("[data-v=play]").disabled;
      await mount("playback",null,{cameras:[camera]});
      const video=document.querySelector("video"),query=document.querySelector(".vc-playback button");
      await push("ezviz:c",{privacy_mask:true});
      return {stable,blocked,idle,unknown,masked:video.isConnected&&query.disabled};
    });
    assert.deepEqual(camera,{stable:true,blocked:true,idle:true,unknown:true,masked:true});
    assert.deepEqual(traffic,["/api/ezviz/c/live.mjpeg"]);
    const archive=await page.evaluate(async()=>{
      const events=[{id:"1",camera_name:"测试",summary:"事件一",acknowledged:false}];
      await mount("events",null,p=>p==="/api/ezviz"?{cameras:[camera]}:{events:structuredClone(events)});
      const row=document.querySelector(".vc-events tbody tr"),input=document.querySelector(".vc-events input");
      input.focus();input.value="测试";
      events.unshift({id:"2",camera_name:"测试",summary:"事件二",acknowledged:false});
      await push("ezviz:c",{defence:true});
      return {stable:row.isConnected&&input===document.activeElement,rows:document.querySelectorAll("tbody tr").length,
        manual:reads.some(p=>p.includes("sync=1")),sends};
    });
    assert.deepEqual(archive,{stable:true,rows:2,manual:false,sends:[]});
    assert.deepEqual(errors,[]);
  }finally{await browser.close()}
});
