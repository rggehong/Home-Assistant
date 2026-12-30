// PC-11: management metadata only. Device identity and protocol capabilities remain adapter-owned.
(() => {
  "use strict";
  const pages=window.AdminPages;
  const legacy={rooms:pages.rooms,categories:pages.categories};
  const base="/api/admin/resources", url=encodeURIComponent;
  const icons={home:"住宅",grid:"分区",device:"设备",scene:"场景",switch:"开关",camera:"摄像机",signal:"无线",server:"主机",clock:"时间",pulse:"监测"};
  const connections={online:["在线","green"],offline:["离线","red"],partial:["部分在线","amber"],unknown:["未知","gray"]};
  const authorizations={authorized:["已授权","green"],required:["待授权","amber"],expired:["已过期","red"],not_required:["无需授权","gray"],unknown:["未知","gray"]};
  const methods={discovery:"本地发现",qr:"扫码授权",login:"账号授权",manual:"配置文件",configured:"现有适配器"};
  const setupDetails={"ais-light":"蓝牙配对","xiaomi-scale":"查看蓝牙状态",tmall:"查看语音桥接"};
  const statusDevices=new Set(["tv","plug","aupu","opple","hotata","dreame","oven","hood","water-heater","purifier","xiaomi-scale","ais-light","tmall"]);
  const setupIds=new Set(["plug","aupu","hotata","dreame","water-heater","purifier"]);
  const connectionLabel=value=>Object.hasOwn(connections,value)?connections[value]:connections.unknown;
  const authorizationLabel=value=>Object.hasOwn(authorizations,value)?authorizations[value]:authorizations.unknown;
  const sorted=rows=>[...rows].sort((a,b)=>a.sort_order-b.sort_order||a.name.localeCompare(b.name,"zh-CN"));
  const flag=(name,label,value)=>`<label class="rs-flag"><input type="checkbox" name="${name}" ${value?"checked":""}> ${label}</label>`;
  const field=(label,html)=>`<label class="pc-field">${label}${html}</label>`;
  const table=(heads,rows)=>`<div class="pc-scroll"><table><thead><tr>${heads.map(h=>"<th>"+h+"</th>").join("")}</tr></thead><tbody>
    ${rows.map(cells=>"<tr>"+cells.map(c=>"<td>"+c+"</td>").join("")+"</tr>").join("")}</tbody></table></div>`;
  const fallback=()=>'<div class="pc-box pc-stack"><h2>台账暂不可用</h2><p class="pc-muted">请确认资源库已完成迁移并具备管理权限。</p><div><a class="pc-btn" href="/admin/devices">查看设备目录</a></div></div>';
  const link=(path,label,cls="pc-link")=>`<a class="${cls}" href="/admin/${path}">${label}</a>`;

  async function resources(ctx){
    const {root,key,query,esc:e,icon,badge,send,get,toast}=ctx;
    const manage=ctx.can?.("resource.manage")!==false;
    const configure=manage&&ctx.can?.("device.configure")!==false;
    const readable=d=>ctx.deviceAllowed?.(d.device_id)!==false&&
      (!d.device_id.startsWith("ezviz:")||["live","playback","capture","events","settings"].some(k=>ctx.can?.("video."+k)!==false));
    const data=await ctx.resources();
    if(!ctx.current())return;
    if(!data){
      if(Object.hasOwn(legacy,key))return legacy[key](ctx);
      root.innerHTML=fallback();
      return;
    }
    const devices=sorted(data.devices), rooms=sorted(data.rooms), categories=sorted(data.categories), brands=data.brands;
    const active=devices.filter(d=>!d.removed);
    const roomFor=d=>rooms.find(r=>r.id===d.room_id)?.name||"未分配";
    const categoryFor=d=>categories.find(c=>c.id===d.category_id)?.name||"未分类";
    const inBrand=b=>devices.filter(d=>d.brand_id===b.id);
    const {dt,clean,facts}=window.AdminGrid;
    const text=x=>e(clean(x||"—"));
    const iconFor=(k,defaultKey)=>icon(Object.hasOwn(icons,k)?k:defaultKey);
    const act=(action,label,index="",cls="")=>`<button type="button" class="${cls}" data-rs="${action}" data-i="${index}">${label}</button>`;
    const op=(action,label,i,cls)=>manage?act(action,label,i,cls):"";
    const actions=(...items)=>'<div class="rs-actions">'+items.join("")+"</div>";
    const select=(name,rows,value,first,required=false)=>`<select name="${name}" ${required?"required":""}>
      ${first==null?"":`<option value="">${first}</option>`}
      ${rows.map(x=>`<option value="${e(x.id)}" ${x.id===value?"selected":""}>${e(x.name)}</option>`).join("")}</select>`;
    const roomOptions=(value,name="room_id",omit=null)=>field("所属房间",select(name,rooms.filter(r=>r.id!==omit&&(r.enabled||r.id===value)),value,"未分配"));
    const nameInput=(name,label,v,required=true)=>field(label,`<input name="${name}" maxlength="64" ${required?"required":""} value="${e(v)}">`);
    const orderField=x=>field("排序（从小到大）",`<input name="sort_order" type="number" required min="0" max="999999" value="${e(x.sort_order??0)}">`);
    const notes=x=>field("备注",`<textarea rows="3" name="notes" maxlength="300" placeholder="请勿输入凭据或敏感信息">${e(x.notes)}</textarea>`);
    const state=d=>d.removed?badge("已移除"):d.available===false?badge("适配器不可用","amber"):!d.registered?badge("待登记","blue"):
      (d.enabled?badge("已启用","green"):badge("已停用","amber"))+(d.hidden?" "+badge("隐藏"):"");
    const title=d=>`<strong>${e(d.name)}</strong> ${d.favorite?badge("收藏","blue"):""}<small>${e(d.brand)} · ${e(categoryFor(d))}</small>`;
    let updateList,hasSelection=()=>false;
    function shell(body){
      const existing=root.querySelector(".rs-main");
      if(!existing){root.innerHTML='<div class="rs-main pc-stack">'+body+'</div>';return}
      const fresh=document.createElement("template");
      fresh.innerHTML=body;
      const incoming=[...fresh.content.children];
      incoming.forEach((part,index)=>{
        const old=existing.children[index];
        if(!old)existing.append(part);
        else if(!old.isEqualNode(part))old.replaceWith(part);
      });
      while(existing.children.length>incoming.length)existing.lastElementChild.remove();
    }
    const idFor=d=>"/devices/"+url(d.device_id);
    const itemRow=d=>`<div class="pc-toolbar"><strong class="pc-push">${e(d.name)}</strong>${state(d)}${link("ledger?device="+url(d.device_id),"查看台账")}</div>`;
    let writing=false;
    async function persist(path,body,method,success,prompt){
      if(writing||!ctx.current()||!manage)return;
      writing=true;
      try{
        if(prompt&&!await ctx.confirm(prompt))return;
        if(!ctx.current())return;
        const res=await send(base+path,body,method);
        if(!ctx.current())return;
        if(res?.ok!==true)throw Error("变更未确认，请刷新核对台账");
        ctx.close();
        toast(success);
        ctx.refresh();
      }catch(err){if(ctx.current())toast(clean(err.message),true)}
      finally{writing=false}
    }
    function form(title,body,label,save,danger=false){
      const panel=ctx.panel(title,`<form class="pc-stack rs-form">${body}
        <div class="pc-toolbar rs-buttons"><button type="button" class="pc-btn" data-cancel>取消</button>
        <button class="pc-btn ${danger?"danger":"primary"}" type="submit">${label}</button></div></form>`,{drawer:true});
      const node=panel.querySelector("form");
      node.querySelector("[data-cancel]").onclick=ctx.close;
      node.onsubmit=async ev=>{
        ev.preventDefault();
        const button=node.querySelector("[type=submit]");
        if(button.disabled||writing||!manage)return;
        const values=Object.fromEntries(new FormData(node));
        for(const k of ["name","notes","alias"])if(values[k]!=null)values[k]=values[k].trim();
        if(values.name==="")return toast("名称不能为空",true);
        if(Object.hasOwn(values,"sort_order"))values.sort_order=Number(values.sort_order);
        for(const k of ["enabled","hidden","favorite"])if(node.elements.namedItem(k))values[k]=node.elements.namedItem(k).checked;
        for(const k of ["room_id","target_id","category_id"])if(values[k]==="")values[k]=null;
        button.disabled=true;
        try{await save(values,node)}
        catch(err){if(ctx.current())toast(clean(err.message),true)}
        finally{button.disabled=false}
      };
      return node;
    }
    const editButton=(d,i,label)=>d.available===false&&(d.removed||!d.registered)?"":
      op(d.registered&&!d.removed?"edit":"register",d.removed?"恢复":d.registered?label:"登记设备",i);
    function editDevice(d){
      const registering=d.removed||!d.registered;
      const heading=d.removed?"恢复设备":registering?"登记设备":"编辑设备";
      const cat=field("所属分类",select("category_id",categories,d.category_id,d.category_id?null:"请选择分类",true));
      form(heading,`<div class="rs-tint">${title(d)}<small>名称与归组仅影响平台显示，设备标识和适配器能力保持不变。</small></div>
        ${nameInput("name","显示名称",d.name)}<div class="pc-split">${roomOptions(d.room_id)}${cat}</div>
        ${orderField(d)}${notes(d)}
        <div class="pc-toolbar">${flag("enabled","启用设备",d.removed||d.enabled)}${flag("hidden","隐藏",!d.removed&&d.hidden)}${flag("favorite","收藏",d.favorite)}</div>
        <p class="pc-muted">停用不是关机，也不删除定时或联动。隐藏后可在台账中恢复显示。</p>`,
        registering?heading:"保存修改",values=>{
          if(!registering){
            for(const k of Object.keys(values))if(values[k]===d[k])delete values[k];
            if(!Object.keys(values).length)return toast("没有修改");
          }
          const warning=values.enabled===false&&d.enabled?"停用不会关闭设备或取消已有任务，确认停用？":d.removed?"恢复设备在平台的登记？不会重新登录或发送控制指令。":"";
          return persist(registering?"/devices":idFor(d),registering?{device_id:d.device_id,...values}:values,registering?"POST":"PATCH","设备台账已更新",warning);
        });
    }
    async function impact(d,remove){
      const info=await get(base+idFor(d)+"/impact");
      if(!ctx.current())return;
      const groups={scenes:"智能场景",rules:"自动化规则",timers:"定时任务",workflows:"工作流"};
      if(Object.keys(groups).some(k=>!Array.isArray(info?.[k])))throw Error("关联信息不完整，请刷新后重试");
      const contents=Object.entries(groups).map(([k,label])=>`<section class="rs-related"><h3>${label} · ${info[k].length}</h3>
        ${info[k].map(x=>`<div class="pc-toolbar"><span class="pc-push">${e(x.name)}</span>${typeof x.enabled==="boolean"?badge(x.enabled?"已启用":"已停用",x.enabled?"green":"gray"):""}</div>`).join("")}</section>`).join("");
      const body=`<h2>${e(d.name)}</h2>${contents}
        <div class="pc-toolbar">${link("rules?device="+url(d.device_id),"关联规则")}${link("schedules?device="+url(d.device_id),"关联定时")}${link("workflows?device="+url(d.device_id),"关联工作流")}</div>`;
      if(!remove)return ctx.panel("设备关联",'<div class="pc-stack rs-form">'+body+'</div>',{drawer:true});
      form("移除前检查",body+'<p class="rs-warning">仅解除平台关联，保留既有规则、定时及工作流。不会关闭设备、解除云授权或从厂商账户解绑。</p>'+
        '<label class="rs-flag"><input type="checkbox" required> 已核对关联影响</label>',"从平台移除",
        ()=>persist(idFor(d),{confirm:true},"DELETE","已解除平台关联，可从设备台账恢复","确认从平台移除「"+d.name+"」？"),true);
    }
    function move(list){
      if(!list.length)return toast("请选择需要移动的设备",true);
      if(list.length>500)return toast("每次最多分配 500 项设备，请分批操作",true);
      form("批量分配房间",'<h3>已选择 '+list.length+' 项</h3><p>'+list.map(d=>e(d.name)).join("、")+'</p>'+
        field("目标房间",select("room_id",rooms.filter(x=>x.enabled),null,"未分配"))+
        '<p class="pc-muted">选择未分配会清除这些设备的房间归属。</p>',"确认分配",
        v=>persist("/rooms/move",{device_ids:list.map(d=>d.device_id),room_id:v.room_id},"POST","房间归属已更新","确认调整 "+list.length+" 项设备的房间？"));
    }
    function ledger(){
      const stats=()=>facts(ctx,[["已登记",active.filter(d=>d.registered).length],["未分配房间",active.filter(d=>!d.room_id).length],
        ["待登记",active.filter(d=>!d.registered).length],["已移除",devices.length-active.length]]);
      shell(stats()+
        `<section class="pc-box pc-stack" id="resourceLedger"><div class="pc-toolbar"><h2>设备台账</h2>
        ${op("move","批量分配房间","","pc-btn")}${manage?link("onboarding","新增设备","pc-btn primary"):""}</div>
        <div class="rs-filter"><input type="search" placeholder="搜索名称、品牌、备注" aria-label="搜索设备">
        ${field("所属房间",select("room",[{id:"none",name:"未分配"},...rooms],query.get("room"),"全部房间"))}
        ${field("分类",select("category",categories,query.get("category"),"全部分类"))}
        ${field("登记状态",select("state",Object.entries({registered:"已登记",pending:"待登记",enabled:"已启用",disabled:"已停用",hidden:"已隐藏",favorite:"已收藏",removed:"已移除"}).map(([id,name])=>({id,name})),query.get("state"),"全部状态"))}
        ${act("reset","重置","","pc-btn")}</div>
        <div data-rs-list></div><div class="pc-toolbar"><span class="pc-push pc-muted" data-count></span>${act("prev","上一页","","pc-btn")}${act("next","下一页","","pc-btn")}</div>
        </section>`);
      const $=s=>root.querySelector(s),selected=new Set();
      let page=1,focus=query.get("device");
      function draw(){
        const term=$("input[type=search]").value.trim().toLowerCase();
        const room=$("[name=room]").value,cat=$("[name=category]").value,stateFilter=$("[name=state]").value;
        const filtered=devices.filter(d=>{
          const stateMatch=!stateFilter||({registered:!d.removed&&d.registered,pending:!d.removed&&!d.registered,removed:d.removed,
            enabled:!d.removed&&d.enabled,disabled:!d.removed&&!d.enabled,favorite:!d.removed&&d.favorite,hidden:!d.removed&&d.hidden})[stateFilter];
          return (!focus||d.device_id===focus)&&(!room||room===(d.room_id||"none"))&&(!cat||cat===d.category_id)&&stateMatch&&
            [d.name,d.brand,d.notes].join(" ").toLowerCase().includes(term);
        });
        const pages=Math.max(1,Math.ceil(filtered.length/12));
        page=Math.min(pages,Math.max(1,page));
        const rows=filtered.slice(12*(page-1),12*page),visible=rows.filter(d=>!d.removed);
        const heads=[manage?'<input type="checkbox" aria-label="选择本页" data-all>':"","设备 / 分类","房间","连接","台账状态","排序","备注","操作"];
        $("[data-rs-list]").innerHTML=filtered.length?table(heads,rows.map(d=>{
          const i=devices.indexOf(d);
          return [d.removed||!manage?"":`<input type="checkbox" data-select="${i}" aria-label="选择 ${e(d.name)}" ${selected.has(d)?"checked":""}>`,
            title(d),e(roomFor(d)),badge(...connectionLabel(d.connection)),state(d),e(d.sort_order),`<span class="rs-note">${text(d.notes)}</span>`,
            actions(editButton(d,i,"编辑"),act("impact","关联",i),
              !d.hidden&&d.enabled&&!d.removed&&d.available!==false&&readable(d)?link("devices/"+url(d.device_id),"详情"):"",
              !d.removed&&d.registered?op("remove","移除",i,"rs-delete"):"")];
        })):'<div class="pc-empty">没有匹配的设备，重置筛选后重试。</div>';
        const all=$("[data-all]");
        if(all){
          all.disabled=!visible.length;
          all.checked=visible.length>0&&visible.every(d=>selected.has(d));
          all.indeterminate=!all.checked&&visible.some(d=>selected.has(d));
          all.onchange=()=>{visible.forEach(d=>all.checked?selected.add(d):selected.delete(d));draw()};
        }
        root.querySelectorAll("[data-select]").forEach(n=>n.onchange=()=>{
          const d=devices[n.dataset.select];if(n.checked)selected.add(d);else selected.delete(d);draw();
        });
        $("[data-count]").textContent=(focus?"已限定单台设备 · ":"")+"共 "+filtered.length+" 项 · 第 "+page+" / "+pages+" 页 · 已选 "+selected.size+" 项";
        $("[data-rs=prev]").disabled=page===1;
        $("[data-rs=next]").disabled=page===pages;
        if(manage)$("[data-rs=move]").disabled=!selected.size;
      }
      hasSelection=()=>!!selected.size;
      updateList=()=>{
        for(const [name,list] of [["room",[{id:"none",name:"未分配"},...rooms]],["category",categories]]){
          const field=$("[name="+name+"]"),value=field.value;
          field.options.length=1;
          for(const row of list)field.add(new Option(row.name,row.id));
          if(value&&!list.some(r=>r.id===value))field.add(new Option("原分组已移除",value));
          field.value=value;
        }
        $(".rs-main").firstElementChild.outerHTML=stats();
        draw();
      };
      $(".rs-filter").oninput=()=>{page=1;selected.clear();draw()};
      $("[data-rs=reset]").onclick=()=>{if(query.size)return ctx.go("ledger");$(".rs-filter input").value="";
        root.querySelectorAll(".rs-filter select").forEach(n=>n.selectedIndex=0);page=1;selected.clear();draw()};
      $("[data-rs=prev]").onclick=()=>{page--;draw()};
      $("[data-rs=next]").onclick=()=>{page++;draw()};
      if(manage)$("[data-rs=move]").onclick=()=>move([...selected]);
      draw();
    }
    const roomMode=key==="rooms";
    const groupLabel=roomMode?"房间":"分类";
    const groups=roomMode?rooms:categories;
    const members=g=>active.filter(d=>(roomMode?d.room_id:d.category_id)===g.id);
    function editGroup(g={}){
      const defaultIcon=roomMode?"home":"grid";
      const picker=Object.entries(icons).map(([id,name])=>({id,name}));
      if(g.icon&&!Object.hasOwn(icons,g.icon))picker.push({id:g.icon,name:"原图标"});
      const html=nameInput("name",groupLabel+"名称",g.name)+
        '<div class="pc-split">'+field("图标",select("icon",picker,g.icon||defaultIcon,null,true))+orderField(g)+'</div>'+
        '<div class="rs-icon-palette">'+picker.map(p=>`<button type="button" data-icon-id="${e(p.id)}" title="${e(p.name)}" aria-label="${e(p.name)}">${iconFor(p.id,defaultIcon)}</button>`).join("")+"</div>"+
        (roomMode?notes(g)+flag("enabled","启用房间",g.enabled!==false)+'<p class="pc-muted">停用后不能将其他设备调入，已有设备不会自动关机或被删除。</p>':"");
      const el=form((g.id?"编辑":"新增")+groupLabel,html,"保存"+groupLabel,v=>persist("/"+key+(g.id?"/"+url(g.id):""),v,g.id?"PATCH":"POST",groupLabel+"已保存"));
      const pickerEl=el.elements.namedItem("icon"),buttons=el.querySelectorAll("[data-icon-id]");
      pickerEl.onchange=()=>buttons.forEach(n=>n.setAttribute("aria-pressed",String(n.dataset.iconId===pickerEl.value)));
      buttons.forEach(n=>n.onclick=()=>{pickerEl.value=n.dataset.iconId;pickerEl.onchange()});
      pickerEl.onchange();
    }
    function removeRoom(g){
      const list=devices.filter(d=>d.room_id===g.id);
      form("删除房间",`<h3>${e(g.name)} · ${list.length} 项设备</h3><p>${list.map(d=>e(d.name)).join("、")}</p>
        ${field("设备迁移至",select("target_id",rooms.filter(r=>r.id!==g.id&&r.enabled),null,"未分配"))}
        <p class="pc-muted">房间删除后不再显示。仅调整设备归属（包括已移除设备的台账），不删除设备、规则或计划。</p>`,
        "删除房间",v=>persist("/rooms/"+url(g.id),v,"DELETE","房间已删除，设备归属已更新","确认删除房间「"+g.name+"」并迁移设备？"),true);
    }
    function organize(){
      const list=roomMode?[...rooms,{id:null,name:"未分配",icon:"grid"}]:groups;
      shell(`<section class="pc-box pc-toolbar"><h2>${groups.length} 个${groupLabel}</h2>
        <span class="pc-muted">${roomMode?"设备可在台账批量分配，停用房间保留原有设备。":"按使用功能归类，分类与品牌、适配器相互独立。"}</span>
        ${op("new","新增"+groupLabel,"","pc-btn primary")}</section>
        <div class="rs-groups">${list.map((g,i)=>{
          const items=members(g);
          return `<section class="pc-box pc-stack">
            <div class="pc-toolbar"><div class="pc-item pc-push"><i>${iconFor(g.icon,roomMode?"home":"grid")}</i><h2>${e(g.name)}</h2></div>
              ${g.enabled===false?badge("已停用","amber"):""}${badge(items.length+" 项","blue")}</div>
            ${g.notes?'<p class="pc-muted">'+text(g.notes)+'</p>':""}
            <div class="rs-members">${items.map(itemRow).join("")||'<p class="pc-muted">暂未分配设备</p>'}</div>
            <div class="pc-toolbar rs-foot">
              ${link("ledger?"+(roomMode?"room":"category")+"="+url(g.id||"none"),roomMode?"查看与分配":"查看台账")}
              <span class="pc-push"></span>${g.id?'<small>排序 '+e(g.sort_order)+'</small>'+op("groupEdit","编辑",i,"pc-link")+(roomMode?op("roomRemove","删除",i,"rs-delete"):""):""}
            </div></section>`;
        }).join("")}</div>`);
    }
    function alias(b){
      form("设置账户别名",`<h3>${e(b.name)}</h3>${nameInput("alias","平台内显示别名",b.alias,false)}
        <p class="pc-muted">别名仅用于识别，不改变厂商账户。留空可清除。不要填写手机号、邮箱、密码或访问凭据。</p>`,
        "保存别名",v=>persist("/brands/"+url(b.id),v,"PATCH","账户别名已更新"));
    }
    const tokenLabel=b=>b.token_status==="authorized"?badge("有效","green"):badge(...authorizationLabel(b.token_status));
    const protocol=b=>Array.isArray(b.protocol)?b.protocol.join(" · "):b.protocol;
    const adapter=b=>Array.isArray(b.adapter)?b.adapter.join(" · "):b.adapter;
    function brandTable(){
      const stats=()=>facts(ctx,[["已识别品牌",brands.length],["在线",brands.filter(b=>b.connection==="online").length],["部分在线",brands.filter(b=>b.connection==="partial").length],
        ["待授权 / 已过期",brands.filter(b=>["required","expired"].includes(b.authorization)).length]]);
      shell(stats()+
        `<section class="pc-box pc-stack"><div class="pc-toolbar"><h2>品牌与账户</h2>
        <input type="search" aria-label="搜索品牌" placeholder="品牌、账户别名、适配器">
        ${select("status",Object.entries(connections).map(([id,[name]])=>({id,name})),null,"全部连接状态")}
        ${act("reset","重置","","pc-btn")}</div>
        <div data-brand-table></div>
        <p class="pc-muted">连接、授权和令牌状态来自已记录的证据。未知表示没有有效样本，不表示设备离线。</p></section>`);
      const q=root.querySelector("input"),state=root.querySelector("select");
      state.setAttribute("aria-label","连接状态");
      function draw(){
        const matched=brands.filter(b=>(!state.value||b.connection===state.value)&&[b.name,b.alias,adapter(b)].join(" ").toLowerCase().includes(q.value.toLowerCase().trim()));
        root.querySelector("[data-brand-table]").innerHTML=matched.length?table(
          ["品牌 / 别名","设备","适配器 / 协议","连接","授权 / 令牌","最近连接","最近同步","操作"],
          matched.map(b=>[
            "<strong>"+e(b.name)+"</strong><small>"+text(b.alias||"未设置别名")+"</small>",e(b.count),
            text(adapter(b))+"<small>"+text(protocol(b))+"</small>",badge(...connectionLabel(b.connection))+(b.error?"<small>"+text(b.error)+"</small>":""),
            badge(...authorizationLabel(b.authorization))+'<small>令牌 '+tokenLabel(b)+"</small>",dt(b.last_connection),dt(b.last_sync),
            actions(link("onboarding?brand="+url(b.id),"接入管理"),op("alias","别名",brands.indexOf(b)))
          ])):'<div class="pc-empty">没有匹配的品牌</div>';
      }
      updateList=()=>{root.querySelector(".rs-main").firstElementChild.outerHTML=stats();draw()};
      q.oninput=state.onchange=draw;
      root.querySelector("[data-rs=reset]").onclick=()=>{q.value="";state.value="";draw()};
      draw();
    }
    function statusUrl(d){
      if(!configure||!readable(d))return "";
      const id=d.device_id;
      if(id.startsWith("ac:"))return "/api/devices/"+url(id.slice(3));
      if(id.startsWith("ezviz:"))return "/api/ezviz";
      return statusDevices.has(id)?"/api/"+url(id):"";
    }
    function verificationLabel(id,r){
      if(!r)return "未返回设备";
      if(r.auth_expired||r.auth_required||r.state==="auth_expired")return "需重新授权";
      if(r.configured===false)return "未配置";
      if(r.cached||r.stale)return "仅有缓存，未确认连接";
      if(r.error)return "通信异常";
      if(id==="tmall"&&Array.isArray(r.devices)&&r.devices.length)
        return "局域网在线 "+r.devices.filter(x=>x.online===true).length+" / "+r.devices.length+"，不代表可控";
      if(id==="purifier"&&r.online!==false&&!purifierOnline(r))return "未确认设备在线";
      const online=id==="ais-light"?r.connected:r.online;
      return online===true?"状态返回在线":online===false?"状态返回离线":"未返回在线状态";
    }
    async function verify(d,button){
      const path=statusUrl(d);
      if(!path||d.removed||!d.enabled||d.available===false)return;
      if(!await ctx.confirm("读取「"+d.name+"」的状态用于检查连接？可能访问厂商服务，不发送控制指令。"))return;
      const output=button.closest("tr").querySelector("[data-verification]");
      output.textContent="正在读取状态…";
      try{
        const value=await get(path);
        const r=path==="/api/ezviz"?value?.cameras?.find(c=>"ezviz:"+c.id===d.device_id):value;
        output.textContent=verificationLabel(d.device_id,r)+" · "+new Date().toLocaleTimeString("zh-CN");
      }catch(err){output.textContent=err.status===403?"权限不足":"无法读取连接状态，请稍后重试"}
    }
    async function discover(){
      if(!configure)return;
      if(!await ctx.confirm("确认在家庭局域网查找空调？可能更新设备发现清单，不会开关空调。"))return;
      const results=await send("/api/discover");
      if(ctx.current()){
        toast(Array.isArray(results)?"发现 "+results.length+" 台，请核对设备清单":"已完成发现，请核对设备清单");
        ctx.refresh();
      }
    }
    function access(d){
      if(!configure||d.removed||!readable(d))return "";
      const target=["oven","hood"].includes(d.device_id)?devices.find(x=>x.device_id==="purifier"):d;
      if(!target||target.hidden||target.removed||!target.enabled||target.available===false)return "";
      if(Object.hasOwn(setupDetails,target.device_id))return link("devices/"+url(target.device_id),setupDetails[target.device_id]);
      if(!setupIds.has(target.device_id))return "";
      return link("devices/"+url(target.device_id)+"?setup=1",target.authorization==="authorized"?"重新授权":"前往授权");
    }
    function onboard(){
      const brand=brands.find(x=>x.id===query.get("brand"))||brands[0];
      if(!brand){shell('<section class="pc-box">没有可使用的适配器。</section>');return}
      const list=inBrand(brand);
      const modes=[...new Set([brand.setup,...list.map(d=>d.setup)].filter(x=>Object.hasOwn(methods,x)))];
      const choice=modes.includes(query.get("method"))?query.get("method"):"";
      const current=choice?list.filter(d=>(d.setup||brand.setup)===choice):list;
      const section=choice||brand.setup;
      const guidance={qr:"在设备授权面板生成二维码并使用厂商应用扫码，返回后刷新账户状态。",login:"前往对应设备的授权面板完成认证或重新授权。授权后返回此页检查设备。",
        manual:"此适配器仅支持服务端配置文件接入。请管理员配置后刷新，不在网页录入密钥。",configured:"请在设备详情内核对当前接入状态，底层协议由适配器定义。",discovery:"查找局域网内适配器支持的设备，发现后确认名称、房间与分类。"};
      shell(`<section class="pc-box pc-stack"><div class="pc-toolbar"><h2>选择接入服务</h2>
        ${link("brands","管理品牌与账户","pc-btn")}</div><div class="rs-chooser">
        ${field("厂商品牌",select("brand",brands,brand.id,null))}
        ${field("接入方式",select("method",modes.map(id=>({id,name:methods[id]})),choice,"全部方式"))}
        <div class="rs-summary"><strong>${text(adapter(brand))}</strong><small>${text(protocol(brand))}</small></div>
        ${section==="discovery"&&configure?op("discover","发现空调","","pc-btn primary"):""}</div>
        <p class="rs-tint">${configure?e(guidance[section]||"接入方式由对应适配器提供。"):"可以维护现有设备台账。接入、验证连接和重新授权需要设备配置权限。"}</p></section>
        <section class="pc-box pc-stack"><div class="pc-toolbar"><h2>${e(brand.name)} · 账户信息</h2>
          ${op("alias","设置别名",brands.indexOf(brand),"pc-btn")}</div>
          <dl class="rs-dl">${[["别名",text(brand.alias||"未设置")],["关联设备",e(brand.count)],["授权",badge(...authorizationLabel(brand.authorization))],["令牌",tokenLabel(brand)],["最近连接",dt(brand.last_connection)],["最近同步",dt(brand.last_sync)]].map(([k,v])=>"<div><dt>"+k+"</dt><dd>"+v+"</dd></div>").join("")}</dl>
          ${brand.error?'<p class="rs-warning">'+text(brand.error)+"</p>":""}</section>
        <section class="pc-box pc-stack"><div class="pc-toolbar"><h2>检查连接与登记</h2>${link("ledger","查看台账","pc-btn")}</div>
          ${current.length?table(["设备","接入方式","连接","授权","登记状态","操作"],current.map(d=>{
            const i=devices.indexOf(d);
            return [title(d),e(methods[d.setup||brand.setup]||"适配器配置")+"<small>"+text(protocol(d))+"</small>",
              badge(...connectionLabel(d.connection))+'<small data-verification role="status">'+(d.error?text(d.error):"")+"</small>",
              badge(...authorizationLabel(d.authorization)),state(d),
              actions(statusUrl(d)&&!d.removed&&d.enabled&&d.available!==false?op("verify","验证连接",i):"",access(d),editButton(d,i,"调整归属"))];
          })):'<div class="pc-empty">此接入方式尚无设备。完成配置或发现后，请刷新。</div>'}
          <p class="pc-muted">验证仅读取设备状态；登记仅关联适配器已有的设备及能力，不会创建虚拟设备或写入厂商凭据。</p></section>`);
      root.querySelector("[name=brand]").onchange=ev=>ctx.go("onboarding?brand="+url(ev.target.value));
      root.querySelector("[name=method]").onchange=ev=>ctx.go("onboarding?brand="+url(brand.id)+(ev.target.value?"&method="+url(ev.target.value):""));
    }
    const handlers={
      edit:i=>editDevice(devices[i]),register:i=>editDevice(devices[i]),impact:i=>impact(devices[i],false),remove:i=>impact(devices[i],true),
      new:()=>editGroup(),groupEdit:i=>editGroup(groups[i]),roomRemove:i=>removeRoom(rooms[i]),alias:i=>alias(brands[i]),
      verify:(i,button)=>verify(devices[i],button),discover
    };
    ctx.on(root,"click",async ev=>{
      const button=ev.target.closest("[data-rs]");
      if(!button||button.disabled||!Object.hasOwn(handlers,button.dataset.rs))return;
      const name=button.dataset.rs;
      if(!manage&&name!=="impact")return;
      button.disabled=true;
      try{await handlers[name](Number(button.dataset.i),button)}
      catch(err){if(ctx.current())toast(clean(err.message||"操作未完成"),true)}
      finally{button.disabled=false}
    });
    if(key==="ledger")ledger();
    else if(key==="brands")brandTable();
    else if(key==="onboarding")onboard();
    else organize();
    let digest=JSON.stringify(data),warn=false;
    ctx.live?.watch({
      events:["resource.*",...(key==="ledger"||key==="brands"||key==="onboarding"?["device.*"]:[])],seconds:30,
      run:async({initial,signal,events,manual})=>{
        if(initial&&!manual&&!events.length)return;
        const next=await ctx.live.read(base,{signal});
        const hash=JSON.stringify(next);
        if(signal.aborted||!ctx.current()||hash===digest)return;
        if(writing||hasSelection()||root.querySelector("[data-rs=verify]:disabled,[data-rs=discover]:disabled")||
           document.querySelector("#sheet[open]")||root.querySelector('input[type="checkbox"]:checked')||
           root.contains(document.activeElement)&&!document.activeElement.matches('input[type="search"]')){
          if(!warn)toast("台账有更新，已保留当前操作。结束编辑后可立即同步");
          warn=true;return;
        }
        warn=false;
        digest=hash;
        for(const [values,rows] of [[devices,sorted(next.devices)],[rooms,sorted(next.rooms)],
            [categories,sorted(next.categories)],[brands,next.brands]])values.splice(0,values.length,...rows);
        active.splice(0,active.length,...devices.filter(d=>!d.removed));
        if(updateList)updateList();
        else if(key==="onboarding")onboard();
        else organize();
      }
    });
  }
  for(const key of ["ledger","rooms","categories","brands","onboarding"])pages[key]=resources;
})();
