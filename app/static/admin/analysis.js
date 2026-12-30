window.AdminPages.analysis=async ctx=>{
  const {get,root,esc}=ctx;
  const {facts,dt,jobs,patch,receipt}=window.AdminGrid;
  const load=read=>Promise.all([read("/api/automations/activity"),read("/api/timers/runs?limit=200")]);
  function view([activity,runs]){
  const date=t=>new Date(Date.parse(t)+8*3600000).toISOString().slice(0,10);
  const slice=Array.from({length:7},(_,i)=>{
    const day=date(new Date(Date.parse(activity.as_of)-(6-i)*86400000).toISOString());
    const counts=activity.days.find(x=>x.day===day)?.counts||{};
    const scheduled=runs.filter(r=>r.started_at&&date(r.started_at)===day);
    return {day,total:Object.values(counts).reduce((a,b)=>a+b,0),failed:counts.failed||0,
      finished:(counts.completed||0)+(counts.exited||0),timers:scheduled.length,confirmed:scheduled.filter(x=>receipt(x)==="confirmed").length};
  });
  const sum=k=>slice.reduce((n,x)=>n+x[k],0);
  const top=Math.max(1,...slice.map(x=>x.total));
  return `<section class="pc-stack">${facts(ctx,[["自动化执行",sum("total")],["正常结束",sum("finished")],["失败记录",sum("failed")],["已确认定时执行",sum("confirmed")]])}
    <div class="pc-box pc-stack"><div class="pc-toolbar"><h2>近七日执行分析</h2><span class="pc-muted">北京时间 · 截至 ${dt(activity.as_of)}</span><a class="pc-btn" href="/admin/executions">查看执行记录</a></div>
    <div class="pc-scroll"><table><thead><tr><th>日期</th><th>自动化执行</th><th>正常结束</th><th>失败</th><th>其他状态</th><th>定时执行</th><th>定时已确认</th></tr></thead>
    <tbody>${slice.reverse().map(r=>`<tr><td>${r.day}</td><td><div class="pc-toolbar"><progress max="${top}" value="${r.total}" aria-label="执行次数"></progress>${r.total}</div></td>
      <td>${r.finished}</td><td>${r.failed?ctx.badge(r.failed,"red"):"0"}</td><td>${r.total-r.finished-r.failed}</td><td>${r.timers}</td><td>${r.confirmed}</td></tr>`).join("")}</tbody></table></div>
    <p class="pc-muted">仅统计现存记录。正常结束包含完成和正常退出，不代表设备动作均已确认。定时已确认仅计有明确设备回读的完整执行，不含场景、跳过与等待节点。定时任务取最近 ${esc(runs.length)} 条记录（最多 200 条），超过上限时早期日期可能不完整。</p></div></section>`;
  }
  root.innerHTML=view(await load(get));
  jobs(ctx,["automation.*","workflow.*","schedule.*"]).watch(async(read,current)=>{
    const data=await load(read);
    if(current())patch(root,view(data));
  });
};
