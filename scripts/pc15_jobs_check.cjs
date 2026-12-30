"use strict";
// Offline DOM check. No application server, login, external network or controls.
const {chromium}=require(process.env.PLAYWRIGHT_PATH||process.argv[2]||"playwright");
const path=require("node:path"),assert=require("node:assert/strict");
const base=path.resolve(__dirname,"../app/static/admin");

(async()=>{
  const browser=await chromium.launch({channel:"chrome",headless:true});
  try{
    const page=await browser.newPage({serviceWorkers:"block",offline:true,locale:"zh-CN"});
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    await page.route("**/*",route=>route.abort());
    await page.setContent('<body class="pc"><main class="pc-view"></main><aside></aside></body>');
    for(const file of ["shell","workspace","rules","tasks"])await page.addStyleTag({path:path.join(base,file+".css")});
    await page.addStyleTag({content:"#taskGrid .pc-scroll {max-width:280px}"});
    await page.addScriptTag({path:path.join(base,"../scene_editor.js")});
    for(const file of ["rules","tasks","plans","history","analysis"])await page.addScriptTag({path:path.join(base,file+".js")});
    const result=await page.evaluate(async()=>{
      const log=[],assert=(ok,label)=>{if(!ok)throw Error(label);log.push(label)};
      const root=document.querySelector("main"),box=document.querySelector("aside");
      const $=s=>root.querySelector(s),date="2026-06-09T10:00:00+08:00";
      const actions=[{kind:"device",action_type:"device_off",device_id:"plug"}];
      const task={name:"测试任务",id:"t",actions,enabled:false,schedule_kind:"daily",time_of_day:"10:00"};
      const flow={...task,id:"w",workflow_nodes:[{type:"delay",amount:10,unit:"seconds"}]};
      const rule={name:"测试规则",automation_id:"r",version:1,enabled:true,actions:[],triggers:[]};
      const plan={id:"p",repeat:"daily",enabled:true,start_time:"08:00",end_time:"09:00"};
      const scene={id:"s",name:"测试场景",description:"示例",note:"示例"};
      const runs=Array.from({length:18},(_,i)=>({id:"run"+i,timer_id:"t",timer_name:"测试"+i,started_at:date,status:"waiting_delay"}));
      const data={"/api/timers":[task,flow],"/api/timers/catalog":{devices:[]},
        "/api/timers/summary":{scheduler_running:true},"/api/schedules":[],"/api/timers/checkpoints?status=pending":[],
        "/api/timers/followups?status=pending":[],"/api/timers/runs?limit=60":runs,"/api/timers/runs?limit=200":runs,
        "/api/automations":[rule],"/api/automations/merges":[],"/api/automations/status/summary":{pending_tasks:[]},
        "/api/automations/capabilities":{devices:[]},"/api/automations/activity":{as_of:date,days:[],recent:[]},
        "/api/automations/logs/list?limit=100&automation_id=r":[{automation_id:"r",execution_id:"x",phase:"action",status:"ok",summary:"正在处理"}],
        "/api/purifier/schedules":[plan],"/api/scenes":[scene]};
      const esc=x=>String(x??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll('"',"&quot;");
      const get=async path=>{if(!(path in data))throw Error("unexpected path "+path);return structuredClone(data[path])};
      let callbacks,ctrl;
      async function open(key,id=null){
        ctrl?.abort();ctrl=new AbortController();callbacks=[];
        root.replaceChildren();box.replaceChildren();root.onclick=null;
        const {signal}=ctrl;
        await AdminPages[key]({root,key,id,esc,get,query:new URLSearchParams(),signal,principal:{id:"legacy"},can:()=>true,
          badge:name=>"<b>"+esc(name)+"</b>",on:(el,k,f)=>el.addEventListener(k,f,{signal}),current:()=>!signal.aborted,
          panel:(_,html)=>{box.innerHTML=html;return box},live:{read:get,watch:sub=>{callbacks.push(sub.run);return ()=>{}}}});
      }
      const update=async(...events)=>Promise.all(callbacks.map(run=>run({events,signal:ctrl.signal})));
      const step=(type,id)=>({event_type:type+".step",resource_id:id,payload:{action:"device_action",step:2,status:"running"}});
      const type=(el,value)=>{el.focus();el.value=value;el.dispatchEvent(new Event("input"))};
      const click=label=>[...root.querySelectorAll("button")].find(x=>x.textContent===label).click();

      await open("schedules");
      const input=$("input[name=q]"),scroll=$("#taskGrid .pc-scroll");
      scroll.scrollLeft=50;
      type(input,"测试");input.setSelectionRange(1,1);
      task.last_status="failed";task.last_error="异常";
      await update();
      assert(input===document.activeElement&&input.selectionStart===1&&input.value==="测试","task search selection");
      assert(scroll===$("#taskGrid .pc-scroll")&&scroll.scrollLeft===50,"task horizontal scroll");
      assert($("#taskGrid").textContent.includes("失败"),"task failure");
      await open("workflows");
      await update(step("workflow","w"));
      assert($("[data-job]").textContent.includes("第 2 步"),"workflow progress");
      await open("workflows","w");
      const name=$("input[name=name]");type(name,"未保存内容");
      flow.name="其他人修改";await update();
      assert(name===document.activeElement&&name.value==="未保存内容"&&$("[data-remote]").textContent.includes("草稿"),"workflow draft retained");
      await open("rules");
      const checked=$("[data-rule-index]");checked.click();
      rule.last_status="failed";await update();
      assert(checked===$("[data-rule-index]")&&checked.checked&&$("#rulesGrid").textContent.includes("失败"),"rule selection");
      click("更多");click("执行过程");await Promise.resolve();
      const detail=box.querySelector("details");detail.open=false;
      data["/api/automations/logs/list?limit=100&automation_id=r"][0].summary="已结束";
      await update(step("automation","r"));
      assert(detail===box.querySelector("details")&&!detail.open&&detail.textContent.includes("已结束"),"rule panel and disclosure retained");
      await open("rules","r");
      const draft=$("input[name=name]");type(draft,"草稿");rule.version++;await update();
      assert(draft===document.activeElement&&draft.value==="草稿"&&$("[data-remote]").textContent.includes("草稿"),"rule draft retained");
      await open("plans");click("编辑");
      const time=box.querySelector("input[name=start_time]");type(time,"11:11");plan.start_time="08:30";await update();
      assert(time===document.activeElement&&time.value==="11:11"&&box.textContent.includes("草稿"),"plan draft retained");
      await open("scenes");click("详情");
      scene.last_run={executed_at:date,ok_count:0,failed_count:1,skipped_count:0,results:[{status:"failed",target:"<img>",detail:"异常"}]};
      await update();
      assert(box.textContent.includes("异常")&&!box.querySelector("img")&&$("tbody").textContent.includes("失败 1"),"scene panel and escaping");
      await open("executions");click("下一页");
      const body=$("tbody").textContent;
      runs.unshift({...runs[0],id:"new",timer_name:"新记录"});await update();
      assert($("tbody").textContent===body&&!$("[data-updates]").hidden,"page two new-record prompt");
      $("[data-updates]").click();
      assert($("tbody").textContent.includes("新记录")&&$("[data-updates]").hidden,"accept new records");
      await open("analysis");
      data["/api/automations/activity"].days=[{day:"2026-06-09",counts:{failed:17}}];await update();
      assert($(".pc-facts").textContent.includes("17"),"analysis data");
      return log;
    });
    assert.deepEqual(errors,[]);
    console.log("Passed",result.length,"offline checks:",result.join(", "));
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
