const fs=require("node:fs"),path=require("node:path");
const base="http://127.0.0.1:19884";
function sampleData(){
  const at="2026-04-05T12:00:01+08:00";
  const spec=[
    ["ac:a","ac","客厅空调","客厅"],["ac:b","ac","主卧空调","主卧"],["ac:c","ac","次卧空调","次卧"],
    ["tv","tv","索尼电视","客厅"],["aupu","bath_heater","奥普浴霸","卫生间"],["water-heater","water_heater","燃气热水器","厨房"],
    ["purifier","purifier","史密斯净水机","厨房"],["hotata","drying_rack","好太太晾衣机","阳台"],["plug","plug","米家智能插座","客厅"],
    ["opple","light","欧普照明","餐厅"],["dreame","vacuum","追觅扫地机","客厅"],["hood","hood","史密斯油烟机","厨房"],
    ["oven","oven","史密斯蒸烤箱","厨房"],["xiaomi-scale","scale","小米体脂秤","主卧"],["ais-light","light","蓝牙灯具","未分配"],
    ["ezviz:cam0","camera","客厅摄像头","客厅"],["ezviz:cam1","camera","卧室摄像头","卧室"],["tmall","tmall","天猫精灵","全屋"]
  ];
  const devices=spec.map(([device_id,device_type,name,room])=>{
    const key=device_type==="plug"?"on":"power";
    return {device_id,name,device_type,room,verification_status:device_id==="ais-light"?"unverified":"verified",
      properties:["ac","tv","plug","light"].includes(device_type)?[{key,label:"电源开关",type:"bool",writable:true,action_supported:true,trigger_supported:true,condition_supported:true,schedule_supported:true,verification_status:"verified"}]:[],actions:[]};
  });
  const sceneText=fs.readFileSync(path.resolve(__dirname,"../app/scenes.py"),"utf8");
  const scenes=Array.from(sceneText.matchAll(/"id": "(\w+)",\s*"name": "(.+?)",\s*"icon": ".+?",\s*"description": "(.+?)",\s*"note": "(.+?)",\s*"confirm": "(.+?)"/g),([,id,name,description,note,confirm])=>({id,name,description,note,confirm}));
  scenes[0].last_run={executed_at:at,ok_count:1,skipped_count:0,failed_count:0,results:[{target:"客厅空调",action:"关机",status:"ok"}]};
  const ac=devices.slice(0,3).map((d,i)=>({id:d.device_id.slice(3),room:d.room,online:true,power:i===0,target_temperature:25,current_temperature:24,mode:"Cool",fan_speed:"Auto",
    capabilities:{vertical_swing:["default","full"],horizontal_swing:i?["default","full"]:[],sleep:true,turbo:true,light:true}}));
  const cameras=["客厅","卧室"].map((room,i)=>({id:"cam"+i,name:room+"摄像头",online:true,cloud_linked:true,cloud_online:true,privacy_mask:false,defence:true,sd_card_ok:true,indicator_light:true,
    capabilities:{ptz:true,live_sub:true,live_hd:true,local_capture:true,audio_listen:true,privacy_mask:true,defence:true,indicator_light:true,ptz_presets:true,ptz_mirror:true},presets:[{preset_index:1,name:"门口"}]}));
  const trigger={type:"device_state",device_id:"ac:a",property:"power",value:true,operator:"EQ",on_enter_only:true};
  const act={type:"device_set_value",device_id:"opple",property:"power",value:false};
  const rule={automation_id:"r1",name:"夜间灯光联动",enabled:true,category:"照明",priority:50,triggers:[trigger],trigger_type:"device_state",actions:[act],
    conditions:{operator:"AND",children:[{operator:"TIME_RANGE",time_windows:[{name:"夜间",start_time:"22:00",end_time:"06:00",enabled:true}]}]},last_status:"completed",last_triggered_at:at};
  const task={id:"t1",name:"夜间照明关闭",schedule_kind:"daily",time_of_day:"22:00",enabled:true,timezone:"Asia/Shanghai",actions:[{kind:"device",action_type:"device_set_value",device_id:"opple",property:"power",value:false}],last_run_at:at,next_run_at:"2026-04-05T22:00:00+08:00",last_status:"ok"};
  const summary={scheduler_running:true,total_count:2,enabled_count:1,today_pending_count:1};
  const conn=Object.fromEntries(devices.slice(3,13).map(d=>[d.device_id,d.device_type!=="vacuum"]));
  for(const d of ac)conn["ac:"+d.id]=d.online;
  const data={
    "/api/auth/status":{authenticated:true},"/api/system/connectivity":conn,
    "/api/system/diagnostics":{ok:true,version:"2.2.0",platform:{device_count:16,online_count:12,offline_count:1,unknown_count:3},adapters:{count:2,items:[{brand:"格力",protocol:"局域网"},{brand:"索尼",protocol:"IP 控制"}]},databases:[{name:"timers.db",size_kb:120},{name:"automations.db",size_kb:164}],uptime_seconds:21021,runtime:{cpu_mean_pct:2.1,rss_mb:319,fd_count:26,thread_count:8,asyncio_task_count:16,pid:200},schedulers:{timers_v2:summary,automation_enabled:1,automation_rules:1,legacy_schedules:0}},
    "/api/capabilities":{devices},"/api/devices":ac,"/api/scenes":scenes,
    "/api/automations":[rule],"/api/automations/capabilities":{devices,scenes},
    "/api/automations/status/summary":{enabled_rules:1,total_rules:1,ownership:[],pending_tasks:[]},
    "/api/automations/logs/list":[{automation_name:rule.name,device_id:"opple",created_at:at,status:"ok",summary:"关闭照明"}],
    "/api/automations/activity":{as_of:at,hours:{"2026-04-05 12":1},days:[{day:"2026-04-05",counts:{completed:1}}],recent:[{name:rule.name,status:"completed",duration_ms:823,started_at:at}]},
    "/api/timers":[task,{...task,id:"w1",name:"夜间联动",actions:[],enabled:false,workflow_nodes:[{...task.actions[0],type:"device_action"},{type:"delay",seconds:60}]}],
    "/api/timers/catalog":{devices,condition_devices:devices,templates:[],scenes},"/api/timers/summary":summary,
    "/api/timers/runs":[{id:"run1",timer_id:"t1",timer_name:task.name,started_at:at,status:"ok",duration_ms:635,confirmed:true}],
    "/api/ezviz":{cameras},"/api/ezviz/captures":{captures:[]},"/api/ezviz/events":{events:[]},"/api/ezviz/templates":{templates:[]},
    "/api/alerts":{alerts:[{title:"连续运行提醒",detail:"已达到设置的运行时长",device:"客厅空调",severity:"warning"}],checked_at:at,config:{enabled:true}},
    "/api/alerts/config":{enabled:true,notify_offline:true,notify_recovery:true,ac_max_hours:8,aupu_max_minutes:45,purifier_filter_min_pct:10,cooldown_minutes:60},
    "/api/purifier/schedules":[{id:"p1",enabled:true,start_time:"06:30",end_time:"08:00",repeat:"workdays"}],
    "/api/oven":{online:true,modes:[{id:1,name:"蒸",default_temp:100,min_temp:60,max_temp:100}]},
    "/api/plug":{online:true,on:true,electric_power:25},
    "/api/purifier":{online:true,configured:true,state:"connected",control:{heating:false},metrics:[{key:"hot_water_temperature",value:36}],power:true},
    "/api/aupu":{online:true,mode:0,modes:["待机","弱暖风","强暖风","吹风","换气","干燥","杀菌除臭"].map((name,value)=>({name,value}))},
    "/api/tv":{online:true,power:true,volume:15,muted:false},"/api/tmall":{devices:[{name:"客厅音箱",online:true,ip:"192.0.2.1"}]},
  };
  for(const d of devices)data["/api/"+d.device_id]??={configured:false,online:false};
  for(const a of ac)data["/api/devices/"+a.id]=a;
  const rooms=Array.from(new Set(devices.map(x=>x.room))).map((name,i)=>({id:"r"+i,name,enabled:true,icon:"home",sort_order:i,notes:""}));
  const categories=Array.from(new Set(devices.map(x=>x.device_type))).map((id,i)=>({id,name:devices.find(x=>x.device_type===id).name,sort_order:i,icon:"grid"}));
  const brandNames=["格力","格力","格力","索尼","奥普","华为","史密斯","好太太","米家","欧普","追觅","史密斯","史密斯","小米","AIS","萤石","萤石","天猫精灵"];
  const brands=[...new Set(brandNames)].map(name=>({id:"b"+brandNames.indexOf(name),name,connection:"unknown",authorization:"unknown",protocol:"示例协议",setup:"configured",count:brandNames.filter(x=>x===name).length,alias:"",adapter:"测试适配器"}));
  data["/api/admin/resources"]={rooms,categories,brands,devices:devices.map((d,i)=>({...d,enabled:true,registered:true,sort_order:i,notes:"",room_id:rooms.find(r=>r.name===d.room).id,category_id:d.device_type,brand_id:"b"+brandNames.indexOf(brandNames[i]),brand:brandNames[i],available:true,setup:"configured",connection:"unknown"}))};
  const base="/api/admin/analytics/",end=Math.floor(Date.now()/1000),start=end-86400;
  const items=[{device_id:"plug",capability:"electric_power",value:25,unit:"W",observed_at:end-60,received_at:end-60,quality:"measured",source:"lan"}];
  data[base+"catalog"]={rooms,devices:data["/api/admin/resources"].devices,capabilities:["electric_power"]};
  data[base+"latest"]=data[base+"history"]={items,grain:"raw",start,end};
  const empty={quality:"missing",kwh:null};
  data[base+"energy"]={start,end,devices:[],trend:[],rooms:[],today:empty,yesterday:empty,week:empty,month:empty,selected:empty};
  data[base+"performance"]={start,end,daily:[],devices:[],operations:{}};
  const me={id:"legacy",username:"legacy",role:"super",enabled:true,all_devices:true,name:"家庭管理员",permissions:["device.view","device.control","device.configure","resource.manage","scene.run","automation.manage","timer.manage","data.read","data.export","system.manage","user.manage","role.manage","audit.read","video.live","video.playback","video.privacy","video.ptz","video.audio","video.capture","video.events","video.settings","health.read"],devices:[],rooms:[],scenes:[]};
  data["/api/admin/me"]=me;
  data["/api/admin/users"]={users:[me],roles:[{id:"super",name:"超级管理员",permissions:me.permissions,allowed:me.permissions}],permissions:me.permissions,sessions:[],devices:devices.map(d=>({id:d.device_id,name:d.name})),rooms,scenes};
  data["/api/admin/audit"]={items:[],more:false,total:0,offset:0,limit:50};
  const snapshots=Object.fromEntries(devices.map(d=>{
    const key=d.device_id,online=conn[key]??null;
    const state=ac.find(a=>"ac:"+a.id===key)||data["/api/"+key]||{};
    const safe=Object.fromEntries(["power","on","mode","target_temperature","current_temperature","electric_power"]
      .filter(k=>state[k]!=null).map(k=>[k,state[k]]));
    return [key,{state:safe,online,observed_at:end,revision:0,quality:online==null?"unknown":"reported"}];
  }));
  data["/api/realtime/snapshot"]={stream_id:"mock",revision:0,devices:snapshots,
    system:{...data["/api/system/diagnostics"],sampled_at:end,mqtt:{connected:true,subscribed:true}},
    overview:{activity:data["/api/automations/activity"]},
    alerts:{checked_at:at,count:1,config:data["/api/alerts/config"],
      alerts:data["/api/alerts"].alerts.map(a=>({...a,id:"ac_long_on:a"}))}};
  return {data,devices};
}

