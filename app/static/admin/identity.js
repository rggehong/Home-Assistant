// PC-13 user-facing management console. All permissions and scopes are rechecked by the API.
(() => {
  "use strict";
  const pages=window.AdminPages,base="/api/admin/",url=encodeURIComponent;
  const roles={super:"超级管理员",manager:"家庭管理员",member:"普通家庭成员",guest:"访客",viewer:"只读用户"};
  const rights={
    "device.view":"查看设备","device.control":"控制设备","device.configure":"设备配置","resource.manage":"设备台账与接入",
    "scene.run":"执行场景","automation.manage":"自动化规则","timer.manage":"定时与工作流",
    "data.read":"查看数据","data.export":"导出数据","health.read":"健康数据","system.manage":"系统运维",
    "user.manage":"用户与会话","role.manage":"角色配置","audit.read":"审计查询",
    "video.live":"实时画面","video.playback":"录像回放","video.privacy":"隐私控制","video.ptz":"云台控制",
    "video.audio":"音频访问","video.capture":"抓拍与相册","video.events":"监控事件","video.settings":"摄像头设置",
    "lock.view":"查看智能门锁","lock.manage":"管理智能门锁","lock.remote_unlock":"远程授权开锁"
  };
  const categories={login:"登录与退出",account:"账户与权限",device:"设备操作入口",command:"设备指令",automation:"自动化",schedule:"定时任务",
    scene:"智能场景",camera:"摄像头",lock:"智能门锁",security:"安全事件",export:"数据导出",admin:"平台管理",purifier:"净水机审计"};
  const sources={desktop:"PC 手动",mobile:"手机手动",api:"API 调用",automation:"自动化",automation_exit:"自动化退出",timer:"定时任务",
    scene:"场景",followup:"后续动作",workflow_resume:"工作流恢复",system:"系统",unknown:"未知来源"};
  const results={confirmed:["已确认","green"],accepted:["已受理","blue"],unknown:["未知","gray"],failed:["失败","red"],
    denied:["拒绝","red"],ok:["请求成功","green"],unconfirmed:["未确认","amber"],unchanged:["无需变更","gray"]};
  const pick=(obj,k,fallback="未知")=>Object.hasOwn(obj,k)?obj[k]:fallback;
  const now=()=>Math.floor(Date.now()/1000);
  const shanghai=ts=>Number.isFinite(ts)?new Date((ts+28800)*1000).toISOString().slice(0,19):"";
  const date=ts=>shanghai(ts).replace("T"," ")||"—";
  const parse=str=>str?Date.parse(str+"+08:00")/1000:null;
  const expired=u=>u.expires_at!=null&&u.expires_at<=now();
  const note=text=>'<p class="pc-muted">'+text+'</p>';
  const field=(label,body)=>'<label class="pc-field">'+label+body+'</label>';
  const button=(key,text,i="",style="")=>`<button type="button" class="${style}" data-id-action="${key}" data-index="${i}">${text}</button>`;
  const panel=(heading,body,extra="")=>`<section class="pc-box pc-stack"><div class="pc-toolbar"><h2>${heading}</h2>${extra}</div>${body}</section>`;
  const table=(heads,rows,empty="暂无数据")=>rows.length?`<div class="pc-scroll id-table"><table><thead><tr>${heads.map(h=>"<th>"+h+"</th>").join("")}</tr></thead>
    <tbody>${rows.map(cells=>"<tr>"+cells.map(c=>"<td>"+c+"</td>").join("")+"</tr>").join("")}</tbody></table></div>`:'<div class="pc-empty">'+empty+'</div>';
  function actions(ctx,element,handlers){
    ctx.on(element,"click",async ev=>{
      const b=ev.target.closest("[data-id-action]");
      if(!b||b.disabled||!Object.hasOwn(handlers,b.dataset.idAction))return;
      b.disabled=true;
      try{await handlers[b.dataset.idAction](Number(b.dataset.index),b)}
      catch(err){if(ctx.current())ctx.toast(window.AdminGrid.clean(err.message||"操作未完成"),true)}
      finally{b.disabled=false}
    });
  }
  function form(ctx,heading,body,label,save,wide=false){
    const host=ctx.panel(heading,`<form class="pc-stack id-form" autocomplete="off">${body}
      <div class="pc-toolbar id-buttons">${button("cancel","取消","","pc-btn")}<button class="pc-btn primary" type="submit">${label}</button></div></form>`,
      wide?{wide:true}:{drawer:true});
    const node=host.querySelector("form");
    node.querySelector("[data-id-action=cancel]").onclick=ctx.close;
    node.onsubmit=async ev=>{
      ev.preventDefault();
      const submit=node.querySelector("[type=submit]");
      if(submit.disabled||!ctx.current())return;
      submit.disabled=true;
      try{await save(new FormData(node))}
      catch(err){if(ctx.current())ctx.toast(window.AdminGrid.clean(err.message||"操作未完成"),true)}
      finally{submit.disabled=false}
    };
    return node;
  }

  pages.users=pages.roles=async ctx=>{
    const {root,key,esc:e,badge,toast,principal:me,send}=ctx;
    const directory=await ctx.get(base+"users");
    const {users,sessions,roles:catalog,devices,rooms,scenes}=directory;
    let updateUsers,warned=false;
    if(!ctx.current())return;
    const family=role=>["super","manager"].includes(role);
    const canAssign=role=>me.role==="super"||(!family(role.id)&&role.permissions.every(ctx.can));
    const available=catalog.filter(canAssign);
    const self=u=>u.id===me.id;
    const editable=u=>!self(u)&&u.id!=="legacy"&&available.some(r=>r.id===u.role);
    const roleText=id=>pick(roles,id);
    const sessionRows=u=>sessions.filter(s=>s.user_id===u.id);
    const auditLink=u=>ctx.can("audit.read")?`<a class="pc-link" href="/admin/audit?user=${url(u.username)}&amp;category=login">登录记录</a>`:"";
    const option=(k,text)=>`<option value="${e(k)}">${e(text)}</option>`;
    const status=u=>!u.enabled?badge("停用","gray"):expired(u)?badge("已过期","amber"):badge("启用","green");
    const display=u=>`<strong>${e(u.name)}</strong> ${self(u)?badge("本人","blue"):""}<small>${e(u.username)}</small>`;
    async function write(path,payload,method,question,end=false){
      if(!await ctx.confirm(question)||!ctx.current())return;
      const res=await send(base+path,payload,method);
      if(!ctx.current())return;
      if(res?.ok!==true)return toast("操作尚未确认，请刷新核对",true);
      ctx.close();
      if(end)return ctx.lock(true);
      toast("已更新");ctx.refresh();
    }
    const passwd=()=>'<div class="pc-split">'+["password","repeat"].map((k,i)=>field(i?"确认密码":"新密码",
      `<input type="password" name="${k}" minlength="12" maxlength="128" required autocomplete="new-password">`)).join("")+'</div>'+
      note("密码需 12–128 个字符，大写、小写、数字、特殊字符至少包含三类。");
    const match=v=>{
      if(v.get("password")!==v.get("repeat"))throw Error("两次密码输入不一致");
      return v.get("password");
    };
    function password(u){
      form(ctx,"重置密码",display(u)+passwd(),"重置并注销旧会话",v=>
        write("users/"+url(u.id)+"/password",{password:match(v)},"POST","确认重置「"+u.name+"」的密码并注销该用户的旧会话？"));
    }
    function editUser(u={}){
      const create=!u.id;
      const sections={rooms:["授权房间",rooms],devices:["额外设备",devices],scenes:["可执行场景",scenes]};
      const checks=Object.entries(sections).map(([name,[label,list]])=>`<fieldset><legend>${label}</legend>
        ${list.map(x=>`<label><input type="checkbox" name="${name}" value="${e(x.id)}" ${u[name]?.includes(x.id)?"checked":""}>${e(x.name)}</label>`).join("")||note("暂无可分配项")}</fieldset>`).join("");
      const body=`<div class="pc-split">${field("用户名",`<input name="username" autocomplete="off" pattern="[A-Za-z0-9_.\\-]{3,48}" required maxlength="48" title="3–48 位英文、数字、点、下划线或连字符" value="${e(u.username||"")}">`)}
        ${field("显示名称",`<input name="name" maxlength="64" required value="${e(u.name||"")}">`)}</div>
        ${create?passwd():""}<div class="pc-split">${field("角色",'<select name="role" required>'+available.map(r=>option(r.id,r.name)).join("")+"</select>")}
        ${field("有效期至 · 北京时间",`<input type="datetime-local" name="expires_at" step="1" value="${shanghai(u.expires_at)}">`)}</div>
        <label class="id-check"><input type="checkbox" name="enabled" ${u.enabled!==false?"checked":""}>启用账户</label>
        <p class="pc-muted" data-role-hint></p><div class="id-scope">${checks}</div>`;
      const node=form(ctx,create?"创建用户":"编辑用户",body,create?"创建账户":"保存更改",async v=>{
        const role=v.get("role"),payload={name:v.get("name").trim(),username:v.get("username").trim(),role,
          enabled:v.has("enabled"),expires_at:parse(v.get("expires_at"))};
        for(const [key,[,list]] of Object.entries(sections)){
          const previous=u[key]||[];
          const unavailable=previous.filter(id=>!list.some(x=>x.id===id));
          payload[key]=family(role)?[]:[...v.getAll(key),...unavailable];
        }
        if(!payload.name||payload.username.toLowerCase()==="legacy")throw Error("请填写显示名称，且用户名不能使用保留名称 legacy");
        if(payload.enabled&&payload.expires_at!=null&&payload.expires_at<=now())throw Error("请设置未来的授权截止时间");
        if(create)payload.password=match(v);
        else{
          for(const k of Object.keys(payload)){
            const same=Array.isArray(payload[k])?JSON.stringify([...payload[k]].sort())===JSON.stringify([...(u[k]||[])].sort()):payload[k]===u[k];
            if(same)delete payload[k];
          }
          if(!Object.keys(payload).length)return toast("没有修改");
        }
        const impact=family(role)?"该角色可访问全屋设备。":"请核对设备和场景范围。";
        await write(create?"users":"users/"+url(u.id),payload,create?"POST":"PATCH",
          (create?"创建":"更新")+"「"+(payload.name||u.name)+"」为"+roleText(role)+"？"+impact+(create?"":"原会话可能需要重新登录。"));
      },true);
      const {role,expires_at}=node.elements;
      role.value=u.role||["viewer","member","guest"].find(id=>available.some(r=>r.id===id))||"";
      role.onchange=()=>{
        const k=role.value;
        expires_at.disabled=k==="super";expires_at.required=k==="guest";
        node.querySelector(".id-scope").hidden=family(k);
        node.querySelector("[data-role-hint]").textContent=family(k)?"全屋范围，无需单独授权。超级管理员不设有效期。":
          (k==="guest"?"访客必须设置有效期。":"留空表示不设有效期。")+"房间范围会随设备归属变化；场景仍需具备全部目标设备的操作权限。";
      };
      role.onchange();
    }
    function toggle(u){
      return write("users/"+url(u.id),{enabled:!u.enabled},"PATCH",u.enabled?
        "确认停用「"+u.name+"」？当前会话将失效。":"确认启用「"+u.name+"」？");
    }
    function showSessions(u){
      const rows=sessionRows(u);
      const html=table(["登录时间","到期时间","状态","操作"],rows.map((s,i)=>[date(s.created_at),date(s.expires_at),
        s.current?badge("当前会话","blue"):badge("有效","green"),self(u)||editable(u)||me.role==="super"?button("revoke","注销",i,"pc-btn danger"):"—"]),"没有可管理的会话");
      const host=ctx.panel("会话管理",'<div class="pc-stack">'+display(u)+html+note("仅列出可追踪的有效会话，旧版家庭会话可能不在列表中。")+'</div>',{wide:true});
      actions(ctx,host,{revoke:i=>write("sessions/"+url(rows[i].id),{},"DELETE","确认注销所选会话？"+(rows[i].current?"当前页面将退出登录。":""),rows[i].current)});
    }
    function accounts(){
      const stats=()=>window.AdminGrid.facts(ctx,[["家庭账户",users.length],["有效用户",users.filter(u=>u.enabled&&!expired(u)).length],
        ["已过期",users.filter(expired).length],["有效会话",sessions.length]]);
      root.innerHTML=`<div class="pc-stack" id="adminUsers">${stats()}${panel("用户与授权",'<div data-users></div>'+note("原家庭账户保留原登录方式，不在此更改密码或停用。未分配设备的受限账号没有设备访问范围。"),
        '<input type="search" placeholder="姓名或用户名" aria-label="搜索用户"><select aria-label="筛选角色"><option value="">全部角色</option>'+
        catalog.map(r=>option(r.id,r.name)).join("")+"</select>"+button("new","创建用户","","pc-btn primary"))}</div>`;
      const q=root.querySelector("input"),role=root.querySelector("select");
      function draw(){
        const rows=users.filter(u=>(!role.value||u.role===role.value)&&[u.name,u.username].join(" ").toLowerCase().includes(q.value.trim().toLowerCase()));
        root.querySelector("[data-users]").innerHTML=table(["用户","角色","授权范围","账户状态","有效期至","最近登录","管理"],rows.map(u=>{
          const i=users.indexOf(u);
          const controls=[button("sessions","会话 "+sessionRows(u).length,i),auditLink(u)];
          if(editable(u))controls.push(button("edit","编辑",i),button("password","重置密码",i),button("toggle",u.enabled?"停用":"启用",i,u.enabled?"id-danger":""));
          return [display(u),roleText(u.role),u.all_devices?"全屋":`${u.rooms.length} 房间 · ${u.devices.length} 设备 · ${u.scenes.length} 场景`,
            status(u),u.expires_at?date(u.expires_at):"长期",date(u.last_login),'<div class="pc-toolbar">'+controls.join("")+"</div>"];
        }));
      }
      updateUsers=()=>{root.querySelector("#adminUsers").firstElementChild.outerHTML=stats();draw()};
      q.oninput=role.onchange=draw;
      actions(ctx,root,{new:()=>editUser(),edit:i=>editUser(users[i]),password:i=>password(users[i]),toggle:i=>toggle(users[i]),sessions:i=>showSessions(users[i])});
      draw();
    }
    function permissions(r){
      if(r.id==="super")return;
      const options=r.allowed.map(k=>`<label><input type="checkbox" name="permissions" value="${e(k)}" ${r.permissions.includes(k)?"checked":""}>${pick(rights,k,"尚未识别的权限")}</label>`).join("");
      const host=form(ctx,"配置权限 · "+r.name,note("只显示此角色可用的权限。设备查看是基础权限，导出依赖查询；摄像头画面与抓拍、音频、隐私等分别授权。")+
        '<div class="id-scope"><fieldset><legend>可授予权限</legend>'+options+'</fieldset></div>',"保存角色",async v=>{
          const permissions=v.getAll("permissions");
          if((permissions.length||r.id==="manager")&&!permissions.includes("device.view"))throw Error("请保留基础设备查看权限");
          if(permissions.includes("data.export")&&!permissions.includes("data.read"))throw Error("导出数据必须同时授予查看数据权限");
          if([...permissions].sort().join()===r.permissions.slice().sort().join())return toast("没有修改");
          await write("roles/"+url(r.id),{permissions},"PUT","修改「"+r.name+"」将影响所有该角色账户并注销现有会话，确认保存？");
        });
      const checks=[...host.querySelectorAll("input[name=permissions]")];
      const find=p=>checks.find(x=>x.value===p);
      host.onchange=ev=>{
        const el=ev.target;
        if(el.checked){
          if(find("device.view"))find("device.view").checked=true;
          if(el.value==="data.export"&&find("data.read"))find("data.read").checked=true;
        }else if(el.value==="data.read"&&find("data.export"))find("data.export").checked=false;
        else if(el.value==="device.view"){
          if(r.id==="manager"){el.checked=true;toast("家庭管理员必须保留设备查看权限",true)}
          else checks.forEach(c=>c.checked=false);
        }
      };
    }
    function matrix(initial=true){
      const grants=Object.keys(rights).filter(k=>catalog.some(r=>r.allowed.includes(k)));
      const html='<div class="pc-stack">'+panel("角色及授权边界",table(["角色","默认范围","用户数","已授 / 可授","操作"],catalog.map((r,i)=>[
        "<strong>"+e(r.name)+"</strong>",family(r.id)?"全屋":r.id==="guest"?"指定范围 · 限时":"指定范围",users.filter(u=>u.role===r.id).length,
        r.permissions.length+" / "+r.allowed.length,r.id==="super"?badge("固定权限"):button("permissions","配置权限",i)])))+
        panel("权限矩阵",note("可授表示该角色尚未获此权限；— 表示超出该角色权限上限。房间、设备和场景范围另行分配。")+
          table(["功能",...catalog.map(r=>e(r.name))],grants.map(k=>[rights[k],...catalog.map(r=>r.permissions.includes(k)?badge("已授权","green"):r.allowed.includes(k)?badge("可授"):"—")])),
          ctx.can("user.manage")?'<a class="pc-link" href="/admin/users">管理用户</a>':"")+'</div>';
      if(initial){
        root.innerHTML=html;
        actions(ctx,root,{permissions:i=>permissions(catalog[i])});
      }else{
        const fragment=document.createElement("template");
        fragment.innerHTML=html;
        const tables=fragment.content.querySelectorAll("table");
        root.querySelectorAll("table").forEach((table,i)=>{if(tables[i])table.replaceWith(tables[i])});
      }
    }
    if(key==="users")accounts();else matrix();
    ctx.live?.watch({events:["access.*","resource.*"],seconds:30,run:async({events,initial,manual,signal})=>{
      if(initial&&!manual&&!events.length)return;
      const data=await ctx.live.read(base+"users",{signal});
      if(!ctx.current()||signal.aborted||JSON.stringify(directory)===JSON.stringify(data))return;
      if(document.querySelector("#sheet[open]")||root.querySelector("button:focus")){
        if(!warned)toast("授权数据已更新，已保留当前编辑。关闭弹窗后可同步");
        warned=true;return;
      }
      warned=false;
      for(const k of ["users","sessions","roles","devices","rooms","scenes"])
        directory[k].splice(0,directory[k].length,...data[k]);
      available.splice(0,available.length,...catalog.filter(canAssign));
      if(updateUsers)updateUsers();else matrix(false);
    }});
  };

  pages.audit=async ctx=>{
    const {root,query,esc:e,badge,get,toast}=ctx;
    const {clean}=window.AdminGrid;
    const safe=x=>e(clean(x==null||x===""?"—":x));
    const safeText=x=>/password|secret|token|authorization|cookie|验证码|密码|凭据/i.test(String(x))?"[敏感信息已隐藏]":safe(x);
    const status=r=>badge(...pick(results,r.result,results.unknown));
    const source=k=>pick(sources,k,"其他来源");
    const category=k=>pick(categories,k,"其他操作");
    const available=ctx.can("device.view")?await ctx.catalog().catch(()=>[]):[];
    if(!ctx.current())return;
    const names=new Map(available.map(d=>[d.device_id,d.name]));
    const devName=id=>names.has(id)?safe(names.get(id)):safe(id);
    const input=(label,key,placeholder="")=>field(label,`<input name="${key}" maxlength="128" placeholder="${placeholder}" value="${e(query.get(key)||"")}">`);
    const select=(label,k,m)=>field(label,`<select name="${k}"><option value="">全部</option>${Object.entries(m).map(([id,text])=>
      `<option value="${e(id)}" ${id===query.get(k)?"selected":""}>${e(Array.isArray(text)?text[0]:text)}</option>`).join("")}</select>`);
    const time=(label,k)=>field(label,`<input name="${k}" type="datetime-local" step="1">`);
    const filter=`<form class="pc-stack id-audit-filter"><div class="id-filter">
      ${input("操作用户","user","用户名或用户 ID")}
      ${field("设备",`<input name="device_id" list="id-device-list" maxlength="128" placeholder="设备 ID" value="${e(query.get("device_id")||query.get("device")||"")}">
      <datalist id="id-device-list">${available.map(d=>`<option value="${e(d.device_id)}">${safe(d.name)}</option>`).join("")}</datalist>`)}
      ${select("操作类型","category",categories)}${select("来源","source",sources)}${select("结果","result",results)}
      ${input("关联任务","task","规则、定时或工作流 ID")}${input("操作","action","动作关键词")}
      ${time("开始 · 北京时间","start")}${time("截止 · 不含此刻","end")}</div>
      <div class="pc-toolbar"><button class="pc-btn primary" type="submit">查询</button>${button("reset","重置","","pc-btn")}
      ${button("today","最近 24 小时","","pc-btn")}${button("week","最近 7 天","","pc-btn")}
      <span class="pc-push"></span>${ctx.can("data.export")?button("export","导出 CSV","","pc-btn"):""}</div></form>`;
    root.innerHTML='<div id="adminAudit" class="pc-stack">'+panel("审计查询",filter)+'<div data-results aria-live="polite"></div></div>';
    const form=root.querySelector("form"),host=root.querySelector("[data-results]");
    let rows=[],cursor=0,run=0,active=null;
    const elapsed=r=>Number.isFinite(r.duration_ms)?Math.round(r.duration_ms)+" ms":"—";
    const hints={power:"电源",mode:"模式",temperature:"温度",on:"开关",heating:"允许加热",heating_enabled:"允许加热",
      hot_water_temperature:"水温",current_temperature:"实测温度",target_temperature:"目标温度",brightness:"亮度",
      electric_power:"功率",energy_kwh:"累计电量",light:"照明",privacy_mask:"隐私遮蔽",online:"在线",clean_tds:"净水 TDS",
      raw_tds:"原水 TDS",preheat:"预热",battery:"电量",volume:"音量",mute:"静音",fault:"异常",burning:"燃烧",looping:"循环",
      heater_running:"加热器运行",water_c:"水温",keep_warm:"保温",refill:"补水",defence:"布防",target_c:"目标温度",
      command:"设备指令",login:"登录",logout:"退出登录",control:"控制",set:"设置",create:"创建",update:"更新",delete:"删除",
      "POST /api/auth/login":"账号登录","POST /api/auth/logout":"退出登录","POST /api/admin/users":"创建用户",
      "PATCH /api/admin/users/{user_id}":"修改用户","POST /api/admin/users/{user_id}/password":"重置密码",
      "DELETE /api/admin/sessions/{session_id}":"注销会话","PUT /api/admin/roles/{role_id}":"角色授权",
      "GET /api/admin/audit.csv":"导出审计记录","GET /api/admin/analytics/history.csv":"导出历史数据"};
    const action=k=>String(k||"").split(":").map(x=>pick(hints,x,safeText(x))).join(" · ");
    const facts=obj=>'<dl class="id-details">'+Object.entries(obj).map(([k,v])=>"<div><dt>"+k+"</dt><dd>"+v+"</dd></div>").join("")+'</dl>';
    const display=obj=>obj&&Object.keys(obj).length?facts(Object.fromEntries(Object.entries(obj).map(([k,v])=>[
      action(k),/password|secret|token|cookie|credential|auth|code|密码|验证码/i.test(k)?"[敏感信息已隐藏]":
        typeof v==="boolean"?v?"是":"否":safeText(typeof v==="object"?JSON.stringify(v):v)]))):note("无可用记录");
    async function detail(i){
      const selected=rows[i];
      const r=await get(base+"audit/"+url(selected.id));
      if(!ctx.current())return;
      const heading=facts({"操作人":safe(r.user),"角色":pick(roles,r.role),"来源":source(r.source),"时间":date(r.at),
        "类型":category(r.category),"操作":action(r.action),"结果":status(r),"耗时":elapsed(r),"状态码":safe(r.status),
        "设备":devName(r.device_id),"设备标识":safe(r.device_id),"失败原因":safeText(r.failure),"请求 ID":safe(r.request_id),
        "指令 ID":safe(r.command_id),"规则 ID":safe(r.rule_id),"定时 ID":safe(r.timer_id),"工作流 ID":safe(r.workflow_id),
        "任务 ID":safe(r.task_id),"场景 ID":safe(r.scene_id),"尝试次数":safe(r.attempts),"原始安全审计":r.native_result?status({result:r.native_result}):"—"});
      const timeline=table(["时间","来源","类型","操作","结果","耗时"],(r.timeline||[]).map(x=>
        [date(x.at),source(x.source),category(x.category),action(x.action),status(x),elapsed(x)]),"无同一请求或指令的关联记录");
      const evidence=table(["时间","观测属性","数值","来源","质量"],(r.states||[]).map(x=>[
        date(x.at),action(x.capability),safeText(x.value)+" "+safe(x.unit||" "),
        pick({lan:"局域网",cloud:"厂商云",event:"事件",cache:"缓存"},x.source,"其他"),
        pick({measured:"实测",cached:"缓存",derived:"推导",estimated:"估算",missing:"缺失"},x.quality)]),"暂无相邻状态数据");
      ctx.panel("操作详情",`<div class="id-audit-detail pc-stack">${heading}
        <h3>已脱敏参数</h3>${display(r.params)}
        <div class="pc-split"><div><h3>执行前状态</h3>${display(r.before)}</div><div><h3>执行后状态</h3>${display(r.after)}</div></div>
        <h3>执行时间线</h3>${note("仅按请求 ID 或指令 ID 关联。请求成功或已受理不表示物理动作已完成。")}${timeline}
        <h3>相邻设备观测</h3>${note("操作前后 2 分钟内的独立状态样本，最多显示 80 条。仅时间邻近，不代表由此指令触发。")}${evidence}</div>`,{wide:true});
    }
    function criteria(){
      const values=new FormData(form),params=new URLSearchParams();
      for(const [k,v] of values)if(v.trim())params.set(k,k==="start"||k==="end"?parse(v):v.trim());
      if(params.has("start")&&params.has("end")&&Number(params.get("start"))>=Number(params.get("end")))throw Error("截止时间必须晚于开始时间");
      return params;
    }
    let lastPage="",busy=false;
    const updates=document.createElement("button");
    updates.hidden=true;updates.className="pc-btn";updates.textContent="有新审计记录 · 查看第一页";
    updates.onclick=()=>load(0,active);host.before(updates);
    async function load(offset=0,params=criteria(),background=null){
      const id=++run;
      busy=true;
      if(!background)host.innerHTML='<section class="pc-box pc-muted">正在读取审计记录…</section>';
      const request=new URLSearchParams(params);
      request.set("limit",50);request.set("offset",Math.max(0,offset));
      try{
        const path=base+"audit?"+request;
        const data=await (background?ctx.live.read(path,{signal:background}):get(path));
        if(!ctx.current()||run!==id||background?.aborted)return;
        const fingerprint=JSON.stringify(data);
        if(background&&fingerprint===lastPage)return;
        if(background&&(offset>0||host.contains(document.activeElement)||document.querySelector("#sheet[open]"))){
          updates.hidden=false;return;
        }
        updates.hidden=true;lastPage=fingerprint;
        active=params;cursor=data.offset;rows=data.items;
        const list=table(["时间","用户","类型 / 操作","设备","来源","结果","耗时","详情"],rows.map((r,i)=>[
          date(r.at),safe(r.user),category(r.category)+"<small>"+action(r.action)+"</small>",devName(r.device_id),
          source(r.source),status(r),elapsed(r),button("detail","查看",i)]),"没有匹配的审计记录");
        const more='<div class="pc-toolbar"><span class="pc-push pc-muted">共 '+e(data.total)+' 条 · 第 '+(Math.floor(cursor/50)+1)+" 页</span>"+
          (cursor?button("prev","上一页","","pc-btn"):"")+(data.more?button("next","下一页","","pc-btn"):"")+"</div>";
        host.innerHTML=panel("操作记录",note("北京时间 · 入口请求与设备指令分别记录，未确认的指令不能判为成功。")+
          (data.journal_available===false?note("净水机原始安全审计暂不可用，以下结果可能不完整。"):"")+list+more);
      }catch(err){if(background)throw err;if(ctx.current()&&run===id)host.innerHTML='<div class="pc-box" role="alert">'+safeText(err.message)+"</div>"}
      finally{if(id===run)busy=false}
    }
    async function download(){
      if(!ctx.can("data.export")||!await ctx.confirm("导出当前筛选的审计记录？请妥善保管导出文件。"))return;
      const params=criteria();
      const abort=new AbortController();
      const stop=()=>abort.abort();
      const timer=setTimeout(stop,45000);
      ctx.signal.addEventListener("abort",stop,{once:true});
      try{
        const response=await fetch(base+"audit.csv?"+params,{credentials:"same-origin",redirect:"error",cache:"no-store",signal:abort.signal,
          headers:{"X-Control-Surface":"desktop"}});
        if(response.status===401)return ctx.lock();
        if(!response.ok||!response.headers.get("content-type")?.startsWith("text/csv"))throw Error(response.status===422?"最多导出 10000 条，请缩小查询范围":"导出未完成，请核对权限");
        const blob=await response.blob();
        if(!ctx.current())return;
        const a=document.createElement("a");
        a.href=URL.createObjectURL(blob);a.download="audit-"+date(now()).slice(0,10)+".csv";
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
      }finally{clearTimeout(timer);ctx.signal.removeEventListener("abort",stop)}
    }
    function preset(days){
      const end=now()+1;
      form.elements.start.value=shanghai(end-days*86400);
      form.elements.end.value=shanghai(end);
      return load();
    }
    form.onsubmit=ev=>{ev.preventDefault();try{load(0,criteria())}catch(err){toast(err.message,true)}};
    actions(ctx,root,{reset:()=>ctx.go("audit"),detail,export:download,today:()=>preset(1),week:()=>preset(7),
      prev:()=>load(cursor-50,active),next:()=>load(cursor+50,active)});
    await load();
    ctx.live?.watch({events:["audit.*"],seconds:30,run:({initial,events,manual,signal})=>{
      if(!busy&&active&&(!initial||events.length||manual))return load(cursor,active,signal);
    }});
  };
})();
