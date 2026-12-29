(() => {
  "use strict";
  const meta={
    ac:["空调","格力","本地网络"],bath_heater:["浴霸","奥普","本地网络"],
    water_heater:["燃气热水器","史密斯","华为智慧生活"],purifier:["净水机","史密斯","厂商云"],
    hood:["油烟机","史密斯","厂商云"],oven:["蒸烤箱","史密斯","厂商云"],
    tv:["电视","索尼","本地网络"],light:["照明","欧普","本地网络"],plug:["插座","米家","本地网络"],
    vacuum:["扫地机","追觅","厂商云"],drying_rack:["晾衣机","好太太","厂商云"],
    scale:["体脂秤","小米","蓝牙"],camera:["摄像机","萤石","本地与云端"],tmall:["语音助手","天猫精灵","技能桥接"]
  };
  function enrich(d){
    const [type,brand,via]=d.device_id==="ais-light"?["照明","未识别","蓝牙"]:meta[d.device_type]||["其他","未识别","未知"];
    return {...d,type:d.category||type,brand:d.meta?.brand||brand,via,room:d.room||"未分配",url:"/admin/devices/"+encodeURIComponent(d.device_id)};
  }
  const val=(x,unit="")=>x!=null?String(x)+unit:"—";
  const date=t=>t&&Number.isFinite(Date.parse(t))?new Date(t).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai"}):"—";
  function state(d,s={}){
    const power=d.device_type==="plug"?s.on:s.power;
    const fault=String(s.error||s.error_code||"");
    const online=s.configured===false?"未配置":s.auth_required||/401|403|授权|登录|凭证|token/i.test(fault)?"授权异常":
      s.stale?"状态过期":fault?"通信异常":s.online===true?"在线":s.online===false?"离线":"未知";
    let run=power===true?"已开启":power===false?(d.device_type==="tv"?"待机":"已关闭"):"—";
    let metric="";
    switch(d.device_type){
      case "ac":metric="设定 "+val(s.target_temperature,"℃")+" · 室温 "+val(s.current_temperature,"℃");break;
      case "bath_heater":run=["待机","弱暖风","强暖风","吹风","换气","干燥","杀菌除臭"][s.mode]||"—";break;
      case "plug":metric=val(s.electric_power," W");break;
      case "light":metric=val(s.brightness,"%");break;
      case "tv":metric=s.volume!=null?"音量 "+s.volume:"";break;
      case "water_heater":run=s.burning===true?"燃烧中":s.preheat===true?"零冷水":run;break;
      case "purifier":{
        const t=purifierTelemetry(s);
        run=t.powerText;metric=t.heatText;break;
      }
      case "camera":run=s.privacy_mask===true?"隐私遮蔽":s.defence===true?"已布防":"—";break;
      case "vacuum":metric=val(s.battery,"%");break;
    }
    return {online,run:online==="在线"?run:"—",metric:online==="在线"?metric||"—":"—",seen:date(s.reported_at||s.updated_at||s.last_seen||s.checked_at||s.last_scan_at)};
  }
  async function list(ctx,devices){
    const {root,esc,icon,badge,query}=ctx;
    const filters={type:"类型",brand:"品牌",room:"房间",online:"连接状态",run:"运行状态",via:"接入方式"};
    const props={name:"设备名称",type:"类型",brand:"品牌",room:"房间",via:"接入方式",online:"连接状态",run:"运行状态",metric:"关键参数",seen:"状态时间"};
    const optional=Object.keys(props).filter(k=>k!=="name");
    const prefKey="pc.directory."+ctx.profile;
    let pref={};
    try{pref=JSON.parse(localStorage.getItem(prefKey))||{}}catch{}
    let hidden=Array.isArray(pref.hidden)?pref.hidden.filter(k=>optional.includes(k)):["via","seen"];
    let dense=!!pref.dense,sort=Object.hasOwn(props,pref.sort)?pref.sort:"",desc=!!pref.desc;
    const save=()=>{try{localStorage.setItem(prefKey,JSON.stringify({hidden,dense,tiles,sort,desc}))}catch{}};
    const [ac,online]=await Promise.all([devices.some(d=>d.device_type==="ac")?ctx.get("/api/devices?refresh=false").catch(()=>[]):[],ctx.get("/api/system/connectivity").catch(()=>({}))]);
    if(!ctx.current())return;
    const samples=Object.fromEntries((Array.isArray(ac)?ac:[]).map(a=>["ac:"+a.id,a]));
    const rows=devices.map(d=>({...d,...state(d,samples[d.device_id]||{online:online[d.device_id]})}));
    const options=k=>[...new Set(rows.map(d=>d[k]))].map(x=>`<option ${query.get(k)===x?"selected":""}>${esc(x)}</option>`).join("");
    root.innerHTML=`<section class="pc-box">
      <div class="pc-toolbar"><h2>设备目录</h2><span class="pc-muted" id="total"></span>
        <button class="pc-btn" id="discover">发现空调</button>
        <button class="pc-btn" id="sync">${icon("refresh")}读取状态</button>
        <button class="pc-btn" id="columns">${icon("switch")}显示列</button>
        <button class="pc-btn" id="viewMode"></button><button class="pc-btn" id="density"></button>
        <button class="pc-btn" id="resetFilter">重置</button><button class="pc-btn" id="exportRows">导出 CSV</button></div>
      <div class="pc-filter"><input type="search" aria-label="搜索设备" placeholder="搜索设备名称" value="${esc(query.get("q"))}">
        ${Object.entries(filters).map(([k,v])=>`<select aria-label="${v}" name="${k}"><option value="">全部${v}</option>${options(k)}</select>`).join("")}</div>
      <div id="listing"></div><div id="pager" class="pc-pages"></div>
      <div class="pc-muted" id="syncNote">连接状态来自平台缓存。选择“读取状态”查询最新参数，未返回的数据以 — 表示。</div>
    </section>`;
    const $=s=>root.querySelector(s);
    let page=Number(query.get("page"))||1,tiles=query.has("view")?query.get("view")==="cards":!!pref.tiles;
    let result=[];
    $("#resetFilter").onclick=()=>{
      for(const el of root.querySelectorAll(".pc-filter input,.pc-filter select"))el.value="";
      sort="";desc=false;page=1;draw();
    };
    $("#density").onclick=()=>{dense=!dense;draw()};
    $("#exportRows").hidden=!ctx.can("data.export");
    $("#discover").hidden=!ctx.can("device.configure");
    $("#exportRows").onclick=async()=>{
      if(!ctx.can("data.export"))return;
      try{await ctx.logExport("devices")}catch{return ctx.toast("导出未获授权或审计不可用",true)}
      const keys=Object.keys(props).filter(k=>!hidden.includes(k));
      const csv=[keys.map(k=>props[k]),...result.map(r=>keys.map(k=>r[k]))].map(row=>row.map(x=>{
        let s=String(x??"").replaceAll('"','""');
        return '"'+(/^\s*[=+@-]/.test(s)?"'":"")+s+'"';
      }).join(",")).join("\r\n");
      const a=document.createElement("a");a.download="设备清单.csv";
      a.href=URL.createObjectURL(new Blob(["\ufeff",csv],{type:"text/csv;charset=utf-8"}));a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    };
    const label=d=>`<div class="pc-item"><i>${icon(d.device_type==="camera"?"camera":d.device_type==="light"?"signal":"device")}</i><strong>${esc(d.name)}</strong></div>`;
    const pill=d=>badge(d.online,d.online==="在线"?"green":d.online==="离线"?"red":"gray");
    function draw(){
      const search=$("input").value.trim().toLowerCase();
      const criteria=[...root.querySelectorAll("select")];
      const filtered=rows.filter(d=>d.name.toLowerCase().includes(search)&&criteria.every(e=>!e.value||d[e.name]===e.value));
      if(sort)filtered.sort((a,b)=>String(a[sort]??"").localeCompare(String(b[sort]??""),"zh-CN",{numeric:true})*(desc?-1:1));
      result=filtered;
      root.classList.toggle("pc-dense",dense);
      $("#density").textContent=dense?"标准行高":"紧凑行高";
      $("#exportRows").disabled=!result.length;
      save();
      const size=tiles?12:dense?20:10;
      const pages=Math.max(1,Math.ceil(filtered.length/size));page=Math.max(1,Math.min(page,pages));
      const slice=filtered.slice((page-1)*size,page*size);
      const cols=Object.keys(props).filter(k=>!hidden.includes(k));
      $("#total").textContent=`${filtered.length} 项 · 含接入服务`;
      $("#viewMode").innerHTML=tiles?"列表视图":icon("grid")+"卡片视图";
      const actions=d=>`<a href="${esc(d.url)}">详情与控制</a><button data-more="${rows.indexOf(d)}">关联</button>`;
      $("#listing").innerHTML=!slice.length?'<div class="pc-empty">没有匹配的设备</div>':tiles?
        `<div class="pc-tiles">${slice.map(d=>`<a class="pc-box" href="${esc(d.url)}">${label(d)}<div class="pc-toolbar">${pill(d)} ${esc(d.room)} · ${esc(d.run)}</div></a>`).join("")}</div>`:
        `<div class="pc-scroll"><table class="pc-list"><thead><tr>${cols.map(k=>`<th aria-sort="${sort===k?desc?"descending":"ascending":"none"}"><button data-sort="${k}">${props[k]}${sort===k?desc?" ↓":" ↑":""}</button></th>`).join("")}<th>操作</th></tr></thead><tbody>
        ${slice.map(d=>`<tr>${cols.map(k=>`<td>${k==="name"?label(d):k==="online"?pill(d):esc(d[k])}</td>`).join("")}<td>${actions(d)}</td></tr>`).join("")}</tbody></table></div>`;
      $("#pager").innerHTML=`<span class="pc-muted">共 ${filtered.length} 项</span><button class="pc-btn" ${page===1?"disabled":""}>上一页</button>${page} / ${pages}<button class="pc-btn" ${page===pages?"disabled":""}>下一页</button>`;
      $("#pager button").onclick=()=>{page--;draw()};
      $("#pager button:last-child").onclick=()=>{page++;draw()};
      const q=new URLSearchParams();
      for(const c of criteria)if(c.value)q.set(c.name,c.value);
      if(page>1)q.set("page",page);if(search)q.set("q",search);if(tiles)q.set("view","cards");
      if(ctx.current())history.replaceState(history.state,"","/admin/devices"+(q.size?"?"+q:""));
    }
    $(".pc-filter").oninput=()=>{page=1;draw()};
    $("#viewMode").onclick=()=>{tiles=!tiles;page=1;draw()};
    $("#columns").onclick=()=>{
      const form=ctx.panel("显示列",`<div class="pc-stack">${optional.map(k=>`<label><input type="checkbox" value="${k}" ${hidden.includes(k)?"":"checked"}> ${props[k]}</label>`).join("")}</div>`);
      form.onchange=()=>{
        hidden=[...form.querySelectorAll(":not(:checked)[type=checkbox]")].map(x=>x.value);
        if(hidden.includes(sort))sort="";
        draw();
      };
    };
    $("#listing").onclick=e=>{
      const col=e.target.closest("[data-sort]")?.dataset.sort;
      if(col){desc=col===sort&&!desc;sort=col;page=1;draw();return}
      const b=e.target.closest("[data-more]");
      if(b)ctx.panel(rows[b.dataset.more].name,links(ctx,rows[b.dataset.more]));
    };
    $("#discover").onclick=async()=>{
      if(!await ctx.confirm("现在从家庭网络重新查找格力空调？不会更改运行设置。"))return;
      const btn=$("#discover");btn.disabled=true;
      try{
        const found=await ctx.send("/api/discover");
        ctx.toast(Array.isArray(found)?"本次发现 "+found.length+" 台空调":"已请求发现，请核对设备目录");
        ctx.refresh();
      }catch{ctx.toast("发现失败，请稍后重试",true)}
      finally{btn.disabled=false}
    };
    $("#sync").onclick=async()=>{
      const btn=$("#sync");btn.disabled=true;
      const paths=[...new Set(rows.map(d=>d.device_type==="ac"?"devices":d.device_type==="camera"?"ezviz":d.device_id))];
      let missed=0;
      async function worker(){
        while(ctx.current()&&paths.length){
          const key=paths.shift();
          try{
            const res=await ctx.get("/api/"+encodeURIComponent(key));
            const map=key==="devices"?res.map(x=>["ac:"+x.id,x]):key==="ezviz"?res.cameras.map(x=>["ezviz:"+x.id,x]):[[key,res]];
            for(const [id,x] of map){
              const d=rows.find(r=>r.device_id===id);
              if(d)Object.assign(d,state(d,x));
            }
          }catch(err){
            missed++;
            for(const d of rows.filter(r=>key===r.device_id||key==="ezviz"&&r.device_type==="camera"||key==="devices"&&r.device_type==="ac"))
              Object.assign(d,state(d,{error:err.status===403||err.status===401?"授权失败":"通信异常"}));
          }
        }
      }
      await Promise.all([worker(),worker(),worker()]);
      if(!ctx.current())return;
      btn.disabled=false;
      $("#syncNote").textContent=`查询结束 · ${new Date().toLocaleTimeString("zh-CN")} · ${missed} 个接口未更新，保留原缓存`;
      for(const key of ["online","run"]){
        const select=$('[name="'+key+'"]'),v=select.value;
        select.innerHTML='<option value="">全部'+filters[key]+'</option>'+options(key);
        select.value=rows.some(r=>r[key]===v)?v:"";
      }
      draw();
    };
    draw();
  }
  function links(ctx,d){
    const suffix="?device="+encodeURIComponent(d.device_id);
    return [...(d.meta?[["ledger","设备台账"]]:[]),["realtime","实时数据"],["history","历史数据"],["scenes","关联场景"],["rules","关联规则"],["schedules","关联定时"],["workflows","工作流"],["operations","操作记录"],["diagnostics","设备诊断"],
      ...(["water-heater","purifier","oven"].includes(d.device_id)?[["plans","专属计划"]]:[])]
      .filter(([k])=>ctx.permitted(k)).map(([k,v])=>`<a class="pc-btn" href="/admin/${k}${suffix}">${v}</a>`).join("");
  }
  const pages=window.AdminPages;
  pages.devices=async ctx=>{
    const devices=(await ctx.catalog()).map(enrich);
    if(!ctx.id)return list(ctx,devices);
    const d=devices.find(x=>x.device_id===ctx.id);
    if(!d)throw Error("设备不存在");
    const {root,esc}=ctx;
    root.innerHTML=`<div class="pc-stack"><div class="pc-box pc-toolbar"><h2>${esc(d.name)}</h2>
      <span class="pc-muted pc-push">${esc([d.brand,d.room,d.via].join(" · "))}</span>${links(ctx,d)}</div>
      <div class="pc-stack" id="controlHost"></div></div>`;
    const host=root.querySelector("#controlHost");
    if(d.meta?.enabled===false){
      host.innerHTML='<section class="pc-box">设备已停用，可在设备台账恢复。</section>';
      return;
    }
    if(d.device_type==="camera"){
      if(!ctx.permitted("video")){
        host.innerHTML='<section class="pc-box">该账号未获直播权限。</section>';
        return;
      }
      host.innerHTML=`<section class="pc-box pc-toolbar"><h2>摄像头控制</h2><a class="pc-btn primary" href="/admin/video?device=${encodeURIComponent(d.device_id)}">进入监控工作台</a></section>`;
      return;
    }
    await window.AdminControls({...ctx,root:host},d);
    if(!ctx.can("device.control")){
      for(const field of host.querySelectorAll("input,button,select,textarea"))field.disabled=true;
      host.insertAdjacentHTML("afterbegin",'<div class="pc-box">只读授权 · 不可下发设备指令</div>');
    }
    if(ctx.query.get("setup")==="1"){
      const setup=[...host.querySelectorAll("details.pc-control-box")].find(x=>x.querySelector("summary")?.textContent.includes("授权"));
      if(setup){setup.open=true;setup.scrollIntoView({block:"center"})}
    }
  };
  pages.categories=pages.rooms=async ctx=>{
    const {root,key,esc}=ctx, devices=(await ctx.catalog()).map(enrich),by=key==="rooms"?"room":"type";
    const groups=[...new Set(devices.map(d=>d[by]))];
    root.innerHTML=`<div class="pc-stack"><div class="pc-muted">${groups.length} 个${by==="room"?"房间标签":"设备分类"} · 依据已登记的设备能力归类</div>
    <div class="pc-tiles">${groups.map(k=>{
      const list=devices.filter(d=>d[by]===k);
      return `<section class="pc-box pc-stack"><div class="pc-toolbar"><h2>${esc(k)}</h2><a class="pc-link" href="/admin/devices?${by}=${encodeURIComponent(k)}">${list.length} 项 ›</a></div>
        ${list.map(d=>`<a class="pc-toolbar" href="${esc(d.url)}"><span class="pc-push">${esc(d.name)}</span>${ctx.icon("right")}</a>`).join("")}</section>`;
    }).join("")}</div></div>`;
  };
  pages.capabilities=async ctx=>{
    const {root,esc,badge}=ctx,devices=(await ctx.catalog()).map(enrich);
    root.innerHTML=`<section class="pc-box pc-stack"><div class="pc-toolbar"><h2>能力清单</h2>
      <select aria-label="设备">${devices.map((d,i)=>`<option value="${i}">${esc(d.name)}</option>`).join("")}</select></div><div class="pc-scroll"></div></section>`;
    const select=root.querySelector("select");
    const label=root.querySelector(".pc-scroll");
    const more=document.createElement("div");more.className="pc-stack";label.after(more);
    function draw(){
      const d=devices[select.value];
      const flags=["trigger_supported","condition_supported","action_supported","schedule_supported"];
      root.querySelector(".pc-scroll").innerHTML=d?.properties?.length?
        `<table><thead><tr><th>属性</th><th>类型 / 单位</th><th>值域</th><th>触发</th><th>条件</th><th>动作</th><th>定时</th><th>操作保护</th></tr></thead><tbody>
        ${d.properties.map(p=>`<tr><td>${esc(p.label)}</td><td>${esc(({boolean:"布尔",number:"数值",enum:"枚举",string:"文字"})[p.type]||"其他")} · ${esc(p.unit||"—")}</td><td>${esc(p.options?.map(o=>o.label).join(" / ")||(p.min!=null?p.min+" – "+p.max+(p.unit||""):"—"))}</td>
        ${flags.map(k=>`<td>${p[k]?badge("支持","green"):"—"}</td>`).join("")}<td>${p.confirmation_required?badge("需确认","amber"):"—"}</td></tr>`).join("")}</tbody></table>`:"暂无已登记的联动属性";
    }
    const update=()=>{
      draw();
      const d=devices[select.value];
      if(!d)return;
      const labels=(d.properties||[]).filter(x=>x.trigger_supported).map(x=>x.label);
      const actions=(d.actions||[]).map(x=>x.label||x.name).filter(Boolean);
      more.innerHTML='<div class="pc-box pc-stack"><span>触发属性：'+esc(labels.join("、")||"暂无登记")+'</span><span>动作：'+esc(actions.join("、")||(d.properties||[]).filter(x=>x.writable).map(x=>x.label).join("、")||"未开放")+'</span><span>确认依据：以各命令的设备回读为准，未提供回执时不认定成功。</span><a class="pc-link" href="'+esc(d.url)+'">查看设备属性与控制</a></div>';
    };
    select.onchange=update;update();
  };
})();
