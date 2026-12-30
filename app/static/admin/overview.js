// A single, route-scoped view. No device probes or independent polling timers.
window.mountAdminOverview = async ctx => {
  "use strict";
  const {root,icon}=ctx, $=sel=>root.querySelector(sel);
  const num=v=>Number.isFinite(v)?v.toLocaleString("zh-CN"):"—";
  const sum=values=>values.reduce((a,b)=>a+b,0);
  const text=(node,value)=>{if(node.textContent!==String(value))node.textContent=value};
  const localTime=t=>new Date(Date.parse(t)+8*3600000).toISOString().slice(0,19).replace("T"," ");
  const tabs=(id,labels)=>`<div id="${id}" class="pc-tabs">${labels.map((l,i)=>
    `<button aria-pressed="${i===0}">${l}</button>`).join("")}</div>`;
  function bind(id,draw){
    const buttons=$(id).querySelectorAll("button");
    buttons.forEach((b,i)=>b.onclick=()=>{
      buttons.forEach(x=>x.setAttribute("aria-pressed",String(x===b)));
      draw(i);
    });
  }
  const cards=[
    ["设备总数","device","blue","平台登记设备，包含未取得状态的设备"],
    ["在线设备","signal","green","平台最近的缓存状态，不主动探测"],
    ["离线设备","offline","red","平台判定离线，不代表已关机"],
    ["状态未知","unknown","gray","没有足够的连接状态信息"],
    ["启用的规则","flow","purple","自动化规则总数"],
    ["今日待执行","clock","amber","仅统计定时中心 V2，不含旧版计划"],
  ];
  const fields=["应用版本","运行时长","进程内存","文件描述符","设备适配器"];
  const categories=[
    ["厨卫电器",["hood","oven","purifier","water_heater"]],
    ["环境调节",["ac","bath_heater"]],
    ["影音安防",["tv","camera"]],
    ["居家生活",["scale","vacuum","drying_rack"]],
    ["照明电源",["light","plug"]],
  ];
  const slots=Array.from({length:24},(_,i)=>i);
  root.className="pc-overview";
  root.innerHTML=`<section class="pc-stats">${cards.map(([label,key,color,hint])=>
    `<article class="pc-stat" title="${hint}"><div>${label}<strong>—</strong></div><i class="${color}">${icon(key)}</i></article>`).join("")}</section>
    <section class="pc-panels">
      <article><div class="pc-head"><h2>自动化执行趋势</h2>${tabs("period",["近 24 小时","近 7 天"])}</div>
        <div id="trend">
          <div class="pc-empty">正在读取执行趋势…</div>
          <div class="pc-count" hidden><i></i>执行次数 <b></b></div>
          <div class="pc-plot" hidden>
            ${[0,1,2,3,4].map(i=>`<div class="pc-gridline" style="top:${i*25}%"><span></span></div>`).join("")}
            <svg viewBox="0 0 800 160" preserveAspectRatio="none" aria-hidden="true">
              <defs><linearGradient id="area" x2="0" y2="1">
                <stop stop-color="#4285ff" stop-opacity=".25"/><stop offset="1" stop-color="#4285ff" stop-opacity=".035"/>
              </linearGradient></defs>
              <path stroke="none" fill="url(#area)"/>
              <path stroke="#3276f6" stroke-width="2.6" vector-effect="non-scaling-stroke"/>
            </svg>
            ${slots.map(()=>'<div class="pc-point"><span role="img"></span></div><span class="pc-tick"></span>').join("")}
          </div>
        </div></article>
      <article><div class="pc-head"><h2>设备分布</h2>${tabs("group",["分类","房间"])}</div>
        <div id="split">
          <div class="pc-empty">正在读取设备目录…</div>
          <div class="pc-donut" hidden><div><strong></strong>目录设备</div></div>
          <div class="pc-legend" hidden></div>
        </div></article>
      <article class="pc-records">
        <div class="pc-head"><h2>最近自动化执行</h2>
          <span class="pc-rate" hidden title="近 7 个自然日，已完成与已退出占两者和失败记录总数的比例，不含等待等状态">近 7 天正常结束率 <b></b></span>
          <a href="/admin/rules">管理规则${icon("right")}</a></div>
        <div class="pc-empty">正在读取执行记录…</div>
        <div class="pc-table" hidden><table><thead><tr><th>规则名称</th><th>开始时间（北京时间）</th><th>执行耗时</th><th>执行状态</th></tr></thead>
          <tbody></tbody></table></div></article>
      <article class="pc-service">
        <div class="pc-head"><h2>系统状态</h2>
          <a href="/admin/alerts" id="activeAlerts">告警 —</a><span class="pc-badge gray">等待采样</span></div>
        <dl class="pc-info">${fields.map(k=>`<div><dt>${k}</dt><dd>—</dd></div>`).join("")}</dl></article>
    </section>`;

  let daily=false,room=false,data=null,devices=null;
  function metrics(d,alerts,samples){
    const s=d.schedulers||{},t=d.uptime_seconds;
    let p=d.platform||{};
    if(devices&&samples){
      const online=devices.map(row=>samples[row.device_id])
        .map(x=>["reported","cached"].includes(x?.quality)?x.online:null);
      const yes=online.filter(v=>v===true).length,no=online.filter(v=>v===false).length;
      p={device_count:devices.length,online_count:yes,offline_count:no,unknown_count:devices.length-yes-no};
    }
    const values=[p.device_count,p.online_count,p.offline_count,p.unknown_count,s.automation_enabled,s.timers_v2?.today_pending_count];
    root.querySelectorAll(".pc-stat strong").forEach((node,i)=>text(node,num(values[i])));
    $(".pc-stats").children[4].title="自动化规则总数："+num(s.automation_rules);
    const info=[d.version?"v"+d.version:"—",
      Number.isFinite(t)?`${Math.floor(t/3600)} 小时 ${Math.floor(t/60)%60} 分钟`:"—",
      Number.isFinite(d.runtime?.rss_mb)?num(d.runtime.rss_mb)+" MiB":"—",
      num(d.runtime?.fd_count),num(d.adapters?.count)];
    root.querySelectorAll(".pc-service dd").forEach((node,i)=>text(node,info[i]));
    const service=$(".pc-service .pc-badge");
    text(service,d.ok?"服务在线":"状态待核实");
    service.className="pc-badge "+(d.ok?"green":"amber");
    const count=alerts?.count;
    text($("#activeAlerts"),"告警 "+num(count));
    $("#activeAlerts").classList.toggle("pc-alert-active",count>0);
    $("#activeAlerts").classList.toggle("pc-alert-error",!!alerts?.alerts?.some(a=>a.severity==="error"));
    $("#activeAlerts").title=alerts?.checked_at?"最近检测："+window.AdminGrid.dt(alerts.checked_at):"尚未完成监测";
  }
  function distribution(){
    const legend=$(".pc-legend"),ring=$(".pc-donut"),empty=$("#split .pc-empty");
    const total=devices?.length||0;
    legend.hidden=ring.hidden=!total;
    empty.hidden=!!total;
    if(!total)return text(empty,devices?"暂无可分类的设备":"暂时无法读取设备目录");
    const counts=new Map();
    for(const d of devices){
      const key=room?(d.room||"未分配"):(d.category||categories.find(([,types])=>types.includes(d.device_type))?.[0]||"其他");
      counts.set(key,(counts.get(key)||0)+1);
    }
    const groups=[...counts].sort((a,b)=>b[1]-a[1]);
    const colors=["#397af5","#20b4a3","#8d76e9","#ffb451","#70b8fc","#99a5ba"];
    let end=0;
    text(ring.querySelector("strong"),num(total));
    while(legend.childElementCount>groups.length)legend.lastElementChild.remove();
    const segments=groups.map(([label,n],i)=>{
      const start=end;end+=360*n/total;
      const color=colors[i%colors.length];
      if(!legend.children[i])legend.insertAdjacentHTML("beforeend",'<div><i></i><span></span><b></b></div>');
      const [dot,name,value]=legend.children[i].children;
      dot.style.background=color;
      text(name,label);name.title=label;text(value,num(n));
      const gap=Math.min(.9,(end-start)/3);
      return `${color} ${start}deg ${end-gap}deg, white ${end-gap}deg ${end}deg`;
    });
    ring.style.background=`conic-gradient(${segments})`;
  }

  const points=root.querySelectorAll(".pc-point"),ticks=root.querySelectorAll(".pc-tick");
  function chart(){
    const end=Date.parse(data?.as_of),len=daily?7:24;
    const counts=daily?Object.fromEntries((data?.days||[]).map(d=>[d.day,sum(Object.values(d.counts))])):data?.hours;
    const samples=Number.isFinite(end)&&counts?Array.from({length:len},(_,i)=>{
      const time=localTime(new Date(end-(len-1-i)*(daily?24:1)*3600000).toISOString());
      const key=time.slice(0,daily?10:13),n=counts[key]||0;
      return {n,label:daily?key.slice(5).replace("-","/"):key.slice(11)+":00",title:key+(daily?"":":00")+" · "+n+" 次"};
    }):[];
    const total=sum(samples.map(s=>s.n)),empty=$("#trend .pc-empty");
    empty.hidden=!!total;
    $(".pc-count").hidden=$(".pc-plot").hidden=!total;
    if(!total)return text(empty,samples.length?"本时段暂无执行记录":"暂时无法读取执行趋势");
    const max=Math.ceil(Math.max(...samples.map(x=>x.n))/4)*4;
    text($(".pc-count b"),num(total));
    root.querySelectorAll(".pc-gridline span").forEach((node,i)=>text(node,max-i*max/4));
    let path="",u=0,v=0;
    for(const i of slots){
      const point=points[i],tick=ticks[i];
      point.hidden=i>=len;
      tick.hidden=i>=len||!(daily||i%4===0||i===23);
      if(point.hidden)continue;
      const {n,label,title}=samples[i],x=i*800/(len-1),y=160-n*160/max,mid=(x+u)/2;
      path+=i?` C${mid} ${v} ${mid} ${y} ${x} ${y}`:`M${x} ${y}`;
      u=x;v=y;
      point.style.left=tick.style.left=(x/8)+"%";point.style.top=(y/1.6)+"%";
      const span=point.firstElementChild;
      span.classList.toggle("has-data",n>0);span.title=title;span.setAttribute("aria-label",title);
      if(!tick.hidden)text(tick,label);
    }
    const [area,line]=root.querySelectorAll(".pc-plot path");
    area.setAttribute("d",path+" V160 H0Z");line.setAttribute("d",path);
  }

  function records(){
    const counts=(data?.days||[]).map(x=>x.counts);
    const count=key=>sum(counts.map(x=>x[key]||0));
    const failed=count("failed"),finished=count("completed")+count("exited")+failed;
    $(".pc-rate").hidden=!finished;
    if(finished)text($(".pc-rate b"),num(Math.round(1000*(finished-failed)/finished)/10)+"%");
    const recent=data?.recent||[],empty=$(".pc-records .pc-empty"),table=$(".pc-table");
    empty.hidden=!!recent.length;table.hidden=!recent.length;
    if(!recent.length)return text(empty,data?"暂无执行记录":"暂时无法读取执行记录");
    const tbody=table.querySelector("tbody");
    while(tbody.rows.length>recent.length)tbody.deleteRow(-1);
    recent.forEach((r,i)=>{
      if(!tbody.rows[i])tbody.insertAdjacentHTML("beforeend","<tr><td><span></span></td><td></td><td></td><td></td></tr>");
      const [name,time,duration,state]=tbody.rows[i].cells;
      text(name.firstElementChild,r.name);name.firstElementChild.title=r.name;
      text(time,Number.isFinite(Date.parse(r.started_at))?localTime(r.started_at).slice(5):"—");
      text(duration,Number.isFinite(r.duration_ms)?num(r.duration_ms)+" ms":"—");
      if(state.dataset.status!==r.status||!state.hasChildNodes()){
        state.dataset.status=r.status||"";
        state.innerHTML=window.AdminGrid.status(ctx,r.status);
      }
    });
  }
  bind("#period",i=>{daily=!!i;chart()});
  bind("#group",i=>{room=!!i;distribution()});
  let catalogAt=0,latest=0;
  ctx.live?.watch({seconds:30,events:["device.*","resource.*","automation.*","schedule.*","workflow.*","alert.*","system.*","notification.*"],
    run:async({events=[],signal,snapshot,initial})=>{
      if(!ctx.current()||signal?.aborted)return;
      const id=++latest;
      metrics(snapshot.system||{},snapshot.alerts,snapshot.devices);
      const next=snapshot.overview?.activity||null;
      if(!data||JSON.stringify(next)!==JSON.stringify(data)){
        data=next;chart();records();
      }
      const changed=events.some(e=>/^(resource\.|device\.(?:added|deleted|created|removed|renamed|updated|registered|discovered))/.test(e.event_type||e.type||e.kind||e));
      if(!initial&&devices&&!changed&&events.length&&Date.now()-catalogAt<30000)return;
      const catalog=await ctx.catalog({refresh:!!devices||changed,signal});
      if(!ctx.current()||signal?.aborted||id!==latest)return;
      devices=Array.from(new Map(catalog.filter(d=>d.device_id!=="ezviz"&&d.verification_status!=="unverified"&&
        (d.device_id!=="tmall"||d.verification_status)).map(d=>[d.device_id,d])).values());
      catalogAt=Date.now();distribution();metrics(snapshot.system||{},snapshot.alerts,snapshot.devices);
    }});
};
