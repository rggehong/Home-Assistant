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
  // A view owns one cursor per device. The shared transport owns the stream,
  // lifecycle, fallback timer and authorization; this layer never calls a driver.
  function feed(ctx,ids,apply){
    const seen=new Map();
    function consume({snapshot,signal}){
      if(!ctx.current()||signal?.aborted||!snapshot?.devices)return;
      const changed=[];
      for(const id of ids){
        const before=seen.get(id);
        const missing=before&&(before.stream!==snapshot.stream_id||before.quality==="cached");
        const sample=snapshot.devices[id]||(missing?{quality:"unknown",observed_at:null,revision:0,state:{},online:null}:null);
        if(!sample||!Number.isSafeInteger(sample.revision)||!["reported","cached","stale","unknown"].includes(sample.quality))continue;
        if(before?.stream===snapshot.stream_id&&sample.quality==="cached"&&before.quality!=="cached"&&before.revision>0)continue;
        if(before&&before.stream===snapshot.stream_id&&(
          sample.revision<before.revision||sample.revision===before.revision&&sample.quality===before.quality&&sample.observed_at===before.observed_at&&sample.online===before.online||
          sample.observed_at>0&&before.observed_at>sample.observed_at))continue;
        seen.set(id,{revision:sample.revision,online:sample.online,quality:sample.quality,observed_at:sample.observed_at,stream:snapshot.stream_id});
        changed.push([id,sample]);
      }
      if(changed.length)apply(changed);
    }
    if(ctx.live){
      consume({snapshot:ctx.live.snapshot?.()});
      ctx.live.watch({events:["device.*"],seconds:30,run:consume});
    }
    return seen;
  }
  const fields={
    ac:"power mode target_temperature current_temperature fan_speed defrost auto_clean steady_heat sleep light quiet turbo anti_direct lower_outlet health xfan auxiliary_heat auxiliary_heat_mode vertical_swing horizontal_swing",
    aupu:"mode mode_name light external_light",
    "water-heater":"power mode target_temperature current_temperature preheat preheat_auto_off_at burning looping boost gas_safe machine_safe control_ready",
    purifier:"power",
    plug:"on electric_power energy_kwh temperature on_off_count fault_name",
    opple:"power brightness color_temperature",tv:"power volume mute input_title",
    dreame:"state_text battery cleaning_time cleaned_area cleaning_count base_status base_status_text clean_water_tank_status dirty_water_tank_status",
    hotata:"motor_text simulated_position light disinfection",
    hood:"power light wind_speed wind_label delay_minutes linkage cleaning_lock run_hours change_air",
    oven:"power light status_label device_status work_model_name temperature remaining_minutes door_open water_tank_open hot_warning descaling_needed",
    camera:"privacy_mask cloud_online defence indicator_light sd_card_ok cloud_storage_active",
    "ais-light":"connected paired bonded"
  };
  const bathModes=["待机","弱暖风","强暖风","吹风","换气","干燥","杀菌除臭"];
  const acModes={auto:"自动",cool:"制冷",dry:"除湿",fan:"送风",heat:"制热"};
  const boolFields=new Set(("power on light external_light defrost auto_clean steady_heat sleep quiet turbo anti_direct lower_outlet health xfan auxiliary_heat "+
    "preheat burning looping boost gas_safe machine_safe control_ready mute disinfection linkage cleaning_lock change_air door_open water_tank_open hot_warning descaling_needed "+
    "privacy_mask cloud_online defence indicator_light sd_card_ok cloud_storage_active connected paired bonded").split(" "));
  const textFields=new Set(("mode_name fan_speed auxiliary_heat_mode vertical_swing horizontal_swing preheat_auto_off_at fault_name input_title "+
    "state_text base_status_text motor_text wind_label status_label work_model_name").split(" "));
  function merge(id,base,sample){
    const kind=id.startsWith("ac:")?"ac":id.startsWith("ezviz:")?"camera":id;
    const s=sample.state||{},fresh=sample.quality==="reported";
    const cached=sample.quality==="cached";
    const data={...base,online:typeof sample.online==="boolean"&&(fresh||cached)?sample.online:null,
      cached,stale:sample.quality==="stale",observed_at:sample.observed_at};
    if(!fresh){
      if(kind==="camera")data.privacy_mask=s.privacy_mask===true||base.privacy_mask===true?true:null;
      return data;
    }
    // Only state, never capabilities, authorization, commands or arbitrary keys.
    for(const key of fields[kind]?.split(" ")||[]){
      const v=s[key];
      if(v===undefined)continue;
      if(boolFields.has(key)){
        if(typeof v==="boolean"||v===null)data[key]=v;
        else if(["door_open","gas_safe","machine_safe","control_ready","privacy_mask"].includes(key))data[key]=null;
      }else if(textFields.has(key)||kind==="ac"&&key==="mode"){
        if(v===null||typeof v==="string"&&v.length<=100)data[key]=v;
      }else if(v===null||Number.isFinite(v)&&!(key==="electric_power"&&v<0))data[key]=v;
    }
    if(kind==="aupu"&&Number.isInteger(s.mode)&&typeof s.mode_name!=="string")data.mode_name=bathModes[s.mode]||"未知";
    if(kind==="water-heater"&&s.preheat===false)data.preheat_auto_off_at=null;
    if(kind==="purifier"){
      const c=data.control={...base.control};
      if(typeof s.heating==="boolean"||s.heating===null)c.heating=s.heating;
      if(typeof s.pending==="boolean"||typeof s.heating==="boolean")c.pending=s.pending===true;
      if(Array.isArray(base.metrics))data.metrics=base.metrics.map(m=>
        ["hot_water_temperature","clean_tds","raw_tds"].includes(m?.key)&&Number.isFinite(s[m.key])?{...m,value:s[m.key]}:m);
    }
    return data;
  }
  window.AdminDeviceFeed={feed,merge};
  function watchCatalog(ctx,apply){
    if(!ctx.live)return;
    let generation=0;
    ctx.live.watch({events:["resource.*","device.added","device.removed","device.discovered"],seconds:30,
      run:async({initial,signal,events=[],snapshot,manual})=>{
        if(!ctx.current()||signal.aborted||initial&&!events.length&&!manual)return;
        const ticket=++generation;
        const fresh=await ctx.catalog({refresh:true,signal});
        if(ctx.current()&&!signal.aborted&&generation===ticket)apply(fresh.map(enrich),snapshot);
      }});
  }
  const val=(x,unit="")=>x!=null?String(x)+unit:"—";
  const date=t=>t&&(Number.isFinite(t)||Number.isFinite(Date.parse(t)))?new Date(Number.isFinite(t)?t*1000:t).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai"}):"—";
  function state(d,s={}){
    const power=d.device_type==="plug"?s.on:s.power;
    const fault=String(s.error||s.error_code||"");
    const online=s.configured===false?"未配置":s.auth_required||/401|403|授权|登录|凭证|token/i.test(fault)?"授权异常":
      s.stale?"状态过期":s.cached?s.online===true?"缓存在线":s.online===false?"缓存离线":"未知":
      fault?"通信异常":s.online===true?"在线":s.online===false?"离线":"未知";
    let run=power===true?"已开启":power===false?(d.device_type==="tv"?"待机":"已关闭"):"—";
    let metric="";
    switch(d.device_type){
      case "ac":metric=[acModes[String(s.mode).toLowerCase()],"设定 "+val(s.target_temperature,"℃"),"室温 "+val(s.current_temperature,"℃")].filter(Boolean).join(" · ");break;
      case "bath_heater":run=s.mode_name||bathModes[s.mode]||"—";metric=typeof s.light==="boolean"?"照明"+(s.light?"开":"关"):"";break;
      case "plug":metric=val(s.electric_power," W");break;
      case "light":metric=[val(s.brightness,"%"),s.color_temperature!=null?val(s.color_temperature," K"):""].filter(Boolean).join(" · ");break;
      case "tv":metric=s.volume!=null?"音量 "+s.volume:"";break;
      case "water_heater":run=s.burning===true?"燃烧中":run;
        metric=[typeof s.preheat==="boolean"?"零冷水"+(s.preheat?"开":"关"):"",s.target_temperature!=null?"目标 "+val(s.target_temperature,"℃"):""].filter(Boolean).join(" · ");break;
      case "purifier":{
        const t=purifierTelemetry(s);
        run=t.powerText;metric=t.heatText;break;
      }
      case "camera":run=s.privacy_mask===true?"隐私遮蔽":s.defence===true?"已布防":s.privacy_mask===false?"未遮蔽":"—";break;
      case "vacuum":run=s.state_text||"—";metric=val(s.battery,"%");break;
      case "drying_rack":run=s.motor_text||"—";metric=val(s.simulated_position,"%");break;
      case "hood":metric=s.wind_label||(s.wind_speed!=null?val(s.wind_speed," 档"):"");break;
      case "oven":run=s.status_label||run;metric=val(s.temperature,"℃");break;
    }
    return {online,run:online==="在线"?run:"—",metric:online==="在线"?metric||"—":"—",seen:date(s.observed_at||s.reported_at||s.updated_at||s.last_seen||s.checked_at||s.last_scan_at)};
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
    const [ac,online]=ctx.live?.snapshot?.()?.devices?[[],{}]:await Promise.all([devices.some(d=>d.device_type==="ac")?ctx.get("/api/devices?refresh=false").catch(()=>[]):[],ctx.get("/api/system/connectivity").catch(()=>({}))]);
    if(!ctx.current())return;
    const samples=Object.fromEntries((Array.isArray(ac)?ac:[]).map(a=>["ac:"+a.id,a]));
    const rows=devices.map((d,index)=>({...d,index,...state(d,samples[d.device_id]||{online:online[d.device_id]})}));
    const byId=new Map(rows.map(d=>[d.device_id,d])),ids=[...byId.keys()];
    let sequence=rows.length;
    const options=k=>[...new Set([...rows.map(d=>d[k]),query.get(k)])].filter(Boolean).map(x=>`<option ${query.get(k)===x?"selected":""}>${esc(x)}</option>`).join("");
    root.innerHTML=`<section class="pc-box">
      <div class="pc-toolbar"><h2>设备目录</h2><span class="pc-muted" id="total"></span>
        <button class="pc-btn" id="discover">发现空调</button>
        <button class="pc-btn" id="sync">${icon("refresh")}读取状态</button>
        <button class="pc-btn" id="columns">${icon("switch")}显示列</button>
        <button class="pc-btn" id="viewMode"></button><button class="pc-btn" id="density"></button>
        <button class="pc-btn" id="resetFilter">重置</button><button class="pc-btn" id="exportRows">导出 CSV</button></div>
      <div class="pc-filter"><input type="search" aria-label="搜索设备" placeholder="搜索设备名称" value="${esc(query.get("q"))}">
        ${Object.entries(filters).map(([k,v])=>`<select aria-label="${v}" name="${k}"><option value="">全部${v}</option>${options(k)}</select>`).join("")}</div>
      <div id="listing"></div><div class="pc-empty" hidden>没有匹配的设备</div>
      <div id="pager" class="pc-pages"><span class="pc-muted"></span><button class="pc-btn">上一页</button><span></span><button class="pc-btn">下一页</button></div>
      <div class="pc-muted" id="syncNote">显示平台最近观测；“读取状态”可手动查询设备。未返回的数据以 — 表示。</div>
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
    const tone=d=>d.online==="在线"?"green":d.online==="离线"?"red":"gray";
    const pill=d=>badge(d.online,tone(d));
    const set=(node,text)=>{if(node&&node.textContent!==text)node.textContent=text};
    function updateRow(node,d){
      const dot=node.querySelector(".pc-badge");
      if(dot&&dot.textContent!==d.online){dot.className="pc-badge "+tone(d);set(dot,d.online)}
      set(node.querySelector(".pc-item strong"),d.name);
      for(const field of ["type","brand","room","via","run","metric","seen"])set(node.querySelector('[data-field="'+field+'"]'),d[field]);
    }
    function updateFilters(keys=["online","run"]){
      for(const key of keys){
        const select=$('[name="'+key+'"]'),values=new Set(rows.map(r=>r[key]));
        for(const opt of [...select.options]){
          if(!values.delete(opt.value)&&opt.value&&!opt.selected)opt.remove();
        }
        for(const v of values)select.add(new Option(v,v));
      }
    }
    function draw(changed){
      const search=$("input").value.trim().toLowerCase();
      const criteria=[...root.querySelectorAll("select")];
      const filtered=rows.filter(d=>d.name.toLowerCase().includes(search)&&criteria.every(e=>!e.value||d[e.name]===e.value));
      if(sort)filtered.sort((a,b)=>String(a[sort]??"").localeCompare(String(b[sort]??""),"zh-CN",{numeric:true})*(desc?-1:1));
      result=filtered;
      if(!changed){
        root.classList.toggle("pc-dense",dense);
        $("#density").textContent=dense?"标准行高":"紧凑行高";
        $("#viewMode").innerHTML=tiles?"列表视图":icon("grid")+"卡片视图";
        save();
      }
      if($("#exportRows").disabled!==!result.length)$("#exportRows").disabled=!result.length;
      const size=tiles?12:dense?20:10;
      const pages=Math.max(1,Math.ceil(filtered.length/size));page=Math.max(1,Math.min(page,pages));
      const slice=filtered.slice((page-1)*size,page*size);
      const cols=Object.keys(props).filter(k=>!hidden.includes(k));
      set($("#total"),`${filtered.length} 项 · 含接入服务`);
      const actions=d=>`<a href="${esc(d.url)}">详情与控制</a><button data-more="${esc(d.device_id)}">关联</button>`;
      if(!changed)$("#listing").innerHTML=tiles?'<div class="pc-tiles"></div>':
        `<div class="pc-scroll"><table class="pc-list"><thead><tr>${cols.map(k=>`<th aria-sort="${sort===k?desc?"descending":"ascending":"none"}"><button data-sort="${k}">${props[k]}${sort===k?desc?" ↓":" ↑":""}</button></th>`).join("")}<th>操作</th></tr></thead><tbody></tbody></table></div>`;
      const body=$(tiles?"#listing .pc-tiles":"#listing tbody");
      const existing=new Map([...body.children].map(el=>[Number(el.dataset.row),el]));
      for(const [i,el] of existing)if(!slice.some(d=>d.index===i))el.remove();
      slice.forEach((d,i)=>{
        let node=existing.get(d.index);
        if(!node){
          node=document.createElement(tiles?"a":"tr");node.dataset.row=d.index;
          if(tiles){
            node.className="pc-box";node.href=d.url;
            node.innerHTML=`${label(d)}<div class="pc-toolbar">${pill(d)} <span data-field="room">${esc(d.room)}</span> · <span data-field="run">${esc(d.run)}</span></div><small class="pc-muted" data-field="metric">${esc(d.metric)}</small>`;
          }else node.innerHTML=cols.map(k=>`<td data-field="${k}">${k==="name"?label(d):k==="online"?pill(d):esc(d[k])}</td>`).join("")+`<td>${actions(d)}</td>`;
        }else if(changed?.has(d))updateRow(node,d);
        const next=body.children[i]||null;
        if(next!==node){
          if(body.moveBefore&&node.isConnected)body.moveBefore(node,next);
          else body.insertBefore(node,next);
        }
      });
      const empty=$("#listing + .pc-empty");
      if(empty.hidden!==!!slice.length)empty.hidden=!!slice.length;
      set($("#pager span"),`共 ${filtered.length} 项`);
      set($("#pager span:nth-child(3)"),`${page} / ${pages}`);
      const prev=$("#pager button"),next=$("#pager button:last-child");
      if(prev.disabled!==(page===1))prev.disabled=page===1;
      if(next.disabled!==(page===pages))next.disabled=page===pages;
      if(changed)return;
      const q=new URLSearchParams();
      for(const c of criteria)if(c.value)q.set(c.name,c.value);
      if(page>1)q.set("page",page);if(search)q.set("q",search);if(tiles)q.set("view","cards");
      if(ctx.current())history.replaceState(history.state,"","/admin/devices"+(q.size?"?"+q:""));
    }
    $("#pager button").onclick=()=>{page--;draw()};
    $("#pager button:last-child").onclick=()=>{page++;draw()};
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
      const selected=b&&byId.get(b.dataset.more);
      if(selected)ctx.panel(selected.name,links(ctx,selected));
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
      const changed=new Set();
      async function worker(){
        while(ctx.current()&&paths.length){
          const key=paths.shift();
          const start=new Map(cursors);
          try{
            const res=await ctx.get("/api/"+encodeURIComponent(key));
            if(!ctx.current())return;
            const map=key==="devices"?res.map(x=>["ac:"+x.id,x]):key==="ezviz"?res.cameras.map(x=>["ezviz:"+x.id,x]):[[key,res]];
            for(const [id,x] of map){
              const d=byId.get(id);
              if(!d||start.get(id)!==cursors.get(id))continue;
              samples[id]=x;
              Object.assign(d,state(d,x));
              changed.add(d);
            }
          }catch{missed++}
        }
      }
      await Promise.all([worker(),worker(),worker()]);
      if(!ctx.current())return;
      btn.disabled=false;
      $("#syncNote").textContent=`查询结束 · ${new Date().toLocaleTimeString("zh-CN")} · ${missed} 个接口未更新，保留原缓存`;
      updateFilters();draw(changed);
    };
    draw();
    function updateStates(updates,changed=new Set()){
      for(const [id,sample] of updates){
        const row=byId.get(id);
        const data=samples[id]=merge(id,samples[id]||{},sample);
        // The directory has no raw configuration/session object and no write
        // capability. Show only the explicit reported power and permission bits.
        const next=state(row,data);
        if(id==="purifier"&&next.online==="在线"){
          next.run=typeof data.power==="boolean"?(data.power?"整机开启":"整机关闭"):"电源未知";
          next.metric=data.control.pending?"加热待确认":typeof data.control.heating==="boolean"?(data.control.heating?"允许加热":"加热关闭"):"加热未知";
        }
        if(Object.keys(next).some(key=>next[key]!==row[key])){
          Object.assign(row,next);changed.add(row);
        }
      }
      if(changed.size){updateFilters();draw(changed)}
    }
    const cursors=feed(ctx,ids,updateStates);
    watchCatalog(ctx,(catalog,snapshot)=>{
      const changed=new Set(),added=[];
      const orderChanged=ids.length!==catalog.length||catalog.some((d,i)=>d.device_id!==ids[i]);
      const next=catalog.map(d=>{
        const id=d.device_id;
        let row=byId.get(id);
        if(!row){
          row={...d,index:sequence++,...state(d)};
          byId.set(id,row);changed.add(row);
          if(snapshot.devices?.[id])added.push([id,snapshot.devices[id]]);
        }else if(["name","brand","room","type","via"].some(k=>row[k]!==d[k])){
          Object.assign(row,d);changed.add(row);
        }
        return row;
      });
      if(!orderChanged&&!changed.size)return;
      for(const [id,row] of byId)if(!next.includes(row)){
        byId.delete(id);cursors.delete(id);delete samples[id];
      }
      rows.splice(0,rows.length,...next);
      ids.splice(0,ids.length,...next.map(d=>d.device_id));
      updateFilters(Object.keys(filters));
      if(added.length)updateStates(added,changed);else draw(changed);
    });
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
      <div class="pc-box" role="status" data-suspended hidden></div>
      <div class="pc-stack" id="controlHost"></div></div>`;
    const host=root.querySelector("#controlHost");
    const initiallyEnabled=d.meta?.enabled!==false;
    watchCatalog(ctx,catalog=>{
      const device=catalog.find(x=>x.device_id===d.device_id);
      const notice=root.querySelector("[data-suspended]");
      if(device){
        const title=root.querySelector("h2"),meta=root.querySelector(".pc-push");
        const description=[device.brand,device.room,device.via].join(" · ");
        if(device.name!==title.textContent)title.textContent=device.name;
        if(meta.textContent!==description)meta.textContent=description;
        Object.assign(d,device);
      }
      if(!device||device.meta?.enabled===false||!initiallyEnabled||d.suspended){
        host.inert=true;
        d.suspended=true;
        const reason=!device?"设备已隐藏、移除或不在授权范围内":device.meta?.enabled===false?"设备已停用":"设备已恢复";
        notice.hidden=false;
        const text=reason+"，请重新打开详情核实状态。";
        if(notice.textContent!==text)notice.textContent=text;
      }
    });
    if(!initiallyEnabled){
      host.innerHTML='<section class="pc-box">设备已停用，可在设备台账恢复。</section>';
      return;
    }
    if(d.device_type==="camera"){
      if(!ctx.permitted("video")){
        host.innerHTML='<section class="pc-box">该账号未获直播权限。</section>';
        return;
      }
      host.innerHTML=`<section class="pc-box pc-toolbar"><h2>摄像头控制</h2><span class="pc-muted">等待平台观测</span><a class="pc-btn primary" href="/admin/video?device=${encodeURIComponent(d.device_id)}">进入监控工作台</a></section>`;
      let data={};
      feed(ctx,[d.device_id],([[id,sample]])=>{
        data=merge(id,data,sample);
        const text=state(d,data);
        host.querySelector(".pc-muted").textContent=[text.online,data.privacy_mask===true?"隐私遮蔽":text.run,text.seen].join(" · ");
      });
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
    root.innerHTML='<div class="pc-stack"><div class="pc-muted"></div><div class="pc-tiles"></div></div>';
    const tiles=root.querySelector(".pc-tiles"),summary=root.querySelector(".pc-muted");
    function update(catalog){
      const groups=[...new Set(catalog.map(d=>d[by]))];
      const title=`${groups.length} 个${by==="room"?"房间标签":"设备分类"} · 依据已登记的设备能力归类`;
      if(summary.textContent!==title)summary.textContent=title;
      const existing=new Map([...tiles.children].map(tile=>[tile.querySelector("h2").textContent,tile]));
      for(const [name,tile] of existing)if(!groups.includes(name))tile.remove();
      groups.forEach((k,i)=>{
        const list=catalog.filter(d=>d[by]===k);
        const tile=existing.get(k)||document.createElement("section");
        const content=`<div class="pc-toolbar"><h2>${esc(k)}</h2><a class="pc-link" href="/admin/devices?${by}=${encodeURIComponent(k)}">${list.length} 项 ›</a></div>
          ${list.map(d=>`<a class="pc-toolbar" href="${esc(d.url)}"><span class="pc-push">${esc(d.name)}</span>${ctx.icon("right")}</a>`).join("")}`;
        if(tile.view!==content){tile.className="pc-box pc-stack";tile.innerHTML=content;tile.view=content}
        if(tiles.children[i]!==tile)tiles.insertBefore(tile,tiles.children[i]||null);
      });
    }
    update(devices);watchCatalog(ctx,update);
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
      if(!d){more.replaceChildren();return}
      const labels=(d.properties||[]).filter(x=>x.trigger_supported).map(x=>x.label);
      const actions=(d.actions||[]).map(x=>x.label||x.name).filter(Boolean);
      more.innerHTML='<div class="pc-box pc-stack"><span>触发属性：'+esc(labels.join("、")||"暂无登记")+'</span><span>动作：'+esc(actions.join("、")||(d.properties||[]).filter(x=>x.writable).map(x=>x.label).join("、")||"未开放")+'</span><span>确认依据：以各命令的设备回读为准，未提供回执时不认定成功。</span><a class="pc-link" href="'+esc(d.url)+'">查看设备属性与控制</a></div>';
    };
    select.onchange=update;update();
    watchCatalog(ctx,catalog=>{
      const previous=devices[select.value];
      const currentId=previous?.device_id;
      // Keep the same select and current device even when favorites reorder.
      catalog.forEach((d,i)=>{
        const option=select.options[i];
        if(!option)select.add(new Option(d.name,String(i)));
        else if(option.text!==d.name)option.text=d.name;
      });
      while(select.options.length>catalog.length)select.remove(select.options.length-1);
      devices.splice(0,devices.length,...catalog);
      const next=Math.max(0,devices.findIndex(d=>d.device_id===currentId));
      if(devices.length&&select.selectedIndex!==next)select.selectedIndex=next;
      const item=devices[next];
      if(item?.device_id!==currentId||JSON.stringify(item?.properties)!==JSON.stringify(previous?.properties)||
        JSON.stringify(item?.actions)!==JSON.stringify(previous?.actions))update();
    });
  };
})();