const {chromium}=require(process.env.PLAYWRIGHT_PATH||"playwright");
const assert=require("node:assert/strict");
const root=path.resolve(__dirname,"../app/static");
const out=process.env.PC_EVIDENCE_DIR||".venv/admin-review";
(async()=>{
  const browser=await chromium.launch({channel:"chrome"});
  const errors=[];
  try{
    const page=await browser.newPage({serviceWorkers:"block",locale:"zh-CN",timezoneId:"Asia/Shanghai"});
    await page.addInitScript(()=>{
      window.EventSource=class{
        constructor(){
          window.testSource=this;
          queueMicrotask(()=>this.onmessage?.({data:JSON.stringify({stream_id:"mock",revision:0,events:[],type:"heartbeat"})}));
        }
        close(){this.onmessage=null}
      };
    });
    const {data,devices}=sampleData();
    const writes=[],simulations=[];
    let cold=false;
    page.setDefaultTimeout(3000);
    page.on("pageerror",err=>errors.push([page.url(),err.stack||err.message]));
    page.on("console",m=>{if(m.type()==="error")errors.push([page.url(),m.text().slice(0,220)])});
    let accept=false;
    page.on("dialog",d=>accept?d.accept():d.dismiss());
    await page.route("**/*",route=>{
      const req=route.request(),url=new URL(req.url()),p=url.pathname;
      if(url.origin!==base){errors.push("external request");return route.abort()}
      if(req.method()==="POST"&&p==="/api/automations/r1/simulate"){simulations.push(p);return route.fulfill({json:{would_execute:false,planned_steps:[]}})}
      if(cold&&p==="/api/devices")errors.push("implicit discovery");
      if(cold&&p==="/api/capabilities")return route.fulfill({json:{devices:devices.slice(3)}});
      if(req.method()!=="GET"){writes.push([p,req.postDataJSON()]);return route.fulfill({json:{}})}
      if(p.startsWith("/api/")){
        if(p.includes("live."))errors.push("autoplay");
        return route.fulfill({json:data[p]??[]});
      }
      if(p==="/admin"||p.startsWith("/admin/")){
        const html=fs.readFileSync(path.join(root,"admin/index.html"),"utf8");
        return route.fulfill({contentType:"text/html",body:html.replace("<body ",'<body data-snapshot="离线测试样例" ')});
      }
      const file=path.join(root,p==="/favicon.ico"?"favicon.ico":p.slice(8));
      if(!file.startsWith(root+path.sep)||!fs.existsSync(file))return route.abort();
      return route.fulfill({path:file});
    });
    const ready=async()=>{
      await page.waitForFunction(()=>document.querySelector("#timestamp")?.textContent.includes("测试样例")||document.querySelector("#timestamp")?.textContent==="更新失败");
      assert.equal(await page.locator("#workspace [role=alert]").count(),0,page.url()+JSON.stringify(errors));
      const markers={"":".pc-legend div",system:".pc-info",diagnostics:"tbody a",alerts:"[data-alert]",
        notifications:'input[name="ac_max_hours"]:enabled',operations:"tbody .pc-badge"};
      const marker=markers[new URL(page.url()).pathname.split("/")[2]||""];
      if(marker)await page.waitForSelector(marker);
    };
    async function shot(name,width,save=true){
      await ready();
      const result=await page.evaluate(()=>{
        const visible=s=>document.querySelector(s)?.getBoundingClientRect().width>0;
        const bad=[...document.querySelectorAll("a[href]")].filter(x=>!x.pathname.startsWith("/admin")&&!(x.pathname==="/h5"&&x.textContent.includes("手机版"))&&!x.download);
        return {path:location.pathname,bad:bad.map(x=>x.pathname),frame:!!document.querySelector("iframe,.view-nav"),
          shell:["aside","header",".pc-crumb","nav a[aria-current]","#workspace"].every(visible),
          overflow:document.documentElement.scrollWidth-innerWidth,
          broken:/192\.0\.2\.1|undefined|\bNaN\b/.test(document.querySelector("#workspace").innerText)};
      });
      if(result.bad.length||result.frame||!result.shell||result.overflow>1||result.broken||!result.path.startsWith("/admin"))errors.push([width,name,result]);
      if(save)await page.screenshot({path:out+"/"+width+"/"+name+".png",animations:"disabled"});
    }
    const start=async k=>{await page.goto(base+"/admin"+(k?"/"+k:""));await ready()};
    const click=async sel=>{await page.locator(sel).first().click();await ready()};
    const close=async()=>{await page.keyboard.press("Escape");await page.waitForSelector("dialog",{state:"hidden"})};
    // Exercise actual mounted views before the viewport matrix. No external requests.
    const snap=data["/api/realtime/snapshot"],original=structuredClone(snap);
    const push=async event_type=>{
      const revision=++snap.revision;
      await page.evaluate(({event_type,revision})=>window.testSource.onmessage({data:JSON.stringify({
        stream_id:"mock",type:"events",revision,events:[{event_type,revision,event_id:"mock:"+revision}]
      })}),{event_type,revision});
    };
    await start("alerts");
    await page.fill('input[aria-label="搜索"]',"空调");
    await page.selectOption('select[aria-label="筛选"]',{label:"预警"});
    await page.locator("[data-alert]").first().click();
    await page.waitForSelector("dialog[open] .pc-panel h2");
    snap.alerts.alerts[0].detail="更新后的说明";
    await push("alert.created");
    await page.waitForFunction(()=>document.querySelector("dialog .pc-panel").innerText.includes("更新后的说明"));
    snap.alerts.alerts=[];snap.alerts.count=0;
    await push("alert.resolved");
    await page.waitForFunction(()=>document.querySelector("dialog .pc-panel").innerText.includes("已恢复"));
    assert.equal(await page.locator("[data-alert]").count(),0);
    assert.equal(await page.inputValue('input[aria-label="搜索"]'),"空调");
    assert.equal(await page.inputValue('select[aria-label="筛选"]'),"预警");
    await close();
    await start("notifications");
    const field='input[name="ac_max_hours"]';
    await page.fill(field,"7");
    snap.alerts.config={...snap.alerts.config,ac_max_hours:4,last_push_error:true};
    await push("notification.updated");
    await page.waitForSelector("[data-conflict]");
    assert.equal(await page.inputValue(field),"7");
    assert.ok(await page.locator(field).evaluate(el=>document.activeElement===el));
    assert.match(await page.innerText("[data-last]"),/失败/);
    await start("diagnostics");
    await page.locator("[data-pagination] button").last().click();
    await page.locator('input[aria-label="搜索"]').focus();
    snap.devices["ais-light"]={online:false,quality:"stale",observed_at:1,revision:snap.revision+1,state:{}};
    await push("device.offline");
    await page.waitForFunction(()=>document.querySelector("tbody").innerText.includes("已过期"));
    assert.match(await page.innerText("[data-pagination]"),/2\s*\/\s*2/);
    assert.equal(await page.locator('tr[data-sync="ais-light"] .pc-badge').innerText(),"未知");
    assert.ok(await page.locator('input[aria-label="搜索"]').evaluate(el=>document.activeElement===el));
    await start("system");
    await page.evaluate(()=>window.savedMetric=document.querySelector(".pc-info"));
    snap.system.runtime={...snap.system.runtime,rss_mb:444,cpu_mean_pct:22.3,fd_count:62};
    snap.system.mqtt={connected:false,subscribed:false};
    await push("system.metrics_updated");
    await page.waitForFunction(()=>document.querySelector("#workspace").innerText.includes("444 MiB"));
    assert.ok(await page.evaluate(()=>window.savedMetric.isConnected));
    assert.match(await page.innerText("#workspace"),/未连接/);
    assert.match(await page.innerText("#workspace"),/22.3%/);
    assert.equal(await page.locator(".pc-facts strong").nth(2).innerText(),"62");
    data["/api/realtime/snapshot"]=original;
    console.log("Live alert, draft, diagnosis and system updates OK");
    for(const [w,h] of [[1366,768],[1440,900],[1920,1080],[2560,1440]]){
      await page.setViewportSize({width:w,height:h});await start("");
      const routes=await page.locator("nav a").evaluateAll(links=>links.map(x=>x.pathname));
      console.log(w,routes.length);
      for(const path of routes){
        await click('nav a[href="'+path+'"]');
        const key=path.split("/")[2]||"overview";
        await shot(key,w);
        assert.equal(new URL(page.url()).pathname,path);
        if(w===1366){
          await page.reload();await ready();
          assert.equal(new URL(page.url()).pathname,path);
          if(key==="schedules"){
            await click('button:text-is("运行记录")');await click('button:text-is("明细")');await shot("schedule-result",w);await close();
            await click('button:text-is("等待节点")');await shot("schedule-queue",w);
            await click('button:text-is("一次性计划")');await shot("legacy-timers",w);
          }
          if(key==="rules"){await click('button:text-is("模拟")');await page.waitForSelector("dialog[open]");await shot("rule-simulation",w);await close();await click('button:text-is("更多")');await click('button:text-is("关联")');await shot("rule-link",w);await close()}
          if(key==="devices"){await click("[data-more]");await shot("device-links",w);await close();await click("#columns");await shot("columns",w);await close();await click("#viewMode");await shot("cards",w);await click("#viewMode")}
          if(key==="scenes"){await click("[data-scene] button");await shot("scene-info",w);await close()}
          if(key==="plans"){await click("#newPlan");await shot("plan-form",w);await close();await click("[data-plan-row] button");await shot("plan-edit",w);await close()}
          if(key==="video"){await click("[data-v=rename]");await shot("preset",w);await close();await click("[data-v=settings]");await shot("camera-settings",w);await close()}
        }
      }
      for(const d of devices){
        await start("devices/"+encodeURIComponent(d.device_id));
        await shot("device-"+d.device_id.replace(":","-"),w,w===1366||["ac:a","tv","purifier"].includes(d.device_id));
      }
      for(const item of ["rules/r1","rules/new","schedules/t1","schedules/new","workflows/w1","workflows/new","plans?device=water-heater","plans?device=oven"]){
        await start(item);await shot(item.replace(/[/?=]/g,"-"),w);
      }
      await start("devices");
      await click('a[href="/admin/devices/ac%3Aa"]');
      await page.goBack();await ready();assert.equal(new URL(page.url()).pathname,"/admin/devices");
      await page.goForward();await ready();assert.match(page.url(),/devices\/ac/i);
      console.log("checked",w,errors.slice(0,3));
    }
    assert.deepEqual(writes,[]);
    assert.equal(simulations.length,1);
    cold=true;
    await start("diagnostics");await start("devices");
    await click("#discover");
    assert.deepEqual(writes,[]);
    cold=false;
    await start("devices/plug");
    const toggle=page.locator('#controlHost button:text-is("关闭")').first();
    await toggle.click();
    assert.deepEqual(writes,[]);
    accept=true;
    await Promise.all([page.waitForResponse(r=>r.url()===base+"/api/plug/command"),
      toggle.evaluate(b=>{b.click();b.click()})]);
    await page.waitForLoadState("networkidle");
    assert.deepEqual(writes,[["/api/plug/command",{on:false}]]);
    assert.deepEqual(errors,[]);
    console.log("Admin routes OK");
  }catch(err){console.error(errors.slice(-4));throw err}
  finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
