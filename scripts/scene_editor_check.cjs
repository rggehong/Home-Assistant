"use strict";
// Offline component round trip: actual editors and DOM events; no server, device or network.
const {chromium}=require(process.env.PLAYWRIGHT_PATH || process.argv[2] || "playwright");
const path=require("node:path"), assert=require("node:assert/strict");
const base=path.resolve(__dirname,"../app/static");
const light={device_id:"light",name:"玄关灯",device_type:"light",properties:[
  {key:"power",label:"照明",type:"bool",writable:true}]};
const camera={device_id:"camera:1",name:"客厅摄像头",device_type:"camera",properties:[
  {key:"privacy_mask",label:"镜头遮蔽",type:"bool",writable:true}]};
const t={type:"device_state",device_id:"light",property:"power",value:true,operator:"EQ",on_enter_only:true};
const a={type:"device_set_value",device_id:"camera:1",property:"privacy_mask",value:true,id:"start",
  params:{extra:["future"]},claim_ownership:true,require_ownership:false,skip_if_already_active:true};
const off={...a,id:"end",value:false,claim_ownership:false,require_ownership:true};
const rule={automation_id:"r",version:4,name:"回家隐私保护",description:"保留原说明",category:"家庭安防",priority:81,
  sort_order:9,enabled:false,trigger_type:"device_state",triggers:[t],
  conditions:{operator:"AND",children:[{operator:"TIME_RANGE",time_windows:[
    {id:"wk",name:"夜间",enabled:true,start_time:"19:20",end_time:"06:00",weekdays:[1,3,5],date_start:"2026-12-12",date_end:"2027-02-10"}]}]},
  actions:[a],
  exit_conditions:{enabled:true,triggers:[{...t,value:false}],conditions:{operator:"EQ",device_id:"light",property:"power",value:false},
    actions:[{...off,id:"end2"}],cancel_delayed_tasks:false,verify_real_state:true},
  execution_policy:{cooldown_seconds:37,timeout_seconds:30,max_retries:0,overlap_policy:"restart",respect_manual_override:true,ownership_tracking:true}};
const complex={...rule,conditions:{operator:"NOT",children:[rule.conditions]},actions:[
  {type:"condition",id:"branch",condition:rule.conditions,then_actions:[a,
    {id:"pause",type:"delay",delay_seconds:34,then_actions:[{type:"notify",id:"notice",title:"隐私提醒",notify_event:"on_success"}]}],
    else_actions:[{type:"notify",title:"保留",message:"提醒",notify_event:"on_partial"}]}]};
const unsafe={...rule,actions:[{...a,claim_ownership:false}],exit_conditions:{...rule.exit_conditions,
  actions:[{...off,require_ownership:false}]}};

