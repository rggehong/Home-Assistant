(() => {
  "use strict";
  const {grid,facts,status,dt,clean,patch,receipt}=window.AdminGrid;
  const pages=window.AdminPages;
  const valid=(ctx,signal)=>ctx.current()&&!signal?.aborted;
  const yesNo=(v,yes,no)=>v===true?yes:v===false?no:"—";
  const priority={error:0,warning:1};

  pages.alerts=async ctx=>{
    const {esc:e,root,send,toast}=ctx;
    let alerts=new Map(),detail,selected,checked,lastConfig={},busy=false;
    const draw=grid(ctx,"当前告警",["等级","关联设备","告警内容","状态","说明","本次检测","操作"],[],{
      filter:"等级",immediate:true,empty:"当前没有可展示的活动告警",
      before:'<p class="pc-muted">正在读取监测缓存…</p>',
      actions:'<button type="button" class="pc-btn" data-alert-read-all="1">全部已读</button><a class="pc-btn" href="/admin/notifications">通知设置</a>'});
    const readBadge=a=>a.acknowledged?ctx.badge("已知晓","green"):a.read?ctx.badge("已读","gray"):ctx.badge("未读","amber");
    function repaintTable(){
      const rows=[...alerts.values()].sort((a,b)=>(priority[a.severity]??2)-(priority[b.severity]??2)).map(a=>({
        id:a.id,tag:a.severity==="error"?"异常":a.severity==="warning"?"预警":"提醒",
        cells:[status(ctx,a.severity),e(clean(a.device)),e(clean(a.title)),readBadge(a),e(clean(a.detail)),dt(checked),
          `<span class="pc-toolbar"><button data-alert="${e(a.id)}">详情</button>`+
          `${!a.read?`<button data-alert-read="${e(a.id)}">标为已读</button>`:""}`+
          `${!a.acknowledged?`<button data-alert-ack="${e(a.id)}">已知晓</button>`:""}</span>`]}));
      const total=checked?rows.length:"待检测";
      const unreadTotal=checked?[...alerts.values()].filter(a=>!a.read).length:"—";
      draw.update(rows,facts(ctx,[["本次告警",total],["未读",unreadTotal],["异常",checked?rows.filter(x=>x.tag==="异常").length:"—"],
        ["告警推送",yesNo(lastConfig?.enabled,"已启用","未启用")],["最近推送",dt(lastConfig?.last_push_at)]])+
        `<p class="pc-muted">监测缓存 · ${checked?"最近检测 "+dt(checked):"等待检测，尚不能判定有无告警"}${lastConfig?.last_push_error?" · 上次推送失败":""}</p>`);
    }
    function updateDetail(){
      if(!detail||!selected)return;
      const current=alerts.get(selected.id);
      if(current)selected=current;
      const {device,title,detail:description,severity}=selected;
      const state=current?status(ctx,severity):checked?ctx.badge("已恢复","green"):ctx.badge("待检测","gray");
      const ackState=current?readBadge(current):"";
      const controls=current
        ? `<div class="pc-toolbar">${!current.read?`<button type="button" class="pc-btn" data-alert-read="${e(current.id)}">标为已读</button>`:""}`+
          `${!current.acknowledged?`<button type="button" class="pc-btn primary" data-alert-ack="${e(current.id)}">已知晓</button>`:""}</div>`
        : "";
      patch(detail,`<div class="pc-stack"><div class="pc-toolbar">${state} ${ackState} ${e(clean(device))}</div>
        <h2>${e(clean(title))}</h2><p>${e(clean(description))}</p>${controls}
        <p class="pc-muted">最近检测：${dt(checked)}${current?"":" · 上方为最近一次告警内容"}</p></div>`);
    }
    async function mutateAlert(kind,id){
      if(busy||typeof send!=="function")return;
      busy=true;
      try{
        if(kind==="read-all"){
          await send("/api/alerts/read-all",{});
          for(const [k,item] of alerts)alerts.set(k,{...item,read:true});
          toast?.("已全部标为已读");
        }else if(kind==="read"&&id){
          await send("/api/alerts/read",{alert_id:id});
          const cur=alerts.get(id);
          if(cur)alerts.set(id,{...cur,read:true});
          toast?.("已标为已读");
        }else if(kind==="ack"&&id){
          await send("/api/alerts/ack",{alert_id:id,acknowledged:true});
          const cur=alerts.get(id);
          if(cur)alerts.set(id,{...cur,read:true,acknowledged:true});
          toast?.("已确认知晓");
        }
        if(ctx.current()){repaintTable();updateDetail()}
        ctx.live?.sync?.();
      }catch{
        toast?.("操作未完成，请稍后重试",true);
      }finally{busy=false}
    }
    function handleAction(event){
      const target=event.target?.closest?.("[data-alert-read-all],[data-alert-read],[data-alert-ack],[data-alert]");
      if(!target?.dataset)return;
      if(target.dataset.alertReadAll){mutateAlert("read-all");return}
      if(target.dataset.alertRead){mutateAlert("read",target.dataset.alertRead);return}
      if(target.dataset.alertAck){mutateAlert("ack",target.dataset.alertAck);return}
      if(target.dataset.alert&&alerts.has(target.dataset.alert)){
        const item=alerts.get(target.dataset.alert);
        detail=ctx.panel("告警详情","",{drawer:true,onClose:()=>{detail=selected=null}});
        if(detail)ctx.on(detail,"click",handleAction);
        selected=item;updateDetail();
      }
    }
    ctx.on(root,"click",handleAction);
    ctx.live?.watch({seconds:30,events:["alert.*","notification.*"],run:({signal,snapshot})=>{
      const d=snapshot.alerts;
      if(!valid(ctx,signal)||!Array.isArray(d?.alerts))return;
      checked=d.checked_at;
      lastConfig=d.config||{};
      alerts=new Map(d.alerts.map(a=>[a.id,a]));
      repaintTable();
      updateDetail();
    }});
  };

  pages.notifications=async ctx=>{
    const {root,send,toast}=ctx;
    const url="/api/alerts/config";
    const fields=[["ac_max_hours","空调连续运行（小时）",1,72,.1],["aupu_max_minutes","浴霸连续运行（分钟）",10,240],
      ["purifier_filter_min_pct","滤芯剩余阈值（%）",1,50],["cooldown_minutes","同类告警间隔（分钟）",5,1440]];
    const toggles=[["enabled","启用告警"],["notify_offline","空调离线通知"],["notify_recovery","恢复通知"]];
    const checks=[...toggles,["clear_webhook"],["clear_secret"]];
    const secrets=["webhook_url","webhook_secret"];
    let baseline=null,pending=null,dirty=false,changes=0,saving=false;
    root.innerHTML=`<form class="pc-stack">
      <div class="pc-toolbar" data-conflict hidden>
        检测策略已变化，当前输入已保留。<button class="pc-btn" type="button">载入最新配置</button>
      </div>
      <div class="pc-split">
      <section class="pc-box pc-stack"><h2>飞书通知</h2>
      <p class="pc-muted" data-channel>正在读取…</p>
      ${[["webhook_url","机器人地址","clear_webhook"],["webhook_secret","签名密钥","clear_secret"]].map(([k,label,clear])=>`<label class="pc-field">${label}<input type="password" name="${k}" autocomplete="new-password" placeholder="留空保留原值"></label>
        <label><input type="checkbox" name="${clear}"> 清除原${label}</label>`).join("")}
      <p class="pc-muted" data-last></p>
      <button type="button" class="pc-btn" id="testPush" disabled>发送测试通知</button></section>
      <section class="pc-box pc-stack"><h2>检测策略</h2>
      <div class="pc-toolbar">${toggles.map(([k,l])=>`<label><input type="checkbox" name="${k}" disabled> ${l}</label>`).join("")}</div>
      ${fields.map(([k,l,min,max,step=1])=>`<label class="pc-field">${l}<input type="number" name="${k}" min="${min}" max="${max}" step="${step}" required disabled></label>`).join("")}
      <button class="pc-btn primary" type="submit" disabled>保存设置</button></section></div></form>`;
    const form=root.querySelector("form"),f=form.elements,conflict=root.querySelector("[data-conflict]");
    const caution=cfg=>JSON.stringify([...toggles,...fields].map(([k])=>cfg[k]));
    const test=root.querySelector("#testPush"),submit=form.querySelector("[type=submit]");
    function showDelivery(cfg){
      root.querySelector("[data-channel]").textContent="机器人："+yesNo(cfg.webhook_configured,"已配置","未配置")+" · 签名："+yesNo(cfg.secret_configured,"已配置","未配置");
      root.querySelector("[data-last]").textContent="最近推送："+dt(cfg.last_push_at)+(cfg.last_push_error?" · 上次推送失败":"");
      test.disabled=!cfg.webhook_configured;
    }
    function apply(cfg){
      for(const [k] of fields){f[k].value=cfg[k];f[k].disabled=false}
      for(const [k] of toggles){f[k].checked=cfg[k];f[k].disabled=false}
      submit.disabled=false;
      baseline=caution(cfg);pending=null;dirty=false;conflict.hidden=true;
    }
    form.oninput=()=>{dirty=true;changes++};
    conflict.querySelector("button").onclick=async()=>{
      if(!pending||!await ctx.confirm("放弃本页未保存的填写内容并载入最新配置？")||!pending)return;
      form.reset();apply(pending);
    };
    ctx.live?.watch({seconds:30,events:["notification.*","alert.*"],run:({signal,snapshot})=>{
      const cfg=snapshot.alerts?.config;
      if(!valid(ctx,signal)||!cfg)return;
      showDelivery(cfg);
      if(saving||!fields.every(([k])=>Number.isFinite(cfg[k]))||!toggles.every(([k])=>typeof cfg[k]==="boolean"))return;
      if(baseline===caution(cfg)){pending=null;conflict.hidden=true;return}
      if(baseline&&(dirty||form.contains(document.activeElement))){pending=cfg;conflict.hidden=false;return}
      apply(cfg);
    }});
    form.onsubmit=async ev=>{
      ev.preventDefault();
      if(!baseline||saving)return;
      const payload={},submitted=changes;
      for(const [k] of checks)payload[k]=f[k].checked;
      for(const [k] of fields)payload[k]=Number(f[k].value);
      for(const k of secrets)if(f[k].value)payload[k]=f[k].value;
      if(payload.clear_webhook&&payload.webhook_url||payload.clear_secret&&payload.webhook_secret)return toast("请勿同时填写并清除同一项",true);
      if(!await ctx.confirm((pending?"保存会覆盖其他会话更新的检测策略。":"")+"将保存全屋告警与推送配置，是否继续？"))return;
      saving=true;submit.disabled=true;
      try{
        const saved=await send(url,payload,"PUT");
        if(!ctx.current())return;
        showDelivery(saved);
        if(changes===submitted){form.reset();apply(saved)}
        else for(const k of secrets)if(payload[k]===f[k].value)f[k].value="";
        toast("配置已保存");
      }catch{toast("保存失败，请检查配置",true)}
      finally{saving=false;submit.disabled=false}
    };
    test.onclick=async()=>{
      if(!await ctx.confirm("向已保存的飞书机器人发送一条测试消息？"))return;
      try{
        const res=await send("/api/alerts/test");
        toast(res.sent?"消息已发送":"发送未确认",!res.sent);
      }catch{toast("测试未成功",true)}
    };
  };

  pages.system=async ctx=>{
    const {esc:e,badge,root}=ctx;
    const unit=(n,u)=>Number.isFinite(n)?n+u:"—";
    const list=(title,values)=>`<section class="pc-box"><h2>${title}</h2><dl class="pc-info">${values.map(([k,v])=>`<div><dt>${e(k)}</dt><dd>${e(v??"—")}</dd></div>`).join("")}</dl></section>`;
    const read=n=>Number.isFinite(n)?"读取正常":"未取得";
    root.innerHTML='<div class="pc-stack">正在读取系统缓存…</div>';
    const host=root.firstElementChild;
    ctx.live?.watch({seconds:10,events:["system.*","schedule.*","automation.*","workflow.*","device.online","device.offline","device.status_unknown"],run:({signal,snapshot,elapsedMs})=>{
      if(!valid(ctx,signal)||!snapshot.system)return;
      const d=snapshot.system,r=d.runtime||{},s=d.schedulers||{},t=s.timers_v2||{},mqtt=d.mqtt||{};
      const uptime=Number.isFinite(d.uptime_seconds)?Math.floor(d.uptime_seconds/3600)+" 时 "+Math.floor(d.uptime_seconds%3600/60)+" 分 "+Math.floor(d.uptime_seconds%60)+" 秒":"—";
      const adapterRows=(d.adapters?.items||[]).map(x=>{
        const row=d.adapter_states?.[x.adapter_id];
        return [x.brand||"设备适配器",row&&(row.online||row.offline)?"在线 "+row.online+" · 离线 "+row.offline:"已注册 · 状态未知"];
      });
      patch(host,`<div class="pc-toolbar"><span class="pc-push">${d.ok?badge("服务在线","green"):badge("需检查","red")}　SmartHome · ${d.version?"v"+e(d.version):"—"}</span>
        <span class="pc-muted">最近采样：${d.sampled_at?dt(new Date(d.sampled_at*1000).toISOString()):"—"}</span>
        <a class="pc-btn" href="/admin/diagnostics">设备诊断</a></div>
        ${facts(ctx,[["运行时长",uptime],["进程内存",unit(r.rss_mb," MiB")],["文件描述符",r.fd_count],["快照接口耗时",unit(Math.round(elapsedMs)," ms")]])}
        <div class="pc-split">
        ${list("任务调度",[["定时中心",yesNo(t.scheduler_running,"运行中","未运行")],["启用任务",t.enabled_count],["今日待执行",t.today_pending_count],["启用规则",s.automation_enabled],["旧版计划",s.legacy_schedules]])}
        ${list("运行环境",[["进程 CPU · 启动至今单核均值",unit(r.cpu_mean_pct,"%")],["设备适配器",d.adapters?.count],["工作线程",r.thread_count],["异步任务",r.asyncio_task_count],["进程编号",r.pid],["空调在线",d.ac_registry?.online]])}
        ${list("数据库业务读取 · 非完整性检查",[["定时中心摘要",read(t.total_count)],["规则库计数",read(s.automation_rules)],["后台采样耗时",unit(d.sample_ms," ms")]])}
        ${list("热水器 MQTT · 连接缓存",[["连接",yesNo(mqtt.connected,"已连接","未连接")],["订阅",yesNo(mqtt.subscribed,"已订阅","未订阅")]])}
        ${list("数据库文件 · 容量",(d.databases||[]).map(x=>[x.name,unit(x.size_kb," KiB")]))}
        ${list("适配器 · 已知端点缓存",adapterRows)}
        </div>`);
    }});
  };

  pages.diagnostics=async ctx=>{
    const {esc:e}=ctx;
    const draw=grid(ctx,"连接与能力检查",["设备","房间","缓存状态","最近采样","登记属性","已验证写属性","查看"],[],{
      immediate:true,before:'<p class="pc-muted">使用现有连接缓存。未知可能表示未采集、未配置或样本过期，不等同于离线。</p>'});
    let devices,version=0;
    ctx.live?.watch({seconds:15,events:["device.*","resource.*"],run:async({snapshot,events=[],signal})=>{
      const current=++version;
      const refresh=events.some(event=>/^(resource\.|device\.(?:added|deleted|created|removed|renamed|updated|registered|discovered))/.test(event.event_type));
      const rows=!devices||refresh||!events.length?await ctx.catalog({refresh:!!devices,signal}):devices;
      if(!valid(ctx,signal)||current!==version)return;
      devices=Array.from(new Map(rows.map(row=>[row.device_id,row])).values());
      draw.update(devices.map(d=>{
        const sample=snapshot.devices?.[d.device_id];
        const v=["reported","cached"].includes(sample?.quality)?sample.online:null,label=v===true?"在线":v===false?"离线":"未知";
        const stamp=sample?.observed_at;
        const observed=Number.isFinite(stamp)&&stamp>0?dt(new Date(stamp*1000).toISOString()):"—";
        const properties=d.properties||[];
        return {id:d.device_id,tag:label,cells:[e(d.name),e(d.room),ctx.badge(label,v===true?"green":v===false?"red":"gray"),
          observed+(sample?.quality==="stale"?" · 已过期":sample?.quality==="cached"?" · 连接缓存":""),properties.length,
          properties.filter(p=>p.writable&&p.verification_status==="verified").length,
          `<a href="/admin/devices/${encodeURIComponent(d.device_id)}">设备详情</a>`]};
      }));
    }});
  };

  pages.operations=async ctx=>{
    const f=ctx.query.get("device"),q=f?"&device_id="+encodeURIComponent(f):"";
    const devices=await ctx.catalog(),names=new Map(devices.map(d=>[d.device_id,d.name]));
    const rules=ctx.can("automation.manage"),timers=ctx.can("timer.manage");
    const draw=grid(ctx,"操作记录",["时间","来源","设备","关联任务","状态","摘要"],[],{
      filter:"来源",before:'<div class="pc-muted">仅显示授权范围内的自动化日志与定时任务执行记录，不包含未公开的人工操作。</div>',
      actions:f?`<a class="pc-btn" href="/admin/operations">取消筛选 · ${ctx.esc(names.get(f)||"未知设备")}</a>`:""});
    let version=0;
    ctx.live?.watch({seconds:30,events:["automation.*","schedule.*","workflow.*"],run:async({events=[],signal,initial,manual})=>{
      if(!initial&&!manual&&events.length&&events.every(x=>/\.(?:step|progress|step_started|step_completed)$/.test(x.event_type)))return;
      const current=++version;
      const [logs,runs]=await Promise.all([
        rules?ctx.live.read("/api/automations/logs/list?limit=300"+q,{signal}):[],
        timers?ctx.live.read("/api/timers/runs?limit=200"+q,{signal}):[]]);
      if(!valid(ctx,signal)||current!==version)return;
      const rows=[];
      const add=(id,tag,time,device,name,key,message)=>{
        rows.push({id:tag+":"+id,time:Date.parse(time),tag,cells:[dt(time),tag,ctx.esc(names.get(device)||"—"),ctx.esc(name),status(ctx,key),ctx.esc(clean(message))]});
      };
      logs.forEach((l,i)=>add(l.log_id??l.id??i,"自动化",l.created_at,l.device_id,l.automation_name,l.status,l.summary));
      runs.forEach((r,i)=>add(r.id??i,"定时任务",r.started_at,r.device_id,r.timer_name,receipt(r),r.error||(receipt(r)==="confirmed"?"已确认":"未提供完整设备回读")));
      draw.update(rows.sort((a,b)=>b.time-a.time));
    }});
  };
})();
