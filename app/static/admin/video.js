// PC-05: desktop-only camera workspace. One live image per assigned camera, one audio owner.
(() => {
  "use strict";
  const pages = window.AdminPages = window.AdminPages || {};
  const api = "/api/ezviz";
  const esc = SmartHomeUI.escHtml;
  const encode = encodeURIComponent;
  const endpoint = c => api + "/" + encode(c.id);
  const button = (op, label, value = "", disabled = false, style = "") =>
    `<button type="button" class="pc-btn ${style}" data-v="${op}" data-value="${esc(value)}" ${disabled ? "disabled" : ""}>${label}</button>`;
  const options = values => values.map(([v,t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("");
  const online = (ctx,c) => c.online === true ? ctx.badge("在线","green") :
    c.online === false ? ctx.badge("离线","red") : ctx.badge("未知");
  const yes = (v,on="开启",off="关闭") => v === true ? on : v === false ? off : "未知";
  const room = c => c.room || (c.name.includes("客厅") ? "客厅" : c.name.includes("卧") ? "卧室" : "安防");
  const permitted = (ctx, key) => !ctx.can || ctx.can("video."+key);
  function denied(ctx,key){
    if(permitted(ctx,key))return false;
    ctx.root.innerHTML="<div class='pc-box pc-muted'>当前账号未获此项视频权限。</div>";
    return true;
  }
  const privacyUnknown = c => c.privacyInvalidated===true||c.privacy_pending===true||
    c.cloud_linked && c.capabilities?.privacy_mask===true && typeof c.privacy_mask!=="boolean";
  const blocked = c => c.privacy_mask === true || c.pendingPrivacy === true || privacyUnknown(c);
  const text=(el,value)=>{if(el&&el.textContent!==value)el.textContent=value};
  function watchCameras(ctx,cameras,before,patch){
    if(!ctx.live)return new Map();
    const entries=new Map(cameras.map(c=>["ezviz:"+c.id,c]));
    return window.AdminDeviceFeed.feed(ctx,[...entries.keys()],changes=>{
      for(const [id,sample] of changes){
        if(sample.quality==="cached")continue;
        const c=entries.get(id),prior=before?.devices?.[id];
        // A direct user request can be fresher than the snapshot already on
        // hand when it started. Never lower a privacy barrier from that copy.
        if(prior&&before.stream_id===ctx.live.snapshot?.()?.stream_id&&sample.revision<=prior.revision&&
          prior.quality===sample.quality&&sample.state?.privacy_mask!==true&&sample.state?.privacy_mask!==null)continue;
        const update=window.AdminDeviceFeed.merge(id,c,sample);
        if(Object.hasOwn(sample.state||{},"privacy_mask"))update.privacyInvalidated=typeof update.privacy_mask!=="boolean";
        if(update.privacy_mask===true)update.pendingPrivacy=false;
        if(!Object.keys(update).some(k=>k!=="observed_at"&&update[k]!==c[k]))continue;
        const wasBlocked=blocked(c),wasOnline=c.online;
        Object.assign(c,update);
        patch(c,wasBlocked,wasOnline);
      }
    });
  }
  const cameraSwitches = [["privacy_mask","隐私遮蔽","privacy"],["defence","布防","defence"],["indicator_light","指示灯","indicator-light"]];
  function supportsDirection(c,dir){
    const caps=c.capabilities||{};
    if(!c.cloud_linked||c.cloud_online===false||blocked(c)||caps.ptz!==true)return false;
    if(dir==="zoom_in"||dir==="zoom_out")return caps.zoom===true;
    const axes={up:caps.ptz_top_bottom,down:caps.ptz_top_bottom,left:caps.ptz_left_right,right:caps.ptz_left_right};
    return dir.split("_").every(axis=>axes[axis]===true);
  }
  const cameraId = ctx => (ctx.query.get("device") || "").replace(/^ezviz:/,"");
  const missing = "<div class='pc-box pc-muted'>当前未配置摄像头。</div>";
  const fmt = t => Number.isFinite(Date.parse(t)) ? new Date(t).toLocaleString("zh-CN",{timeZone:"Asia/Shanghai",hour12:false}) : "—";
  function stopMedia(media) {
    if (!media) return;
    media.onerror = media.onloadeddata = null;
    media.pause();
    media.removeAttribute("src");
    media.load();
  }
  function listen(ctx, node, action) {
    ctx.on(node, "click", async e => {
      const b = e.target.closest("[data-v]");
      if (!b || b.disabled || !node.contains(b) || !ctx.current()) return;
      try { await action(b.dataset.v, b.dataset.value, b); }
      catch { if (ctx.current()) ctx.toast("操作未确认，请检查设备状态后再试", true); }
    });
  }
  function selectCamera(cams, all = false) {
    const items = cams.map(c => [c.id,c.name]);
    if (all) items.unshift(["","全部摄像头"]);
    return `<select aria-label="摄像头" class="vc-choose">${options(items)}</select>`;
  }
  function shortcuts(ctx,c) {
    const suffix = c ? "?device=" + encode("ezviz:" + c.id) : "";
    return [["playback","录像回放"],["gallery","抓拍相册"],["events","监控事件"]]
      .filter(([path])=>permitted(ctx,path==="gallery"?"capture":path))
      .map(([path,t])=>`<a href="/admin/${path}${suffix}">${t}</a>`).join("");
  }
  pages.video = async ctx => {
    if(denied(ctx,"live"))return;
    const {root, get, send, toast, current, on, icon} = ctx;
    const can = key=>permitted(ctx,key);
    const operation = {sound:"audio",capture:"capture",privacy:"privacy",defence:"settings","indicator-light":"settings",
      settings:"settings",add:"ptz",remove:"ptz",rename:"ptz",move:"ptz"};
    const atStart=ctx.live?.snapshot?.();
    const [state,catalog] = await Promise.all([get(api),ctx.catalog().catch(()=>[])]);
    if (!current()) return;
    const cams = state.cameras || [];
    for(const c of cams){
      const entry=catalog.find(d=>d.device_id==="ezviz:"+c.id);
      if(entry?.room)c.room=entry.room;
    }
    if (!cams.length) {root.innerHTML=missing;return}
    const find = id => cams.find(c=>c.id===id);
    const initial = find(cameraId(ctx)) || cams[0];
    let active=0, layout=1, sound=null, movement=null, speed=1, writing=false,settingsBox=null;
    const slots = [], diagnostics=[];
    function log(event){
      diagnostics.push(new Date().toLocaleTimeString("zh-CN")+" "+event);
      if(diagnostics.length>40)diagnostics.shift();
    }
    root.innerHTML = `<div class="vc-studio">
      <section class="pc-box vc-tree"><div class="vc-head"><h2>摄像头</h2><span>${cams.length} 台</span></div>
        <input type="search" placeholder="搜索设备或房间" aria-label="搜索摄像头">
        <div class="vc-items"></div>
      </section>
      <section class="pc-box vc-monitor">
        <div class="vc-head"><h2>监控画面</h2><div class="vc-layout">
          ${[1,2,4].map(n=>button("layout",`<i class="vc-layout-${n}"></i>${n} 画面`,n)).join("")}</div></div>
        <div class="vc-stage"><div class="vc-grid"></div><div class="vc-player"></div></div>
        <div class="vc-under"><div class="vc-links"></div><label class="vc-retry"><input type="checkbox">断线重连（最多 2 次）</label></div>
        <div class="vc-info" role="status"></div>
      </section>
      <section class="pc-box vc-controls"></section>
    </div>`;
    const q = sel=>root.querySelector(sel);
    const stage=q(".vc-stage"), grid=q(".vc-grid"), controls=q(".vc-controls");
    const retry=q(".vc-retry input");
    on(retry,"change",()=>{
      if(!retry.checked)for(const s of slots)if(s.retry){halt(s);poster(s)}
      player();
    });
    const slot=()=>slots[active], cam=()=>slot().cam;
    function tree(){
      const filter=q(".vc-tree input").value.toLowerCase().trim();
      const rooms = new Map();
      for(const c of cams){
        const name=room(c);
        if (!(name+c.name).toLowerCase().includes(filter)) continue;
        if(!rooms.has(name)) rooms.set(name,[]);
        rooms.get(name).push(c);
      }
      q(".vc-items").innerHTML=Array.from(rooms,([name,list])=>`<div class="vc-group">${esc(name)}</div>
        ${list.map(c=>button("choose",`${icon("camera")}<span>${esc(c.name)}</span>${online(ctx,c)}`,c.id,false,c===cam()?"vc-selected":"")).join("")}`).join("") ||
          "<p class='pc-muted'>无匹配设备</p>";
    }
    on(q(".vc-tree input"),"input",tree);
    function mute(){
      const old=sound;
      sound=null;
      stopMedia(old);
    }
    function halt(s){
      if(s===slot())mute();
      clearTimeout(s.startup);
      clearTimeout(s.retry);
      s.retry=null;
      if(s.img){
        s.img.onload=s.img.onerror=null;
        s.img.removeAttribute("src");
        s.img.remove();
        s.img=null;
      }
      s.zoom=false;
      s.frame.classList.remove("vc-zoom");
    }
    function flags(s){
      const c=s.cam;
      if(!c)return;
      const value=[c.defence===true?"布防中":"",c.sd_card_ok===false?"未检测到存储卡":""].filter(Boolean).join(" · ");
      let node=s.frame.querySelector(".vc-flags");
      if(!value){node?.remove();return}
      if(!node){node=document.createElement("span");node.className="vc-flags";s.frame.append(node)}
      text(node,value);
    }
    function poster(s,error=""){
      const c=s.cam;
      s.frame.innerHTML=`<div class="vc-still">${icon("camera")}
        <span>${!c?"空闲画面":c.pendingPrivacy||privacyUnknown(c)?"隐私状态待核实，请刷新":blocked(c)?"已开启隐私遮蔽":c.online===false?"设备离线":error||"未播放"}</span>
        ${c&&canPlay(c)&&!s.retry?button("start","开始播放",s.number):""}</div>`;
      if(c){
        const tag=document.createElement("span");
        tag.className="vc-name";tag.textContent=c.name;s.frame.append(tag);
        flags(s);
      }
    }
    const canPlay = c => can("live") && !blocked(c) && c.online===true &&
      (c.capabilities?.live_sub===true || c.capabilities?.live_hd===true);
    function assign(index,c) {
      if(!slots[index]){
        const frame=document.createElement("div");
        frame.className="vc-cell";frame.dataset.slot=String(index);
        grid.append(frame);
        slots.push({number:index,frame});
      }
      const s=slots[index];halt(s);s.cam=c;s.info=null;
      s.quality=!c||c.capabilities?.live_sub?"sub":"hd";
      poster(s);
    }
    function play(s,attempt=0){
      const c=s.cam;
      if(!current()||!c||!canPlay(c)||s.img||s.retry||document.hidden)return;
      const img=document.createElement("img");
      img.alt=c.name;
      s.img=img;
      const started=performance.now();
      log("请求播放 · "+(s.quality==="sub"?"流畅":"高清"));
      s.frame.querySelector(".vc-still").textContent="正在连接…";
      s.frame.append(img);
      const fail=()=>{
        if(!current()||s.img!==img)return;
        log("连接失败");halt(s);
        if(retry.checked&&(attempt||!s.frame.querySelector(".vc-still"))&&attempt<2&&!document.hidden&&canPlay(c)){
          s.retry=setTimeout(()=>{
            s.retry=null;
            if(!current()||s.cam!==c)return;
            poster(s);
            if(retry.checked)play(s,attempt+1);
          },2000*(attempt+1));
          poster(s,"正在重连 · "+(attempt+1)+" / 2");
        }else poster(s,"视频不可用，请检查连接");
        player();
      };
      s.startup=setTimeout(fail,15000);
      img.onerror=fail;
      img.onload=()=>{
        if(s.img!==img)return;
        clearTimeout(s.startup);
        if(s.frame.querySelector(".vc-still")){
          log("首帧 "+Math.round(performance.now()-started)+" ms");
          s.frame.querySelector(".vc-still").remove();
          s.frame.querySelector(".vc-name").textContent=c.name+" · 播放中";
          player();
        }
      };
      img.src=endpoint(c)+"/live.mjpeg?quality="+s.quality+"&t="+Date.now();
      player();
    }
    function streamInfo(){
      const s=slot(),c=s.cam,info=s.info;
      const holder=q(".vc-info");
      holder.replaceChildren();
      if(!c||!s.img||!canPlay(c))return;
      holder.innerHTML=button("codec","检测编码","",info?.pending===true)+"<span></span>";
      holder.querySelector("span").textContent=!info?"按需检测视频和音轨信息":info.pending?"检测中…":info.error?"未获取到编码信息":
        [info.video_codec,info.resolution,can("audio")?(info.has_audio===false?"未检测到音轨":info.audio_codec):""]
          .filter(Boolean).map(v=>v==="unknown"?"未知":v).join(" · ");
    }
    async function inspectStream(s){
      const c=s.cam,quality=s.quality,img=s.img;
      if(!img||!canPlay(c)||s.info?.pending||document.hidden)return;
      const pending=s.info={pending:true};
      streamInfo();
      let info;
      try{info=await get(endpoint(c)+"/stream-info?quality="+quality)}catch{}
      if(!current()||s.info!==pending)return;
      s.info=info?.camera_id===c.id&&info.quality===quality?info:{error:true};
      if(s===slot()){
        if(s.info.has_audio===false)mute();
        player();
      }
    }
    function canCapture(c){
      const caps=c?.capabilities||{};
      return can("capture")&&c&&!blocked(c)&&(caps.local_capture===true&&c.online===true||
        caps.cloud_capture===true&&c.cloud_linked&&c.cloud_online!==false);
    }
    function player(){
      const s=slot(), c=cam(), caps=c?.capabilities||{};
      streamInfo();
      const full=document.fullscreenElement===stage;
      q(".vc-player").innerHTML=`${full?button("fullscreen",`<svg viewBox="0 0 24 24" aria-label="退出全屏"><path d="M20 12H4m7-7-7 7 7 7"/></svg>`,"",false,"vc-back"):""}
        ${button("play",s.retry?"取消重连":s.img?"停止":"播放","",!c||!canPlay(c))}
        ${can("audio")?button("sound",sound?"静音":"监听","",!s.img||!caps.audio_listen||s.info?.has_audio===false):""}
        ${button("quality",s.quality==="sub"?"流畅":"高清","",!!s.retry||!caps.live_sub||!caps.live_hd)}
        ${button("zoom",s.zoom?"还原":"放大","",!s.img)}
        ${can("capture")?button("capture","抓拍","",writing||!canCapture(c)):""}
        ${!full?button("fullscreen",icon("expand")+"全屏","",!stage.requestFullscreen):""}`;
    }

    function inspector(){
      const c=cam();
      if(!c){
        controls.innerHTML="<h2>空闲画面</h2><p>从左侧选择一台摄像头。</p>";
        return;
      }
      const caps=c.capabilities||{};
      const ptz=can("ptz")&&c.cloud_linked&&caps.ptz===true;
      const rows=cameraSwitches.filter(([key,,op])=>can(operation[op])&&c.cloud_linked&&caps[key]===true).map(([key,t,op])=>
        `<div class="vc-setting"><span>${t}</span>${button(op,key==="privacy_mask"&&(c.pendingPrivacy||privacyUnknown(c))?"待确认":yes(c[key]),"",writing||typeof c[key]!=="boolean"||!!c.pendingPrivacy||(key==="privacy_mask"&&privacyUnknown(c)),c[key]===true?"vc-active":"")}</div>`);
      const dial=[["up_left","左上",315],["up","上",0],["up_right","右上",45],
        ["left","左",270],["stop","停止云台",0],["right","右",90],
        ["down_left","左下",225],["down","下",180],["down_right","右下",135]];
      const presets=Array.isArray(c.presets)?c.presets:[];
      controls.innerHTML=`<div class="vc-head"><h2>${esc(c.name)}</h2>${online(ctx,c)}</div>
        <div class="vc-details"><span>云端 · ${c.cloud_linked?yes(c.cloud_online,"在线","离线"):"未关联"}</span>${can("settings")?button("settings","设备设置"):""}</div>
        ${rows.join("")}
        <div data-verify ${c.pendingPrivacy||privacyUnknown(c)?"":"hidden"}>${button("verify","重新核实隐私状态","",writing)}</div>
        ${ptz?`<div class="vc-section"><div class="vc-head"><h3>云台控制</h3><select aria-label="转动速度" class="vc-speed">
          ${["低速","中速","高速"].map((t,i)=>`<option value="${i}" ${speed===i?"selected":""}>${t}</option>`).join("")}</select></div>
          <div class="vc-dial">${dial.map(([dir,label,angle])=>`<button type="button" aria-label="${label}" data-dir="${dir}" ${dir!=="stop"&&(writing||!supportsDirection(c,dir))?"disabled":""}>${dir==="stop"?"<i></i>":`<svg style="transform:rotate(${angle}deg)" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg>`}</button>`).join("")}</div>
          ${caps.zoom===true?`<div class="vc-lens">${[["zoom_in","拉近"],["zoom_out","拉远"]].map(([dir,t])=>`<button class="pc-btn" data-dir="${dir}" ${writing||!supportsDirection(c,dir)?"disabled":""}>${t}</button>`).join("")}</div>`:""}
          <div class="vc-tip" role="status">${blocked(c)?"隐私保护中":c.cloud_online===false?"云端离线":!caps.ptz_left_right&&!caps.ptz_top_bottom&&!caps.zoom?"转动方向未确认":"按住操作，松开停止"}</div></div>`:""}
        ${can("ptz")&&c.cloud_linked&&caps.ptz_presets?`<div class="vc-section"><div class="vc-head"><h3>预置点</h3>${button("add","添加","",blocked(c))}</div>
          ${presets.map(p=>`<div class="vc-preset">${button("move",esc(p.name),p.preset_index,blocked(c))}${button("rename","改名",p.preset_index)}${button("remove","删除",p.preset_index)}</div>`).join("")||'<small class="pc-muted">暂无预置点</small>'}</div>`:""}`;
    }
    function sync(){
      for(const s of slots)s.frame.classList.toggle("vc-current",s===slot());
      for(const b of root.querySelectorAll("[data-v=layout]"))b.setAttribute("aria-pressed",String(Number(b.dataset.value)===layout));
      grid.dataset.layout=String(layout);
      q(".vc-links").innerHTML=shortcuts(ctx,cam());
      player();tree();inspector();
    }
    function rememberSelection(){
      const url=new URL(location.href);
      if(cam())url.searchParams.set("device","ezviz:"+cam().id);
      else url.searchParams.delete("device");
      if(layout>1)url.searchParams.set("layout",String(layout));
      else url.searchParams.delete("layout");
      history.replaceState(history.state,"",url);
    }
    function resize(n){
      if(n<layout&&active>=n){
        // Keep the selected stream in the first tile without moving its DOM node.
        const chosen=slot();
        slots.splice(active,1);
        slots.unshift(chosen);
        active=0;
      }
      while(slots.length>n){
        const discarded=slots.pop();halt(discarded);discarded.frame.remove();
      }
      slots.forEach((s,i)=>{
        s.frame.style.order=String(i);s.frame.dataset.slot=String(i);s.number=i;
        const start=s.frame.querySelector("[data-v=start]");
        if(start)start.dataset.value=String(i);
      });
      for(let i=slots.length;i<n;i++)assign(i,cams.find(c=>!slots.some(s=>s.cam===c)));
      layout=n;sync();
    }
    function select(i){
      if(active===i)return;
      stopMove();mute();active=i;sync();rememberSelection();
    }
    function choose(c){
      const existing=slots.findIndex(s=>s.cam===c);
      if(existing!==-1){select(existing);return}
      stopMove();assign(active,c);sync();rememberSelection();
    }
    // A release before the start response must stop the original camera, not the next selection.
    function motionStatus(c,text){
      if(!current()||cam()!==c)return;
      const tip=controls.querySelector(".vc-tip");
      if(tip)tip.textContent=text;
    }
    function stopMove(){
      const m=movement;
      if(!m||m.ending)return;
      m.ending=true;
      clearTimeout(m.latch);
      motionStatus(m.c,"正在提交停止指令…");
      m.ready.catch(()=>{}).then(()=>ctx.request(endpoint(m.c)+"/ptz/stop",{direction:m.dir}))
        .then(()=>motionStatus(m.c,"停止指令已提交，请核实画面"))
        .catch(()=>{if(current())toast("云台停止未确认，请检查设备",true)})
        .finally(()=>{if(movement===m)movement=null});
    }
    function startMove(dir){
      const c=cam();
      if(!c||movement||writing||!current()||document.hidden||!can("ptz")||!supportsDirection(c,dir))return;
      const m=movement={c,dir};
      motionStatus(c,"正在提交云台指令…");
      m.ready=send(endpoint(c)+"/ptz/start",{direction:dir,speed,max_seconds:3});
      m.ready.then(()=>{if(!m.ending)motionStatus(c,"指令已提交，松开停止")})
        .catch(()=>{if(current())toast("云台启动未确认",true);if(movement===m)stopMove()});
      m.latch=setTimeout(stopMove,2800);
    }
    on(controls,"change",e=>{if(e.target.matches(".vc-speed"))speed=Number(e.target.value)});
    on(controls,"pointerdown",e=>{
      const b=e.target.closest("[data-dir]");
      if(e.button!==0||!b||b.disabled||b.dataset.dir==="stop")return;
      e.preventDefault();b.setPointerCapture(e.pointerId);startMove(b.dataset.dir);
    });
    on(controls,"keydown",e=>{
      const dir=e.target.dataset.dir;
      if(dir&&dir!=="stop"&&(e.key===" "||e.key==="Enter")){
        e.preventDefault();if(!e.repeat)startMove(dir);
      }
    });
    on(controls,"keyup",stopMove);
    on(controls,"focusout",stopMove);
    on(controls,"click",e=>{
      if(can("ptz")&&e.target.closest("[data-dir=stop]")){
        if(movement)stopMove();
        else if(cam())send(endpoint(cam())+"/ptz/stop",{}).catch(()=>{if(current())toast("停止未确认",true)});
      }
    });
    for(const event of ["lostpointercapture","pointerup","pointercancel"])on(controls,event,stopMove);
    on(window,"blur",stopMove);
    function stopAll(){
      retry.checked=false;
      stopMove();mute();
      for(const s of slots){halt(s);poster(s)}
      if(current())player();
    }
    on(document,"visibilitychange",()=>{if(document.hidden)stopAll()});
    on(window,"pagehide",stopAll);
    on(document,"fullscreenchange",player);
    ctx.cleanup(()=>{
      stopMove();mute();slots.forEach(halt);
      if(document.fullscreenElement===stage)document.exitFullscreen().catch(()=>{});
    });
    async function readback(c){
      const started=new Map(cursors);
      const data=await get(api+"?force=1");
      if(!current())return;
      for(const latest of data.cameras||[]){
        const prev=find(latest.id);
        if(!prev)continue;
        const id="ezviz:"+prev.id;
        if(started.get(id)!==cursors.get(id)){
          if(latest.privacy_mask!==true)continue;
          prev.privacy_mask=true;
        }else Object.assign(prev,latest);
        if(typeof latest.privacy_mask==="boolean")prev.privacyInvalidated=false;
        if(typeof latest.privacy_mask==="boolean"&&(!prev.pendingPrivacy||latest.privacy_mask===true))prev.pendingPrivacy=false;
        const s=slots.find(s=>s.cam===prev);
        if(s&&(blocked(prev)||!s.img&&!s.retry||!canPlay(prev))){halt(s);poster(s)}
        else if(s)flags(s);
      }
      const result=data.cameras?.find(x=>x.id===c.id);
      if(!result)throw new Error();
      return c;
    }
    async function commit(c,path,body,method="POST"){
      if(writing||!current()||cam()!==c)return;
      const setting=cameraSwitches.find(([, ,op])=>path==="/"+op);
      const key=path.startsWith("/presets")?"ptz":operation[path.slice(1)]||"settings";
      if(!can(key)||blocked(c)&&(key==="ptz"||key==="capture"||path==="/mirror"))return;
      writing=true;
      stopMove();sync();
      toast("正在提交 · "+c.name);
      try {
        const result=await send(endpoint(c)+path,body,method);
        if(!current())return;
        if(!result?.ok)throw new Error();
        if(path==="/capture"){
          if(!result.capture?.id)throw new Error();
          toast("抓拍已保存至相册");return;
        }
        if(path.includes("/presets")&&!path.endsWith("/move")){
          const data=await get(endpoint(c)+"/presets");
          if(!current())return;
          c.presets=data.presets;
          toast("预置点已更新");
        }else{
          toast("指令已发送，等待状态回读");
          const latest=await readback(c);
          if(!current())return;
          if(setting&&latest[setting[0]]===body.enabled&&!c.pendingPrivacy)toast(c.name+" · "+setting[1]+"回读："+yes(body.enabled));
          else toast("平台已受理，设备状态待确认");
        }
      } finally {writing=false;if(current())sync()}
    }
    function preset(c,index){
      const p=c.presets?.find(x=>String(x.preset_index)===index);
      const box=ctx.panel(p?"修改预置点名称":"保存当前位置",`<form class="pc-stack">
        <label class="pc-field">预置点名称<input name="point" required maxlength="32" value="${esc(p?.name)}"></label>
        <button type="submit" class="pc-btn primary">保存</button></form>`);
      box.querySelector("form").onsubmit=async e=>{
        e.preventDefault();
        const name=e.target.elements.point.value.trim();
        if(!name||writing||!current()||cam()!==c)return;
        try{
          await commit(c,p?"/presets/"+encode(index):"/presets",{name},p?"PATCH":"POST");
          if(box.isConnected)ctx.close();
        }catch{if(current())toast("预置点更新未确认，请刷新",true)}
      };
    }

    async function settings(c){
      const allowTemplates=!ctx.can||ctx.can("automation.manage");
      const details=[
        ["设备序列号",c.serial_masked||"—"],["固件",c.firmware||"—"],
        ["无线信号",Number.isFinite(c.signal)?c.signal+"%":"—"],
        ["本地存储卡",yes(c.sd_card_ok,"已检测","未检测")],
        ["云存储",yes(c.cloud_storage_active,"已开通","未开通")],
        ["今日云调用",state.api_calls_today??"—"],
      ];
      const box=ctx.panel("摄像头设置 · "+c.name,`<div class="vc-settings pc-stack">
        <div class="pc-split">${details.map(([label,value])=>`<div>${label}<strong>${esc(value)}</strong></div>`).join("")}</div>
        <details class="vc-stats"><summary>近 7 天云调用统计 · 全部摄像头</summary><div role="status"></div></details>
        ${c.cloud_linked&&c.capabilities?.ptz_mirror?button("mirror","画面中心翻转","",blocked(c)):""}
        ${allowTemplates?'<h3>安防自动化模板</h3><div class="vc-templates">正在读取…</div>':""}
        <details><summary>播放器诊断</summary><pre></pre>${button("copy","复制诊断")}</details>
        </div>`,{wide:true});
      settingsBox={c,box};
      const log=box.querySelector("pre");
      const stats=box.querySelector(".vc-stats");
      stats.ontoggle=async()=>{
        const target=stats.querySelector("div");
        if(!stats.open||target.dataset.loaded||!current()||!can("settings"))return;
        target.dataset.loaded="1";
        target.textContent="正在查询…";
        try{
          const data=await get(api+"/stats?days=6");
          if(!current()||!box.isConnected)return;
          const days=new Map();
          for(const row of data.rows||[]){
            const item=days.get(row.day)||{calls:0,errors:0};
            item.calls+=Number(row.call_count)||0;
            item.errors+=Number(row.error_count)||0;
            days.set(row.day,item);
          }
          target.innerHTML=days.size?`<table><thead><tr><th>日期</th><th>调用次数</th><th>错误次数</th></tr></thead><tbody>${
            Array.from(days,([day,n])=>`<tr><td>${esc(day)}</td><td>${n.calls}</td><td>${n.errors}</td></tr>`).join("")
          }</tbody></table>`:"暂无调用记录";
        }catch{delete target.dataset.loaded;target.textContent="读取失败，请折叠后重试"}
      };
      log.textContent=diagnostics.join("\n")||"暂无播放记录";
      box.querySelector("[data-v=copy]").onclick=async()=>{
        try{await navigator.clipboard.writeText(log.textContent);toast("诊断已复制")}
        catch{toast("复制失败，请手动选择文字",true)}
      };
      const mirror=box.querySelector("[data-v=mirror]");
      if(mirror)mirror.onclick=async()=>{
        if(!await ctx.confirm("确定翻转 "+c.name+" 的画面？"))return;
        try{await commit(c,"/mirror",{command:"center"})}
        catch{if(current())toast("翻转未确认",true)}
      };
      const holder=box.querySelector(".vc-templates");
      if(!holder)return;
      try{
        const data=await get(api+"/templates");
        if(!current()||!box.isConnected)return;
        const templates=(data.templates||[]).filter(t=>t.rule?.actions?.every(a=>
          a.property==="privacy_mask"?can("privacy"):a.property==="capture"?can("capture"):true));
        holder.innerHTML=templates.map((t,i)=>`<div><span><b>${esc(t.name)}</b><small>${esc(t.description)}</small></span>
          ${button("template","添加规则",i,!t.rule)}</div>`).join("")||"暂无安防模板";
        holder.onclick=async e=>{
          const b=e.target.closest("[data-v=template]");
          if(!b||b.disabled||!current()||ctx.can&&!ctx.can("automation.manage"))return;
          const t=templates[Number(b.dataset.value)];
          if(!await ctx.confirm("添加「"+t.name+"」为停用规则？")||!current()||ctx.can&&!ctx.can("automation.manage"))return;
          b.disabled=true;
          try{await send("/api/automations",{...t.rule,enabled:false});if(current())toast("已添加停用规则，请在自动化中心核对")}
          catch{if(current()){b.disabled=false;toast("添加未确认，请核实规则列表",true)}}
        };
      }catch{holder.textContent="暂时无法读取模板"}
    }
    listen(ctx,root,async(op,value)=>{
      const c=cam(),s=slot();
      if(!can(operation[op]||"live"))return;
      if(op==="layout"){stopMove();resize(Number(value));rememberSelection();return}
      if(op==="choose"){choose(find(value));return}
      if(op==="start"){select(Number(value));play(slot());return}
      if(op==="fullscreen"){
        if(document.fullscreenElement===stage)await document.exitFullscreen();
        else {
          if(document.fullscreenElement)await document.exitFullscreen();
          await stage.requestFullscreen();
        }
        return;
      }
      if(!c)return;
      if(op==="verify"){
        if(writing)return;
        writing=true;inspector();
        try{
          await readback(c);
          if(current())toast(c.pendingPrivacy||privacyUnknown(c)?"隐私状态待确认":"隐私遮蔽："+yes(c.privacy_mask));
        }finally{writing=false;if(current())sync()}
      }else if(op==="codec"){
        await inspectStream(s);
      }else if(op==="play"){
        if(s.img||s.retry){halt(s);poster(s);player()}
        else play(s);
      }else if(op==="quality"){
        s.info=null;
        s.quality=s.quality==="hd"?"sub":"hd";
        if(s.img){halt(s);poster(s);play(s)}
        player();
      }else if(op==="sound"){
        if(sound){mute();player();return}
        if(!s.img||!canPlay(c)||!c.capabilities?.audio_listen||s.info?.has_audio===false||document.hidden)return;
        const a=sound=new Audio();
        a.onerror=()=>{
          if(sound!==a)return;
          mute();player();toast("当前声音不可用",true);
        };
        a.src=endpoint(c)+"/live.mp3?t="+Date.now();player();
        try{await a.play()}catch{a.onerror?.()}
      }else if(op==="zoom"){
        s.zoom=s.frame.classList.toggle("vc-zoom");player();
      }else if(op==="settings")await settings(c);
      else if(op==="add"||op==="rename")preset(c,value);
      else if(op==="capture"&&canCapture(c)){
        const source=c.online===true&&c.capabilities.local_capture?"local_rtsp":"cloud";
        await commit(c,"/capture",{source,quality:"hd",note:"手动抓拍"});
      }else if(op==="move"&&!blocked(c))await commit(c,"/presets/"+encode(value)+"/move",{});
      else if(op==="remove"&&await ctx.confirm("删除 "+c.name+" 的该预置点？")){
        await commit(c,"/presets/"+encode(value),{},"DELETE");
      }else if(["privacy","defence","indicator-light"].includes(op)){
        const [field,name]={privacy:["privacy_mask","隐私遮蔽"],defence:["defence","布防"],"indicator-light":["indicator_light","指示灯"]}[op];
        if(writing||typeof c[field]!=="boolean"||c.pendingPrivacy||(op==="privacy"&&privacyUnknown(c))||!c.cloud_linked||!c.capabilities?.[field])return;
        const enabled=!c[field];
        if(!await ctx.confirm("确认"+(enabled?"开启":"关闭")+"「"+c.name+"」的"+name+"？")||!current()||cam()!==c||c[field]!==!enabled)return;
        if(op==="privacy"){
          stopMove();halt(s);c.pendingPrivacy=enabled;poster(s);sync();
        }
        await commit(c,"/"+op,{enabled});
      }
    });
    on(grid,"click",e=>{
      const tile=e.target.closest("[data-slot]");
      if(tile&&!e.target.closest("button"))select(Number(tile.dataset.slot));
    });
    assign(0,initial);
    const preferred=Number(ctx.query.get("layout"));
    resize([2,4].includes(preferred)?preferred:1);
    // Passive updates never enter play(), sync(), stream probes, layout or
    // metadata fetches. Keep the active image, audio, PTZ selection and panel.
    const cursors=watchCameras(ctx,cams,atStart,(c,wasBlocked,wasOnline)=>{
      const s=slots.find(x=>x.cam===c);
      const privacy=blocked(c);
      if(movement?.c===c&&(privacy||c.cloud_online===false))stopMove();
      if(s){
        if(!canPlay(c)&&(s.img||s.retry)){
          halt(s);s.info=null;poster(s);
          if(s===slot())q(".vc-info").replaceChildren();
        }else if(!s.img&&!s.retry&&(wasBlocked!==privacy||wasOnline!==c.online))poster(s);
        else flags(s);
      }
      function badge(node){
        if(!node)return;
        const label=yes(c.online,"在线","离线");
        if(node.textContent===label)return;
        text(node,label);
        node.className="pc-badge "+(c.online===true?"green":c.online===false?"red":"gray");
      }
      const treeRow=[...root.querySelectorAll("[data-v=choose]")].find(x=>x.dataset.value===c.id);
      badge(treeRow?.querySelector(".pc-badge"));
      if(settingsBox?.c===c&&settingsBox.box.isConnected){
        const mirror=settingsBox.box.querySelector("[data-v=mirror]");
        if(mirror)mirror.disabled=privacy;
        const values=settingsBox.box.querySelectorAll(".pc-split strong");
        text(values[3],yes(c.sd_card_ok,"已检测","未检测"));
        text(values[4],yes(c.cloud_storage_active,"已开通","未开通"));
      }
      if(!s||s!==slot())return;
      badge(controls.querySelector(".vc-head .pc-badge"));
      text(controls.querySelector(".vc-details span"),"云端 · "+(c.cloud_linked?yes(c.cloud_online,"在线","离线"):"未关联"));
      const update=(op,disabled,label)=>{
        const btn=q(`[data-v="${op}"]`);
        if(!btn)return;
        if(btn.disabled!==disabled)btn.disabled=disabled;
        if(label)text(btn,label);
        return btn;
      };
      update("play",!canPlay(c),s.retry?"取消重连":s.img?"停止":"播放");
      update("sound",!s.img||!c.capabilities?.audio_listen||s.info?.has_audio===false,sound?"静音":"监听");
      update("zoom",!s.img,s.zoom?"还原":"放大");
      update("capture",writing||!canCapture(c));
      for(const [key,,op] of cameraSwitches){
        const pending=key==="privacy_mask"&&(c.pendingPrivacy||privacyUnknown(c));
        const btn=update(op,writing||typeof c[key]!=="boolean"||!!c.pendingPrivacy||pending,
          pending?"待确认":yes(c[key]));
        btn?.classList.toggle("vc-active",c[key]===true);
      }
      controls.querySelector("[data-verify]").hidden=!(c.pendingPrivacy||privacyUnknown(c));
      for(const b of controls.querySelectorAll("[data-dir]:not([data-dir=stop])"))b.disabled=writing||!supportsDirection(c,b.dataset.dir);
      for(const b of controls.querySelectorAll("[data-v=move],[data-v=add]"))b.disabled=privacy;
      if(!movement||privacy)motionStatus(c,privacy?"隐私保护中":c.cloud_online===false?"云端离线":
        !c.capabilities?.ptz_left_right&&!c.capabilities?.ptz_top_bottom&&!c.capabilities?.zoom?"转动方向未确认":"按住操作，松开停止");
    });
  };

  let decoder;
  function loadHls(){
    if(window.Hls)return Promise.resolve(window.Hls);
    if(!decoder)decoder=new Promise((resolve,reject)=>{
      const script=document.createElement("script");
      script.src="/static/admin/vendor/hls.light.min.js?v=1.7.5";
      script.onload=()=>resolve(window.Hls);
      script.onerror=()=>{decoder=null;script.remove();reject(new Error("解码器不可用"))};
      document.head.append(script);
    });
    return decoder;
  }
  pages.playback = async ctx => {
    if(denied(ctx,"playback"))return;
    const {root,current,on,get,send}=ctx;
    const atStart=ctx.live?.snapshot?.();
    const {cameras=[]}=await get(api);
    if(!current())return;
    if(!cameras.length){root.innerHTML=missing;return}
    const local=new Date(Date.now()+8*3600000).toISOString().slice(0,16);
    const prev=new Date(Date.now()+7*3600000).toISOString().slice(0,16);
    root.innerHTML=`<section class="pc-box vc-playback">
      <form class="pc-stack">
        <h2>录像查询</h2>
        <label class="pc-field">摄像头${selectCamera(cameras)}</label>
        <label class="pc-field">存储位置<select name="source"></select></label>
        <label class="pc-field">开始时间（北京）<input type="datetime-local" name="start" required max="${local}" value="${prev}"></label>
        <label class="pc-field">结束时间（北京）<input type="datetime-local" name="end" required max="${local}" value="${local}"></label>
        <button class="pc-btn primary">查询并回放</button>
        <small class="pc-muted">录像可能包含音频，默认静音。切换摄像头或离开页面将停止播放。</small>
      </form>
      <div class="vc-replay"><video controls playsinline muted preload="none" hidden></video>
        <p role="status"></p></div>
    </section>`;
    const form=root.querySelector("form"), video=root.querySelector("video");
    const select=form.querySelector(".vc-choose"), submit=form.querySelector("button");
    const source=form.elements.source, message=root.querySelector("[role=status]");
    if(cameras.some(c=>c.id===cameraId(ctx)))select.value=cameraId(ctx);
    else select.value=cameras.find(c=>!blocked(c))?.id||cameras[0].id;
    const selected=()=>cameras.find(c=>c.id===select.value);
    const deniedReplay=()=>!selected()?.cloud_linked||!source.value||blocked(selected());
    let seq=0,hls=null;
    function detach(){
      if(hls){const old=hls;hls=null;old.destroy()}
      stopMedia(video);video.hidden=true;video.muted=true;
    }
    function reset(){
      seq++;
      detach();
      const c=cameras.find(x=>x.id===select.value);
      source.innerHTML=options([...(c.sd_card_ok===true&&c.capabilities?.local_playback!==false?[["local","本地存储卡"]]:[]),
        ...(c.cloud_storage_active===true&&c.capabilities?.cloud_playback!==false?[["cloud","萤石云存储"]]:[])]);
      submit.disabled=deniedReplay();
      message.textContent=blocked(c)?"隐私保护中，已暂停回放":submit.disabled?"尚未确认可用的摄像头存储或云端绑定":"请选择时间范围查询录像";
    }
    on(select,"change",reset);
    on(form,"submit",async e=>{
      e.preventDefault();
      if(submit.disabled||deniedReplay()||!permitted(ctx,"playback")||document.hidden)return;
      const start=form.elements.start.value,end=form.elements.end.value;
      if(!start||start>=end){message.textContent="结束时间须晚于开始时间";return}
      const token=++seq;
      submit.disabled=true;
      detach();
      message.textContent="正在查询录像…";
      try{
        const result=await send(api+"/"+encode(select.value)+"/playback",{
          start_time:start.replace("T"," ")+":00",stop_time:end.replace("T"," ")+":00",source:source.value,
        });
        if(!current()||token!==seq||document.hidden||!permitted(ctx,"playback"))return;
        if(!result.url){message.textContent="未返回可播放的录像";return}
        const target=new URL(result.url);
        if(target.protocol!=="https:"||target.username||target.password||target.origin===location.origin){
          message.textContent="未获取安全回放地址";return;
        }
        const fail=()=>{
          if(!current()||token!==seq)return;
          detach();
          message.textContent="录像载入失败，请检查播放权限、地址有效期或浏览器跨域限制";
        };
        const play=()=>{
          if(!current()||token!==seq||video.hidden)return;
          video.play().catch(()=>{if(current()&&token===seq&&!video.hidden)message.textContent="请点击播放器的播放按钮"});
        };
        message.textContent="正在载入…";
        video.hidden=false;
        video.onerror=fail;
        video.onloadeddata=()=>{message.textContent=""};
        if(video.canPlayType("application/vnd.apple.mpegurl")){
          video.src=target.href;play();
        }else{
          const Hls=await loadHls();
          if(!current()||token!==seq)return;
          if(!Hls?.isSupported()){
            detach();message.textContent="浏览器不支持该录像格式";return;
          }
          const player=hls=new Hls({
            maxBufferLength:18,maxMaxBufferLength:36,backBufferLength:10,
            xhrSetup(xhr,url){
              const part=new URL(url);
              if(part.protocol!=="https:"||part.username||part.password||part.origin===location.origin)
                throw new Error("未获授权的媒体来源");
              xhr.withCredentials=false;
            }
          });
          player.on(Hls.Events.ERROR,(_,data)=>{if(hls===player&&data.fatal)fail()});
          player.on(Hls.Events.MANIFEST_PARSED,()=>{if(hls===player)play()});
          player.loadSource(target.href);
          player.attachMedia(video);
        }
      }catch{if(current()&&token===seq){detach();message.textContent="回放查询失败，请核对录像时段及存储状态"}}
      finally{if(current()&&token===seq)submit.disabled=deniedReplay()}
    });
    ctx.cleanup(()=>{seq++;detach()});
    on(window,"pagehide",reset);
    on(document,"visibilitychange",()=>{
      if(document.hidden&&(!video.hidden||submit.disabled&&source.value))reset();
    });
    on(form,"input",e=>{
      if(e.target===select)return;
      seq++;detach();
      submit.disabled=deniedReplay();
      if(!submit.disabled)message.textContent="请选择时间范围查询录像";
    });
    reset();
    watchCameras(ctx,cameras,atStart,(c,wasBlocked)=>{
      if(c!==selected()||blocked(c)===wasBlocked)return;
      if(blocked(c)){seq++;detach()}
      submit.disabled=deniedReplay();
      message.textContent=blocked(c)?"隐私保护中，已暂停回放":"请重新查询录像";
    });
  };

  const captureImage = cap => api+"/captures/"+encode(cap.id)+"/image";
  function viewer(ctx, items, start){
    const box=ctx.panel("抓拍详情",`<div class="vc-viewer"><div class="vc-scroll"><img alt="抓拍详情"></div>
      <div class="pc-toolbar">${button("prev","上一张")}${button("next","下一张")}<span></span>
        ${button("scale","放大")}<a class="pc-btn" download>保存图片</a></div></div>`,{wide:true});
    let index=start;
    const img=box.querySelector("img"),save=box.querySelector("a");
    function show(){
      img.src=captureImage(items[index]);save.href=img.src;
      save.download="capture-"+String(index+1)+".jpg";
      box.querySelector(".pc-toolbar span").textContent=(index+1)+" / "+items.length;
      box.querySelector("[data-v=prev]").disabled=index===0;
      box.querySelector("[data-v=next]").disabled=index===items.length-1;
      img.classList.remove("vc-large");
      box.querySelector("[data-v=scale]").textContent="放大";
    }
    box.onclick=e=>{
      const b=e.target.closest("[data-v]");
      if(!b||b.disabled)return;
      if(b.dataset.v==="scale"){
        b.textContent=img.classList.toggle("vc-large")?"还原":"放大";return;
      }
      index+=b.dataset.v==="next"?1:-1;
      show();
    };
    show();
  }

  function archive(gallery){
    return async ctx=>{
      if(denied(ctx,gallery?"capture":"events"))return;
      const {root,get,send,toast,current,on}=ctx;
      const type=gallery?"captures":"events";
      const limit=gallery?100:200;
      const {cameras=[]}=await get(api);
      if(!current())return;
      root.innerHTML=`<section class="pc-box pc-stack ${gallery?"vc-gallery":"vc-events"}">
        <div class="pc-toolbar">${selectCamera(cameras,true)}
          <input type="search" placeholder="${gallery?"搜索名称或备注":"搜索监控事件"}" aria-label="搜索记录">
          ${gallery?"":`<select class="vc-read" aria-label="状态">${options([["","全部状态"],["unread","未读"],["read","已读"]])}</select>
            ${button("sync","同步事件")}${button("ack-all","全部标为已读")}`}
          <span class="pc-muted">最近 ${limit} 条内筛选</span>
        </div>
        <div class="vc-archive"></div>
        <div class="pc-toolbar vc-pager"><span></span>${button("before","上一页")}${button("after","下一页")}</div>
      </section>`;
      const select=root.querySelector(".vc-choose"), search=root.querySelector("input");
      const filter=root.querySelector(".vc-read"),holder=root.querySelector(".vc-archive");
      if(cameras.some(x=>x.id===cameraId(ctx)))select.value=cameraId(ctx);
      let token=0, page=0, items=[], filtered=[],loading=false,writing=false;
      const size=gallery?12:10;
      function render(){
        const keyword=search.value.trim().toLowerCase();
        filtered=items.filter(row=>[row.camera_name,row.summary,row.note].join(" ").toLowerCase().includes(keyword)&&
          (!filter?.value||Boolean(row.acknowledged)===(filter.value==="read")));
        const max=Math.max(0,Math.ceil(filtered.length/size)-1);
        page=Math.min(max,Math.max(0,page));
        const slice=filtered.slice(page*size,(page+1)*size);
        const index=i=>page*size+i;
        root.querySelector(".vc-pager span").textContent=`共 ${filtered.length} 条 · ${page+1} / ${max+1} 页`;
        root.querySelector("[data-v=before]").disabled=!page;
        root.querySelector("[data-v=after]").disabled=page===max;
        if(!slice.length){holder.innerHTML='<div class="pc-empty">暂无匹配记录</div>';return}
        if(!holder.firstElementChild||holder.querySelector(".pc-empty"))holder.innerHTML=gallery?
          '<div class="vc-thumbs"></div>':'<div class="pc-scroll"><table><thead><tr><th>时间（北京）</th><th>摄像头</th><th>事件内容</th><th>状态</th><th>操作</th></tr></thead><tbody></tbody></table></div>';
        const body=holder.querySelector(gallery?".vc-thumbs":"tbody");
        const rows=new Map([...body.children].map(node=>[node.dataset.item,node]));
        for(const [id,node] of rows)if(!slice.some(x=>String(x.id)===id))node.remove();
        slice.forEach((item,i)=>{
          let node=rows.get(String(item.id));
          if(!node){
            node=document.createElement(gallery?"div":"tr");node.dataset.item=item.id;
            if(gallery)node.innerHTML=`<button type="button" data-v="view">
              <img src="${esc(captureImage(item))}" alt="${esc(item.camera_name)}" loading="lazy"></button>
              <div><span><b>${esc(item.camera_name)}</b><small>${esc(fmt(item.created_at))}</small></span>${button("delete","删除",index(i))}</div>`;
          }
          if(!gallery){
            const value=`<td>${esc(fmt(item.occurred_at))}</td><td>${esc(item.camera_name)}</td><td>${esc(item.summary||"设备事件")}</td>
              <td>${item.acknowledged?ctx.badge("已读"):ctx.badge("未读",item.severity==="warning"?"amber":"blue")}</td>
              <td>${item.acknowledged?"—":button("ack","标为已读")}</td>`;
            if(node.view!==value){node.innerHTML=value;node.view=value}
          }
          for(const b of node.querySelectorAll("[data-v]"))if(b.dataset.value!==String(index(i)))b.dataset.value=index(i);
          if(body.children[i]!==node)body.insertBefore(node,body.children[i]||null);
        });
      }
      async function load(sync=false,passive=false,signal){
        if(!current()||signal?.aborted||passive&&(loading||writing))return;
        loading=true;
        const n=++token;
        const params=new URLSearchParams({limit:String(limit)});
        if(select.value)params.set("camera_id",select.value);
        if(sync)params.set("sync","1");
        if(!passive){items=[];render();holder.textContent="正在读取…"}
        try{
          const data=await get(api+"/"+type+"?"+params);
          if(!current()||n!==token||signal?.aborted||passive&&writing)return;
          const next=data[type];
          if(!Array.isArray(next))throw Error();
          if(passive&&JSON.stringify(items)===JSON.stringify(next))return;
          items=next;render();
        }catch{if(!passive&&current()&&n===token)holder.textContent="读取失败，请刷新页面"}
        finally{if(n===token)loading=false}
      }
      on(select,"change",()=>{page=0;load()});
      on(search,"input",()=>{page=0;render()});
      if(filter)on(filter,"change",()=>{page=0;render()});
      listen(ctx,root,async(op,v,b)=>{
        if(!permitted(ctx,gallery?"capture":"events"))return;
        if(op==="before"||op==="after"){page+=op==="before"?-1:1;render();return}
        if(op==="view"){viewer(ctx,filtered,Number(v));return}
        const id=filtered[Number(v)]?.id;
        if(writing)return;
        writing=true;b.disabled=true;
        try{
          if(op==="sync"){await load(true);return}
          if(op==="delete"&&id){
            if(!await ctx.confirm("删除这张抓拍图片？删除后无法恢复。")||!current())return;
            await send(api+"/captures/"+encode(id),{},"DELETE");
          }else if(op==="ack-all"){
            if(!await ctx.confirm("将所有摄像头的所有事件标为已读？此操作不受筛选条件限制。")||!current())return;
            await send(api+"/events/ack",{});
          }else if(op==="ack"&&id)await send(api+"/events/ack",{event_id:id});
          else return;
          if(current()){toast("记录已更新");await load()}
        }finally{writing=false;b.disabled=false}
      });
      await load();
      // These two list endpoints read the local store. Cloud alarm sync
      // (sync=1) and all camera controls remain explicit user actions.
      if(current())ctx.live?.watch({events:["device.*"],seconds:30,run:({initial,events,signal})=>{
        if(initial||events?.length&&!events.some(e=>String(e.resource_id).startsWith("ezviz:")))return;
        return load(false,true,signal);
      }});
    };
  }
  pages.gallery=archive(true);
  pages.events=archive(false);
})();
