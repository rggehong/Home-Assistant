// Read-only desktop projections. Never poll a device or execute an action here.
window.mountAdminOverview = ui => {
  "use strict";
  const {el,icon,esc,panel,request} = ui;
  const num = v => Number.isFinite(v) ? v.toLocaleString("zh-CN") : "—";
  const sum = values => values.reduce((a,b)=>a+b,0);
  const empty = label => `<div class="pc-empty">${label}</div>`;
  const head = (title,tools="") => `<div class="pc-head"><h2>${title}</h2>${tools}</div>`;
  const tabs = (id,labels) => `<div id="${id}" class="pc-tabs">${labels.map((l,i)=>
    `<button aria-pressed="${i===0}">${l}</button>`).join("")}</div>`;
  function bind(id,draw){
    const buttons=el(id).querySelectorAll("button");
    buttons.forEach((b,i)=>b.onclick=()=>{
      buttons.forEach(x=>x.setAttribute("aria-pressed",String(x===b)));
      draw(i);
    });
    draw(0);
  }
  function metrics(d){
    const p=d.platform||{}, s=d.schedulers||{};
    const cards=[
      ["设备总数",p.device_count,"device","blue","平台登记设备，包含未取得状态的设备"],
      ["在线设备",p.online_count,"signal","green","平台最近的缓存状态，不主动探测"],
      ["离线设备",p.offline_count,"offline","red","平台判定离线，不代表已关机"],
      ["状态未知",p.unknown_count,"unknown","gray","没有足够的连接状态信息"],
      ["启用的规则",s.automation_enabled,"flow","purple","自动化规则总数："+num(s.automation_rules)],
      ["今日待执行",s.timers_v2?.today_pending_count,"clock","amber","仅统计定时中心 V2，不含旧版计划"],
    ];
    return cards.map(([label,value,key,color,hint])=>`<article class="pc-stat" title="${hint}">
      <div>${label}<strong>${num(value)}</strong></div><i class="${color}">${icon(key)}</i>
    </article>`).join("");
  }
  const categories=[
    ["厨卫电器",["hood","oven","purifier","water_heater"]],
    ["环境调节",["ac","bath_heater"]],
    ["影音安防",["tv","camera"]],
    ["居家生活",["scale","vacuum","drying_rack"]],
    ["照明电源",["light","plug"]],
  ];
  function target(d){
    switch(d.device_type){
      case "ac":case "tv":return "/desktop#climate";
      case "camera":return "/desktop#video";
      case "bath_heater":case "hood":case "oven":case "purifier":case "water_heater":return "/desktop#kitchen";
      case "scale":return "/h5?view=xiaomi-scale";
      default:return "/desktop#living";
    }
  }
  function distribution(devices,room){
    if(!devices.length)return empty("暂无可分类的设备");
    const counts=new Map();
    for(const d of devices){
      const key=room?(d.room||"未分配"):(categories.find(([,types])=>types.includes(d.device_type))?.[0]||"其他");
      counts.set(key,(counts.get(key)||0)+1);
    }
    const groups=[...counts].sort((a,b)=>b[1]-a[1]);
    const colors=["#397af5","#20b4a3","#8d76e9","#ffb451","#70b8fc","#99a5ba"];
    let end=0;
    const segments=groups.map(([,n],i)=>{
      const start=end;end+=360*n/devices.length;
      return `${colors[i%6]} ${start}deg ${end-.9}deg, white ${end-.9}deg ${end}deg`;
    });
    return `<div class="pc-donut" style="background:conic-gradient(${segments})">
      <div><strong>${devices.length}</strong>目录设备</div></div>
      <div class="pc-legend">${groups.map(([label,n],i)=>`<div><i style="background:${colors[i%6]}"></i>
      <span title="${esc(label)}">${esc(label)}</span><b>${n}</b></div>`).join("")}</div>`;
  }
  const localTime = t => new Date(Date.parse(t)+8*3600000).toISOString().slice(0,19).replace("T"," ");
  function chart(data,daily){
    if(!data)return empty("暂时无法读取执行趋势");
    const end=Date.parse(data.as_of), len=daily?7:24;
    const counts=Object.fromEntries(data.days.map(d=>[d.day,sum(Object.values(d.counts))]));
    const slots=Array.from({length:len},(_,i)=>{
      const time=localTime(new Date(end-(len-1-i)*(daily?24:1)*3600000).toISOString());
      const key=time.slice(0,daily?10:13);
      const n=(daily?counts:data.hours)[key]||0;
      return {n,label:daily?key.slice(5).replace("-","/"):key.slice(11)+":00",title:key+(daily?"":":00")+" · "+n+" 次"};
    });
    const total=sum(slots.map(x=>x.n));
    if(!total)return empty("本时段暂无执行记录");
    const max=Math.ceil(Math.max(...slots.map(x=>x.n))/4)*4;
    const pts=slots.map(({n},i)=>[i*800/(len-1),160-n*160/max]);
    let path=`M${pts[0]}`;
    for(let i=1;i<len;i++){
      const [x,y]=pts[i], [u,v]=pts[i-1], mid=(x+u)/2;
      path+=` C${mid} ${v} ${mid} ${y} ${x} ${y}`;
    }
    return `<div class="pc-count"><i></i>执行次数 <b>${num(total)}</b></div>
      <div class="pc-plot">
      ${[0,1,2,3,4].map(i=>`<div class="pc-gridline" style="top:${i*25}%"><span>${max-i*max/4}</span></div>`).join("")}
      <svg viewBox="0 0 800 160" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id="area" x2="0" y2="1">
          <stop stop-color="#4285ff" stop-opacity=".25"/><stop offset="1" stop-color="#4285ff" stop-opacity=".035"/>
        </linearGradient></defs>
        <path d="${path} V160 H0Z" stroke="none" fill="url(#area)"/>
        <path d="${path}" stroke="#3276f6" stroke-width="2.6" vector-effect="non-scaling-stroke"/>
      </svg>
      ${slots.map(({label,title,n},i)=>`<div class="pc-point" style="left:${pts[i][0]/8}%;top:${pts[i][1]/1.6}%">
        <span class="${n?"has-data":""}" title="${title}" aria-label="${title}" role="img"></span></div>
        ${daily||i%4===0||i===23?`<span class="pc-tick" style="left:${pts[i][0]/8}%">${label}</span>`:""}`).join("")}
      </div>`;
  }
  const badge=(text,tone="")=>`<span class="pc-badge ${tone}">${esc(text)}</span>`;
  function result(status){
    switch(status){
      case "completed":return badge("已完成","green");
      case "exited":return badge("已退出","blue");
      case "failed":return badge("执行失败","red");
      case "running":return badge("执行中","blue");
      case "waiting_delay":return badge("等待延时","amber");
      case "cancelled":return badge("已取消");
      default:return badge(status||"未知");
    }
  }
  function records(data){
    if(!data)return empty("暂时无法读取执行记录");
    if(!data.recent.length)return empty("暂无执行记录");
    return `<div class="pc-table"><table><thead><tr><th>规则名称</th><th>开始时间（北京时间）</th><th>执行耗时</th><th>执行状态</th></tr></thead>
      <tbody>${data.recent.map(r=>`<tr><td><span title="${esc(r.name)}">${esc(r.name)}</span></td>
      <td>${Number.isFinite(Date.parse(r.started_at))?localTime(r.started_at).slice(5):"—"}</td>
      <td>${Number.isFinite(r.duration_ms)?num(r.duration_ms)+" ms":"—"}</td>
      <td>${result(r.status)}</td></tr>`).join("")}</tbody></table></div>`;
  }
  function system(d,full=false){
    const t=d.uptime_seconds;
    const rows=[
      ["应用版本",d.version?"v"+d.version:"—"],
      ["运行时长",Number.isFinite(t)?`${Math.floor(t/3600)} 小时 ${Math.floor(t/60)%60} 分钟`:"—"],
      ["进程内存",Number.isFinite(d.runtime?.rss_mb)?num(d.runtime.rss_mb)+" MiB":"—"],
      ["文件描述符",num(d.runtime?.fd_count)],
      ["设备适配器",num(d.adapters?.count)],
    ];
    if(full)rows.push(["旧版计划",num(d.schedulers?.legacy_schedules)],["定时中心 V2",num(d.schedulers?.timers_v2?.total_count)]);
    return `<dl class="pc-info">${rows.map(([k,v])=>`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
  }
  ui.render=async(d,current)=>{
    const [caps,data]=await Promise.all(["/api/capabilities","/api/automations/activity"].map(path=>request(path).catch(()=>null)));
    if(!current())return;
    const devices=(caps?.devices||[]).filter(x=>x.device_id!=="ezviz" && x.verification_status!=="unverified");
    ui.devices=devices.map(x=>[[x.room,x.name].filter(Boolean).join(" · ")+(x.device_type==="scale"?"（手机版）":""),target(x)]);
    ui.status=()=>panel("系统状态",system(d,true));
    const counts=data?.days.map(x=>x.counts)||[];
    const count=key=>sum(counts.map(x=>x[key]||0));
    const finished=count("completed")+count("exited")+count("failed");
    const rate=finished?`<span class="pc-rate" title="近 7 个自然日，已完成与已退出占两者和失败记录总数的比例，不含等待等状态">近 7 天正常结束率 <b>${num(Math.round(1000*(finished-count("failed"))/finished)/10)}%</b></span>`:"";
    el("#workspace").innerHTML=`<section class="pc-stats">${metrics(d)}</section>
      <section class="pc-panels">
        <article>${head("自动化执行趋势",tabs("period",["近 24 小时","近 7 天"]))}<div id="trend"></div></article>
        <article>${head("设备分布",tabs("group",["分类","房间"]))}<div id="split"></div></article>
        <article class="pc-records">${head("最近自动化执行",rate+`<a href="/desktop#automations">管理规则${icon("right")}</a>`)}${records(data)}</article>
        <article class="pc-service">${head("系统状态",d.ok===true?badge("服务在线","green"):badge("状态待核实","amber"))}${system(d)}</article>
      </section>`;
    bind("#period",i=>el("#trend").innerHTML=chart(data,i));
    bind("#group",i=>el("#split").innerHTML=caps?distribution(devices,i):empty("暂时无法读取设备目录"));
  };
};
