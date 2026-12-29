(() => {
  const {grid,facts,status,dt,clean}=window.AdminGrid;
  const pages=window.AdminPages;
  pages.alerts=async ctx=>{
    const d=await ctx.get("/api/alerts"),e=ctx.esc;
    const rows=d.alerts.map(a=>({tag:a.severity==="error"?"异常":"预警",
      cells:[status(ctx,a.severity),e(a.device),e(clean(a.title)),e(clean(a.detail)),dt(d.checked_at)]}));
    grid(ctx,"当前告警",["等级","关联设备","告警内容","说明","本次检测"],rows,{
      filter:"等级",empty:"当前检测未返回活动告警",
      before:facts(ctx,[["本次告警",rows.length],["异常",rows.filter(x=>x.tag==="异常").length],
        ["告警推送",d.config?.enabled?"已启用":"未启用"],["最近推送",dt(d.config?.last_push_at)]]),
      actions:'<a class="pc-btn" href="/admin/notifications">通知设置</a>'});
  };
  pages.notifications=async ctx=>{
    const {root,get,send,esc:e,toast}=ctx;
    const url="/api/alerts/config",data=await get(url);
    const fields=[["ac_max_hours","空调连续运行（小时）",1,72,.1],["aupu_max_minutes","浴霸连续运行（分钟）",10,240],
      ["purifier_filter_min_pct","滤芯剩余阈值（%）",1,50],["cooldown_minutes","同类告警间隔（分钟）",5,1440]];
    const toggles=[["enabled","启用告警"],["notify_offline","空调离线通知"],["notify_recovery","恢复通知"]];
    root.innerHTML=`<form class="pc-stack"><div class="pc-split">
      <section class="pc-box pc-stack"><h2>飞书通知</h2>
      <p class="pc-muted">机器人：${data.webhook_configured?"已配置":"未配置"} · 签名：${data.secret_configured?"已配置":"未配置"}</p>
      ${[["webhook_url","机器人地址","clear_webhook"],["webhook_secret","签名密钥","clear_secret"]].map(([k,label,clear])=>`<label class="pc-field">${label}<input type="password" name="${k}" autocomplete="new-password" placeholder="留空保留原值"></label>
        <label><input type="checkbox" name="${clear}"> 清除原${label}</label>`).join("")}
      <p class="pc-muted">最近推送：${dt(data.last_push_at)} ${data.last_push_error?"· 上次推送失败":""}</p>
      <button type="button" class="pc-btn" id="testPush" ${data.webhook_configured?"":"disabled"}>发送测试通知</button></section>
      <section class="pc-box pc-stack"><h2>检测策略</h2>
      <div class="pc-toolbar">${toggles.map(([k,l])=>`<label><input type="checkbox" name="${k}" ${data[k]?"checked":""}> ${l}</label>`).join("")}</div>
      ${fields.map(([k,l,min,max,step=1])=>`<label class="pc-field">${l}<input type="number" name="${k}" min="${min}" max="${max}" step="${step}" required value="${e(data[k])}"></label>`).join("")}
      <button class="pc-btn primary" type="submit">保存设置</button></section></div></form>`;
    root.querySelector("form").onsubmit=async ev=>{
      ev.preventDefault();
      const f=ev.target.elements,payload={};
      for(const [k] of [...toggles,["clear_webhook"],["clear_secret"]])payload[k]=f[k].checked;
      for(const [k] of fields)payload[k]=Number(f[k].value);
      for(const k of ["webhook_url","webhook_secret"])if(f[k].value)payload[k]=f[k].value;
      if(payload.clear_webhook&&payload.webhook_url||payload.clear_secret&&payload.webhook_secret)return toast("请勿同时填写并清除同一项",true);
      if(!await ctx.confirm("将保存全屋告警与推送配置，是否继续？"))return;
      try{await send(url,payload,"PUT");toast("配置已保存");ctx.refresh()}catch{toast("保存失败，请检查配置",true)}
    };
    root.querySelector("#testPush").onclick=async()=>{
      if(!await ctx.confirm("向已保存的飞书机器人发送一条测试消息？"))return;
      try{
        const res=await send("/api/alerts/test");
        toast(res.sent?"消息已发送":"发送未确认",!res.sent);
      }catch{toast("测试未成功",true)}
    };
  };
  pages.system=async ctx=>{
    const start=performance.now();
    const d=await ctx.get("/api/system/diagnostics");
    const elapsed=Math.round(performance.now()-start);
    const {esc:e,badge}=ctx, r=d.runtime||{},s=d.schedulers||{},t=s.timers_v2||{};
    const list=(title,values)=>`<section class="pc-box"><h2>${title}</h2><dl class="pc-info">${values.map(([k,v])=>`<div><dt>${e(k)}</dt><dd>${e(v??"—")}</dd></div>`).join("")}</dl></section>`;
    ctx.root.innerHTML=`<div class="pc-stack">
      <div class="pc-toolbar"><span class="pc-push">${d.ok?badge("服务在线","green"):badge("需检查","red")}　SmartHome · v${e(d.version)}</span><a class="pc-btn" href="/admin/diagnostics">设备诊断</a></div>
      ${facts(ctx,[["运行时长",Math.floor(d.uptime_seconds/3600)+" 时 "+Math.floor(d.uptime_seconds%3600/60)+" 分"],["进程内存",r.rss_mb==null?"—":r.rss_mb+" MiB"],["文件描述符",r.fd_count],["诊断接口耗时",elapsed+" ms"]])}
      <div class="pc-split">
      ${list("任务调度",[["定时中心",t.scheduler_running===true?"运行中":t.scheduler_running===false?"未运行":"—"],["启用任务",t.enabled_count],["今日待执行",t.today_pending_count],["启用规则",s.automation_enabled],["旧版计划",s.legacy_schedules]])}
      ${list("运行环境",[["进程 CPU · 启动至今单核均值",r.cpu_mean_pct==null?"—":r.cpu_mean_pct+"%"],["设备适配器",d.adapters?.count],["工作线程",r.thread_count],["异步任务",r.asyncio_task_count],["进程编号",r.pid],["空调在线",d.ac_registry?.online]])}
      ${list("业务读取 · 非完整性检查",[["定时中心摘要",typeof t.total_count==="number"?"读取正常":"未取得"],["规则库计数",typeof s.automation_rules==="number"?"读取正常":"未取得"]])}
      ${list("数据库文件 · 容量",(d.databases||[]).map(x=>[x.name,x.size_kb+" KiB"]))}
      ${list("已注册适配器",(d.adapters?.items||[]).map(x=>[x.brand||"设备适配器",x.display_name||"已注册"]))}
      </div></div>`;
  };
  pages.diagnostics=async ctx=>{
    const [devices,samples]=await Promise.all([ctx.catalog(),ctx.get("/api/system/connectivity")]);
    const {esc:e}=ctx;
    grid(ctx,"连接与能力检查",["设备","房间","缓存状态","登记属性","已验证写属性","查看"],devices.map(d=>{
      const v=samples[d.device_id],label=v===true?"在线":v===false?"离线":"未知";
      return {tag:label,cells:[e(d.name),e(d.room),ctx.badge(label,v===true?"green":v===false?"red":"gray"),
        d.properties.length,d.properties.filter(p=>p.writable&&p.verification_status==="verified").length,
        `<a href="/admin/devices/${encodeURIComponent(d.device_id)}">设备详情</a>`]};
    }),{before:'<p class="pc-muted">使用现有连接缓存。未知可能表示未采集、未配置或样本过期，不等同于离线。</p>'});
  };
  pages.operations=async ctx=>{
    const f=ctx.query.get("device"),q=f?"&device_id="+encodeURIComponent(f):"";
    const [logs,runs,devices]=await Promise.all([ctx.get("/api/automations/logs/list?limit=300"+q),ctx.get("/api/timers/runs?limit=200"+q),ctx.catalog()]);
    const names=new Map(devices.map(d=>[d.device_id,d.name]));
    const rows=[];
    const add=(tag,time,device,name,key,message)=>{
      rows.push({time:Date.parse(time),tag,cells:[dt(time),tag,ctx.esc(names.get(device)||"—"),ctx.esc(name),status(ctx,key),ctx.esc(clean(message))]});
    };
    for(const l of logs)add("自动化",l.created_at,l.device_id,l.automation_name,l.status,l.summary);
    for(const r of runs)add("定时任务",r.started_at,r.device_id,r.timer_name,r.status,r.error||(r.confirmed?"已确认":"未提供设备回读"));
    grid(ctx,"操作记录",["时间","来源","设备","关联任务","状态","摘要"],rows.sort((a,b)=>b.time-a.time),{
      filter:"来源",before:'<div class="pc-muted">自动化日志与定时任务执行记录，不包含未公开的人工操作。</div>',
      actions:f?`<a class="pc-btn" href="/admin/operations">取消筛选 · ${ctx.esc(names.get(f))}</a>`:""});
  };
})();