(async()=>{
  const browser=await chromium.launch({channel:"chrome",headless:true});
  const errors=[],evidence=process.argv[3];
  async function setup(which,data,width){
    const pc=which==="pc";
    const page=await browser.newPage({viewport:{width,height:900},serviceWorkers:"block",offline:true,locale:"zh-CN"});
    page.setDefaultTimeout(3500);
    page.on("pageerror",err=>errors.push(err.message));
    page.on("dialog",dialog=>dialog.accept());
    await page.route("**/*",route=>{errors.push("unexpected network request");return route.abort()});
    await page.setContent(pc?'<body class="pc"><main class="pc-view"></main><aside></aside></body>':'<body><main></main></body>');
    for(const css of ["design_tokens",...(pc?["admin/shell","admin/workspace","admin/rules"]:["automations"])]){
      await page.addStyleTag({path:path.join(base,css+".css")});
    }
    for(const file of ["ui_utils","scene_editor",...(pc?["admin/rules","admin/history"]:["automations"])]){
      await page.addScriptTag({path:path.join(base,file+".js")});
    }
    await page.evaluate(async({data,pc,devices})=>{
      const root=document.querySelector("main"), api="/api/automations";
      const row={execution_id:"exec-11",automation_id:"r",automation_name:"回家隐私保护",created_at:"2026-12-30T09:00:02+08:00",
        device_id:"camera:1",phase:"exit",status:"skipped",summary:"你已接管，跳过恢复",detail:{
          version:4,source:"exit",code:"manual_override",before:true,after:true,owner_before:"automation",owner_after:"manual",duration_ms:0}};
      window.calls=[];window.messages=[];
      const read=async url=>{
        if(url===api)return data?[structuredClone(data)]:[];
        if(url.endsWith("/capabilities"))return {devices};
        if(url.endsWith("/status/summary"))return {pending_tasks:[]};
        if(url.endsWith("/merges"))return [];
        if(url.includes("/logs/list"))return [row];
        throw Error("unexpected read "+url);
      };
      const send=async(url,body,method="POST")=>{
        calls.push({url,body,method});
        if(url.endsWith("/validate"))return {valid:true,errors:[],warnings:[]};
        if(url.endsWith("/duplicate")||url===api||url===api+"/r")return {};
        throw Error("unexpected write "+url);
      };
      const toast=v=>messages.push(v);
      if(pc){
        await AdminPages.rules({root,id:data?.list?null:data?"r":"new",esc:SmartHomeUI.escHtml,get:read,send,
          toast,go:()=>{},confirm:async()=>true,query:new URLSearchParams(),current:()=>true,
          badge:v=>SmartHomeUI.escHtml(v),on:(el,k,fn)=>el.addEventListener(k,fn),
          panel:(_,html)=>{const n=document.querySelector("aside");n.innerHTML=html;return n}});
      }else{
        await createAutomationsPanel({container:root,showToast:toast,
          api:(url,opt)=>opt.method?send(url,opt.body&&JSON.parse(opt.body),opt.method):read(url)}).load();
        if(!data?.list)root.querySelector(data?'[data-auto-act=edit]':'[data-auto-act=new-rule]').click();
      }
    },{data,pc,devices:[light,camera]});
    return page;
  }
  const save=async(page,pc,valid=true)=>{
    await page.locator(pc?'button:text-is("保存规则")':"[data-ed-act=save]").click();
    if(!valid){
      assert.equal(await page.evaluate(()=>calls.length),0);
      return;
    }
    const {calls,messages}=await page.evaluate(()=>({calls,messages}));
    assert.equal(calls.length,2,JSON.stringify(messages));
    assert.equal(calls[0].url,"/api/automations/validate");
    assert.ok(["POST","PUT"].includes(calls[1].method));
    return calls[1].body;
  };
  const capture=async(page,which)=>{
    if(!evidence)return;
    await page.locator("[data-end-mode=protected]").evaluate(n=>n.scrollIntoView({block:"center"}));
    await page.screenshot({path:path.join(evidence,"scene-"+which+".png")});
  };
  try{
    for(const initial of [rule,complex]){
      let current=structuredClone(initial);
      for(const [which,width] of [["pc",1440],["h5",320],["pc",1366],["desktop",1200]]){
        const pc=which==="pc";
        const page=await setup(which,current,width);
        const preview=await page.locator(pc?"#rulePreview":".auto-preview-banner").innerText();
        assert.match(preview,/玄关灯.*客厅摄像头.*手动/);
        if(!pc&&initial===complex)assert.match(await page.locator("body").innerText(),/原样保留/);
        const name=which+" 编辑";
        await page.locator(pc?".pc-toolbar input[name=name]":"[data-ed-field=name]").fill(name);
        if(initial===rule)await capture(page,which);
        if(!pc)assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth),0);
        const result=await save(page,pc);
        const {automation_id,version,...expected}=current;
        assert.deepEqual(result,{...expected,name,expected_version:version});
        delete result.expected_version;
        current={...result,automation_id,version:version+1};
        await page.close();
      }
      console.log((initial===rule?"simple":"nested")+" PC → H5 (320px) → PC → desktop: OK");
    }
    for(const which of ["pc","h5"]){
      const pc=which==="pc",width=pc?1440:390;
      let page=await setup(which,unsafe,width);
      await save(page,pc,false);
      assert.match(await page.locator("body").innerText(),/禁止无控制权/);
      await page.locator("[data-end-mode=protected]").click();
      const fixed=await save(page,pc);
      assert.equal(fixed.actions[0].claim_ownership,true);
      assert.equal(fixed.exit_conditions.actions[0].require_ownership,true);
      await page.close();
      page=await setup(which,rule,width);
      await page.locator("[data-end-mode=keep]").click();
      const keep=await save(page,pc);
      assert.equal(keep.exit_conditions.enabled,false);
      assert.deepEqual(keep.exit_conditions.actions,rule.exit_conditions.actions);
      await page.close();
      page=await setup(which,rule,width);
      await page.locator("[data-end-mode=custom]").click();
      await page.locator(pc?"input[name=require_ownership]":"[data-ed-check=exitGuard]").last().uncheck();
      await save(page,pc,false);
      await page.close();
      page=await setup(which,{...rule,list:true},width);
      if(pc)await page.locator('button:text-is("更多")').click();
      await page.locator(pc?'button:text-is("执行过程")':'[data-auto-act=logs]').click();
      const detail=await page.locator(pc?".plan-trace":".auto-log-detail").innerText();
      assert.match(detail,/本场景 → 手动接管.*0 毫秒.*版本 4.*exec-11.*manual_override/);
      if(!pc)await page.locator("[data-auto-mode=list]").click();
      await page.locator(pc?'button:text-is("复制")':'[data-auto-act=duplicate]').click();
      assert.equal(await page.evaluate(()=>calls.at(-1).url),"/api/automations/r/duplicate");
      await page.close();
      console.log(which+" unsafe block + explicit repair, keep/custom, trace, duplicate endpoint: OK");
    }
    const page=await setup("h5",null,390);
    await page.locator("[data-ed-field=name]").fill("新建隐私");
    await page.locator('[data-act-field="0:device_id"]').selectOption("camera:1");
    await page.locator("[data-ed-check=exitEnabled]").check();
    const created=await save(page,false);
    assert.equal(created.actions[0].claim_ownership,true);
    assert.equal(created.exit_conditions.actions[0].require_ownership,true);
    assert.equal(created.exit_conditions.actions[0].value,false);
    assert.equal(created.enabled,false);
    assert.equal(created.expected_version,undefined);
    await page.close();
    const admin=await setup("pc",null,1440);
    await admin.locator(".pc-toolbar input[name=name]").fill("新建联动");
    const setTarget=async(section,device,prop,value)=>{
      const target=admin.locator("#planFlow>.pc-box").nth(section);
      for(const [key,label] of [["device_id",device],["property",prop],["value",value]]){
        await target.locator("select[name="+key+"]").last().selectOption({label});
      }
    };
    await setTarget(0,"玄关灯","照明","开启");
    await setTarget(2,"客厅摄像头","镜头遮蔽","开启");
    await admin.locator("#planFlow>.pc-box").nth(3).locator("input[name=enabled]").check();
    await admin.locator("#planFlow>.pc-box").nth(3).locator('button:text-is("＋ 触发事件")').click();
    await setTarget(3,"玄关灯","照明","关闭");
    await admin.locator("#planFlow>.pc-box").nth(3).locator('button:text-is("＋ 动作")').click();
    await setTarget(3,"客厅摄像头","镜头遮蔽","关闭");
    const createdPC=await save(admin,true);
    assert.equal(createdPC.actions[0].claim_ownership,true);
    assert.equal(createdPC.exit_conditions.actions[0].require_ownership,true);
    assert.equal(createdPC.exit_conditions.actions[0].value,false);
    assert.equal(createdPC.enabled,false);
    await admin.close();
    assert.deepEqual(errors,[]);
    console.log("H5 + PC new protected rule: OK; no page or network errors");
  }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
