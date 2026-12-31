// PC-12: only the local observation store is queried. No polling device adapters.
(() => {
  "use strict";
  const api="/api/admin/analytics";
  const labels={
    power:"电源",online:"在线状态",fault:"设备异常",current_temperature:"当前温度",target_temperature:"目标温度",
    mode:"运行模式",burning:"燃烧状态",looping:"循环状态",preheat:"预热",heating_enabled:"允许加热",
    hot_water_temperature:"热水温度",clean_tds:"净水 TDS",raw_tds:"原水 TDS",filter_life:"滤芯寿命",composite_filter:"复合滤芯",ro_filter:"RO 滤芯",water_today:"今日用水量",
    electric_power:"实时功率",energy_kwh:"累计电量",temperature:"温度",battery:"电池电量",cleaning_time:"清扫时间",
    cleaned_area:"清扫面积",main_brush_left:"主刷剩余",side_brush_left:"边刷剩余",filter_left:"滤网剩余",
    light:"照明",brightness:"亮度",wind_speed:"风速",volume:"音量",mute:"静音"
  };
  const sources={lan:"局域网读取",cloud:"厂商云查询",cache:"缓存",event:"事件上报",derived:"计算推导"};
  const quality={measured:["实测","green"],cached:["缓存","gray"],estimated:["估算","amber"],derived:["推导","blue"],
    mixed:["实测 + 估算","blue"],missing:["缺失","gray"]};
  const grains={raw:"原始记录",hour:"小时汇总",day:"按日汇总",week:"按周汇总",month:"按月汇总"};
  const pick=(map,key,other)=>Object.hasOwn(map,key)?map[key]:other;
  const metric=k=>pick(labels,k,"其他指标");
  const qualityOf=k=>pick(quality,k,["未知","gray"]);
  const num=Number.isFinite;
  const fmt=(n,unit="",digits=3)=>num(n)?String(Number(n.toFixed(digits)))+unit:"—";
  const local=ts=>new Date((ts+28800)*1000).toISOString().slice(0,19);
  const date=ts=>num(ts)?local(ts).replace("T"," "):"—";
  const parse=s=>Date.parse(s+"+08:00")/1000;
  const stamp=()=>Math.floor(Date.now()/1000);
  const time=seconds=>num(seconds)?Math.floor(seconds/3600)+"时 "+Math.floor(seconds%3600/60)+"分 "+Math.floor(seconds%60)+"秒":"—";
  const empty=label=>'<div class="pc-empty">'+label+'</div>';
  const box=(heading,body,action="")=>'<section class="pc-box pc-stack"><div class="pc-toolbar"><h2>'+heading+'</h2>'+action+'</div>'+body+'</section>';
  const note=txt=>'<p class="pc-muted">'+txt+'</p>';
  const field=(label,body)=>'<label class="pc-field">'+label+body+'</label>';
  const btn=(key,text)=>'<button type="button" class="pc-btn" data-an="'+key+'">'+text+'</button>';
  const modes={auto:"自动",cool:"制冷",dry:"除湿",fan:"送风",heat:"制热"};
  const speeds={auto:"自动",low:"低风",medium_low:"中低风",medium:"中风",medium_high:"中高风",high:"高风"};
  const show=r=>{
    if(["mode","wind_speed"].includes(r.capability)){
      const v=r.last_value??r.value;
      if(v==null)return "—";
      if(r.device_id==="aupu"&&r.capability==="mode")return ["待机","弱暖风","强暖风","吹风","换气","干燥","杀菌除臭"][v]||"其他模式";
      if(typeof v==="string")return pick(r.capability==="mode"?modes:speeds,v.toLowerCase(),/[\u4e00-\u9fa5]/.test(v)?v:"未识别状态");
      return r.capability==="mode"?"其他模式":v===0?"停止":v+" 档";
    }
    if(typeof r.value==="boolean"){
      if(r.capability==="online")return r.value?"在线":"离线";
      if(r.capability==="fault")return r.value?"异常":"正常";
      return r.value?"开启":"关闭";
    }
    return r.value==null?"—":(num(r.average)?fmt(r.average,"",6):String(r.value))+(r.unit?" "+r.unit:"");
  };
  const colors=["--pc-brand","--sem-water-fill","--sem-heat-fill","--sem-security-fill","--sem-light-fill","--sem-cool-fill"];
  const color=i=>"var("+colors[i%colors.length]+")";

  // Coordinates use observation time, not sample index. Never substitute zero for a missing sample.
  function _niceBounds(min,max,bars){
    if(!isFinite(min)||!isFinite(max))return{min:0,max:1,ticks:[0,1]};
    if(min===max){
      const pad=min===0?1:Math.abs(min)*0.15||1;
      const lo=bars?0:Math.floor((min-pad)*10)/10;
      const hi=Math.ceil((max+pad)*10)/10;
      return{min:lo,max:hi,ticks:[lo,(lo+hi)/2,hi]};
    }
    const span=max-min;
    const rawStep=span/4;
    const mag=Math.pow(10,Math.floor(Math.log10(rawStep)));
    const norm=rawStep/mag;
    const step=(norm<=1?1:norm<=2?2:norm<=2.5?2.5:norm<=5?5:10)*mag;
    const lo=bars?0:Math.floor(min/step)*step;
    const hi=Math.ceil(max/step)*step;
    const ticks=[];
    for(let v=lo;v<=hi+step*0.001&&ticks.length<8;v+=step)ticks.push(Number(v.toFixed(6)));
    return{min:lo,max:ticks[ticks.length-1],ticks};
  }

  function _timeTicks(from,to){
    const span=Math.max(1,to-from);
    const TZ=28800; // Asia/Shanghai UTC+8
    const candidates=[900,1800,3600,7200,10800,14400,21600,43200,86400,172800,259200,604800];
    let step=candidates[candidates.length-1];
    for(const c of candidates){
      if(span/c<=9){step=c;break}
    }
    const first=Math.ceil((from+TZ)/step)*step-TZ;
    const ticks=[];
    for(let t=first;t<=to&&ticks.length<12;t+=step){
      const d=new Date((t+TZ)*1000);
      const mm=String(d.getUTCMonth()+1).padStart(2,"0");
      const dd=String(d.getUTCDate()).padStart(2,"0");
      const hh=String(d.getUTCHours()).padStart(2,"0");
      const mi=String(d.getUTCMinutes()).padStart(2,"0");
      let label;
      if(step>=86400)label=`${mm}-${dd}`;
      else if(hh==="00"&&mi==="00")label=`${mm}-${dd} 00:00`;
      else if(ticks.length===0&&span>43200)label=`${mm}-${dd} ${hh}:${mi}`;
      else label=`${hh}:${mi}`;
      ticks.push({t,label});
    }
    if(ticks.length<2){
      ticks.length=0;
      ticks.push({t:from,label:date(from).slice(5,16)});
      if(to!==from)ticks.push({t:to,label:date(to).slice(5,16)});
    }
    return ticks;
  }

  // Monotone cubic Hermite spline (Fritsch-Carlson): smooth curves with zero overshoot.
  function _smoothPath(pts){
    if(pts.length===0)return"";
    if(pts.length===1)return`M${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
    if(pts.length===2)return`M${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)} L${pts[1].x.toFixed(1)} ${pts[1].y.toFixed(1)}`;
    const n=pts.length;
    const dx=[],dy=[],m=[];
    for(let i=0;i<n-1;i++){
      dx[i]=pts[i+1].x-pts[i].x;
      dy[i]=pts[i+1].y-pts[i].y;
      m[i]=dx[i]>0.001?dy[i]/dx[i]:0;
    }
    const tang=[m[0]];
    for(let i=1;i<n-1;i++){
      if(m[i-1]*m[i]<=0)tang[i]=0;
      else tang[i]=2/(1/m[i-1]+1/m[i]);
    }
    tang[n-1]=m[n-2];
    let d=`M${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
    for(let i=0;i<n-1;i++){
      const h=dx[i];
      if(h<=0.001){d+=` L${pts[i+1].x.toFixed(1)} ${pts[i+1].y.toFixed(1)}`;continue}
      const c1x=pts[i].x+h/3,c1y=pts[i].y+(h/3)*tang[i];
      const c2x=pts[i+1].x-h/3,c2y=pts[i+1].y-(h/3)*tang[i+1];
      d+=` C${c1x.toFixed(1)} ${c1y.toFixed(1)},${c2x.toFixed(1)} ${c2y.toFixed(1)},${pts[i+1].x.toFixed(1)} ${pts[i+1].y.toFixed(1)}`;
    }
    return d;
  }

  let _chartUid=0;
  function chart(e,series,unit,bars=false){
    const samples=series.flatMap(s=>s.data).filter(p=>num(p.y)&&num(p.t));
    if(!samples.length)return empty("暂无可绘制的有效数值");
    let rawMin=bars?0:Infinity,rawMax=-Infinity,from=Infinity,to=-Infinity;
    for(const s of series)for(const p of s.data)if(num(p.t)){
      from=Math.min(from,p.t);to=Math.max(to,p.t);
      if(num(p.y)){rawMin=Math.min(rawMin,p.y);rawMax=Math.max(rawMax,p.y)}
    }
    const W=1120,H=272,L=56,R=1096,T=18,B=232,PW=R-L,PH=B-T;
    const yb=_niceBounds(rawMin,rawMax,bars);
    const x=t=>to===from?(L+PW/2):L+PW*(t-from)/(to-from);
    const y=n=>yb.max===yb.min?(bars?B:T+PH/2):B-PH*(n-yb.min)/(yb.max-yb.min);

    const yGrid=yb.ticks.map((n,idx)=>{
      const yy=y(n).toFixed(1);
      const cls=idx===0?' class="an-axis-base"':' class="an-grid-h"';
      return `<line${cls} x1="${L}" x2="${R}" y1="${yy}" y2="${yy}"/><text x="${L-10}" y="${(y(n)+4).toFixed(1)}" text-anchor="end">${fmt(n)}</text>`;
    }).join("");

    const xTicks=_timeTicks(from,to);
    const xGrid=xTicks.map((tk,idx)=>{
      const xx=x(tk.t).toFixed(1);
      const anchor=xx<L+42?"start":(xx>R-42?"end":"middle");
      return `<line class="an-grid-v" x1="${xx}" x2="${xx}" y1="${T}" y2="${B}"/><text class="an-xtick" x="${xx}" y="${B+22}" text-anchor="${anchor}">${e(tk.label)}</text>`;
    }).join("");

    const uid=++_chartUid;
    let defs="";
    const showArea=!bars&&series.length<=4;
    const lines=series.map(({name,data},i)=>{
      const col=color(i);
      const gradId=`anGrad_${uid}_${i}`;
      if(showArea){
        defs+=`<linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="${col}" stop-opacity="0.16"/><stop offset="100%" stop-color="${col}" stop-opacity="0.0"/></linearGradient>`;
      }
      if(bars){
        let rects="";
        const width=Math.min(26,Math.max(4,(PW*0.72)/Math.max(1,data.length)));
        for(const p of data){
          if(!num(p.y)||!num(p.t))continue;
          const a=x(p.t),b=y(p.y);
          const tip="<title>"+e(name+" · "+date(p.t)+" · "+fmt(p.y," "+unit,6)+(p.tag?" · "+p.tag:""))+"</title>";
          rects+=`<rect x="${(a-width/2).toFixed(1)}" width="${width.toFixed(1)}" y="${b.toFixed(1)}" height="${Math.max(1,B-b).toFixed(1)}" rx="3">${tip}</rect>`;
        }
        return `<g style="color:${col}">${rects}</g>`;
      }
      // Split into contiguous segments on null gaps
      const segs=[];
      let cur=[];
      for(const p of data){
        if(!num(p.y)||!num(p.t)){
          if(cur.length){segs.push(cur);cur=[]}
          continue;
        }
        cur.push({x:x(p.t),y:y(p.y),t:p.t,v:p.y,tag:p.tag});
      }
      if(cur.length)segs.push(cur);
      const totalPts=segs.reduce((acc,s)=>acc+s.length,0);
      const showDots=totalPts<=36;
      let body="";
      for(const seg of segs){
        const pathD=_smoothPath(seg);
        if(showArea&&seg.length>=2){
          const areaD=`${pathD} L${seg[seg.length-1].x.toFixed(1)} ${B} L${seg[0].x.toFixed(1)} ${B} Z`;
          body+=`<path d="${areaD}" fill="url(#${gradId})" stroke="none"/>`;
        }
        body+=`<path class="an-line" d="${pathD}" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>`;
        if(showDots){
          for(const pt of seg){
            const tip="<title>"+e(name+" · "+date(pt.t)+" · "+fmt(pt.v," "+unit,6)+(pt.tag?" · "+pt.tag:""))+"</title>";
            body+=`<circle cx="${pt.x.toFixed(1)}" cy="${pt.y.toFixed(1)}" r="3.2">${tip}</circle>`;
          }
        }
      }
      // Highlight latest point with a crisp ring
      const lastSeg=segs[segs.length-1];
      if(lastSeg&&lastSeg.length){
        const lp=lastSeg[lastSeg.length-1];
        const tip="<title>"+e(name+" · "+date(lp.t)+" · "+fmt(lp.v," "+unit,6))+"</title>";
        body+=`<circle class="an-last-dot" cx="${lp.x.toFixed(1)}" cy="${lp.y.toFixed(1)}" r="4">${tip}</circle>`;
      }
      return `<g style="color:${col}">${body}</g>`;
    }).join("");

    const legend=series.map((s,i)=>{
      const valid=s.data.filter(p=>num(p.y));
      const latest=valid.length?fmt(valid[valid.length-1].y," "+unit,4):"";
      return `<span><i style="background:${color(i)}"></i>${e(s.name)}${latest?`<em class="an-leg-val">${e(latest)}</em>`:""}</span>`;
    }).join("");

    return `<div class="an-chart" data-an-chart>
      <div class="an-legend">${legend}<span>${e(unit)}</span></div>
      <div class="an-svg-wrap">
        <svg role="img" aria-label="${e(series.map(s=>s.name).join("、"))}趋势，数值见明细" viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
          ${defs?`<defs>${defs}</defs>`:""}
          ${yGrid}${xGrid}${lines}
        </svg>
      </div>
    </div>`;
  }

  async function analytics(ctx){
    const {root,key,query,esc:e,get,send,toast,badge}=ctx;
    const {facts,clean}=window.AdminGrid;
    const live=key==="realtime",history=key==="history",energy=key==="energy",sample=live||history;
    const canExport=ctx.can?.("data.export")!==false;
    const canConfigure=ctx.can?.("system.manage")!==false;
    const catalog=await get(api+"/catalog").catch(err=>{if(err.status!==503)throw err});
    if(!ctx.current())return;
    if(!catalog){root.innerHTML=box("数据中心暂不可用",note("请确认分析数据库已完成迁移。设备控制不受影响。"));return}
    const {devices,capabilities,rooms}=catalog;
    const byId=new Map(devices.map(d=>[d.device_id,d]));
    const device=id=>byId.get(id)||{name:"未登记设备",room:"—"};
    if(query.get("device")&&!byId.has(query.get("device"))){
      root.innerHTML=box("无法查看此设备",note("设备不存在或不在当前可见范围。"),'<a class="pc-link" href="/admin/'+key+'">查看可见设备</a>');
      return;
    }
    const roomName=d=>d.room||"未分配";
    const safe=x=>e(clean(x));
    const name=id=>safe(device(id).name);
    const $=selector=>root.querySelector(selector);
    const options=rows=>rows.map(([id,label])=>`<option value="${e(id)}">${safe(label)}</option>`).join("");
    const select=(label,k,values)=>field(label,`<select name="${k}">${options(values)}</select>`);
    const deviceChecks=devices.map((d,i)=>`<label><input type="checkbox" name="device" value="${i}" ${query.get("device")===d.device_id?"checked":""}>${safe(roomName(d))} · ${safe(d.name)}</label>`).join("");
    const roomList=rooms.map(x=>[x.id,x.name]);
    if(!rooms.some(r=>r.id==="none")&&devices.some(d=>!d.room_id||d.room_id==="none"))roomList.push(["none","未分配"]);
    const now=stamp(),duration=history?86400:604800;
    const dateInput=(label,k,t)=>field(label,`<input name="${k}" type="datetime-local" required step="1" value="${local(t)}">`);
    const gridBar=energy?`<div class="pc-toolbar" data-en-switcher style="margin-bottom:8px">
      <button type="button" class="pc-btn pc-primary" data-en-pane="grid">家庭电网（网上国网）</button>
      <button type="button" class="pc-btn" data-en-pane="devices">已接入设备能耗</button>
    </div><div id="anGridHost"></div>`:"";
    root.innerHTML=`${gridBar}<div class="pc-stack an-page"${energy?' id="anDevicesPane" hidden':""}><form class="pc-box pc-stack an-filter">
      <div class="pc-toolbar an-fields">${select("所属房间","room",[["","全部房间"],...roomList])}
      <details class="an-picker"><summary>设备 · 全部</summary><div>${btn("clear","清空选择")}${deviceChecks||note("暂无设备")}</div></details>
      ${sample?select("设备属性","capability",[["","全部属性"],...capabilities.map(k=>[k,metric(k)])]):""}
      ${history?select("数据粒度","grain",Object.entries(grains)):""}
      ${live?'<label><input type="checkbox" name="auto" checked> 实时更新本地数据</label>':""}
      <span class="pc-push"></span>${canConfigure&&energy?btn("config","电价与计量设置"):canConfigure&&history?btn("config","数据保留策略"):""}
      ${live?'<button class="pc-btn primary">查询</button>':""}</div>
      ${live?"":`<div class="pc-toolbar an-fields">${select("查询区间","range",[["86400","最近 24 小时"],["604800","最近 7 天"],["2592000","最近 30 天"],["0","自定义"]])}
        ${dateInput("开始 · 北京时间","start",now-duration)}${dateInput("截止 · 不含此刻","end",now)}
        <button class="pc-btn primary">查询</button>${btn("reset","重置")}</div>`}
      </form><div class="pc-stack" data-report aria-live="polite"></div></div>`;
    const form=$("form"),report=$("[data-report]");
    const controls=form.elements;
    const checks=[...form.querySelectorAll('[name="device"]')];
    const picker=$(".an-picker");
    function selection(){
      const ids=[];
      checks.forEach((c,i)=>{
        const d=devices[i];
        c.disabled=!!controls.room.value&&controls.room.value!==(d.room_id||"none");
        c.parentElement.hidden=c.disabled;
        if(c.disabled)c.checked=false;
        if(c.checked)ids.push(d.device_id);
      });
      picker.querySelector("summary").textContent=ids.length?"设备 · 已选 "+ids.length:"设备 · 全部";
      return ids;
    }
    picker.onchange=controls.room.onchange=selection;
    ctx.on(document,"click",event=>{if(!picker.contains(event.target))picker.open=false});
    $('[data-an="clear"]').onclick=()=>{checks.forEach(c=>c.checked=false);selection()};
    if(capabilities.includes(query.get("capability"))&&sample)controls.capability.value=query.get("capability");
    if(!live){
      controls.range.value=String(duration);
      controls.range.onchange=()=>{
        const span=Number(controls.range.value),end=stamp();
        if(span){controls.start.value=local(end-span);controls.end.value=local(end)}
      };
      controls.start.oninput=controls.end.oninput=()=>{controls.range.value="0"};
      const start=Number(query.get("start")),end=Number(query.get("end"));
      if(start>0&&end>start&&end<=4102444800){
        controls.range.value="0";controls.start.value=local(start);controls.end.value=local(end);
      }
      $('[data-an="reset"]').onclick=()=>ctx.go(key);
    }
    let version=0,busy=false,lastQuery=null,exportRows=[];
    const dataBadge=x=>badge(...qualityOf(x));
    const exportBtn=()=>canExport&&!history?btn("export","导出 CSV"):"";
    const historyLink=(id,cap="")=>{
      const params=new URLSearchParams({device:id});
      if(cap)params.set("capability",cap);
      if(!live)for(const k of ["start","end"])params.set(k,lastQuery.get(k));
      return `<a class="pc-link" href="/admin/history?${e(params.toString())}">${live?"历史":"原始记录"}</a>`;
    };
    const table=(heads,rows)=>{
      if(!rows.length)return empty("当前范围暂无记录");
      return '<div class="pc-scroll an-table"><table><thead><tr>'+heads.map(t=>"<th>"+t+"</th>").join("")+
        '</tr></thead><tbody>'+rows.map(row=>"<tr>"+row.map(t=>"<td>"+t+"</td>").join("")+"</tr>").join("")+'</tbody></table></div>';
    };
    function addCsv(title,heads,rows){
      if(!canExport||!rows.length)return;
      exportRows.push([title],heads,...rows,[]);
    }
    function saveBlob(blob){
      const a=document.createElement("a");
      a.href=URL.createObjectURL(blob);a.download=key+"-"+date(stamp()).slice(0,10)+".csv";
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
    }
    async function downloadHistory(button){
      if(!canExport||!lastQuery||button.disabled)return;
      const csv=new URLSearchParams(lastQuery),run=version;
      csv.delete("offset");csv.delete("limit");
      button.disabled=true;
      const cancel=new AbortController();
      const timeout=setTimeout(()=>cancel.abort(),45000);
      const abort=()=>cancel.abort();
      ctx.signal.addEventListener("abort",abort,{once:true});
      try{
        const response=await fetch(api+"/history.csv?"+csv,{headers:{"X-Control-Surface":"desktop"},credentials:"same-origin",signal:cancel.signal,redirect:"error",cache:"no-store"});
        if(!response.ok||!response.headers.get("content-type")?.startsWith("text/csv")){
          if(response.status===401)return ctx.refresh();
          throw Error(response.status===422?"请缩短区间或汇总后导出，最多支持 50000 行":response.status===403?"当前账户无导出权限":"未取得有效的 CSV 文件");
        }
        const blob=await response.blob();
        if(ctx.current()&&run===version)saveBlob(blob);
      }catch(err){
        if(ctx.current())toast(err.name==="AbortError"?"导出超时，请缩短区间":clean(err.message),true);
      }finally{
        clearTimeout(timeout);ctx.signal.removeEventListener("abort",abort);button.disabled=false;
      }
    }
    async function download(button){
      if(!canExport||!exportRows.length)return toast("暂无可导出数据",true);
      const rows=exportRows,run=version;
      button.disabled=true;
      try{
        await ctx.logExport?.(key);
        if(!ctx.current()||run!==version)return;
        const cell=x=>{
          let s=x==null?"":String(x);
          if(typeof x==="string"&&/^(?:[\t\r\n]|[\s\x00-\x1f]*[=+@＝＋＠－-])/.test(s))s="'"+s;
          return '"'+s.replaceAll('"','""')+'"';
        };
        const blob=new Blob(["\ufeff",rows.map(r=>r.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"});
        saveBlob(blob);
      }catch{toast("导出未完成，请核对权限",true)}finally{button.disabled=false}
    }
    function measurements(data,params){
      const items=data.items,agg=history&&data.grain!=="raw";
      const heads=["设备","房间","属性",agg?"均值 / 末值":"观测值",...(agg?["最小","最大","样本"]:[]),
        agg?"统计起点":"观测时间","接收时间","来源","质量"];
      const rows=items.map(r=>[name(r.device_id),safe(roomName(device(r.device_id))),metric(r.capability),
        "<strong>"+safe(show(r))+"</strong>",...(agg?[fmt(r.minimum),fmt(r.maximum),fmt(r.n)]:[]),date(r.observed_at),date(r.received_at),
        pick(sources,r.source,agg?"分时聚合":"未标明"),dataBadge(r.quality),historyLink(r.device_id,r.capability)]);
      if(live){
        addCsv("本地最新记录 · 北京时间",heads,items.map(r=>[device(r.device_id).name,roomName(device(r.device_id)),
          metric(r.capability),show(r),date(r.observed_at),date(r.received_at),pick(sources,r.source,"未标明"),qualityOf(r.quality)[0]]));
        const counts=facts(ctx,[["有记录的设备",new Set(items.map(r=>r.device_id)).size],["最近属性值",items.length],
          ["实测",items.filter(r=>r.quality==="measured").length],["缓存 / 缺失",items.filter(r=>["cached","missing"].includes(r.quality)).length]]);
        return counts+box("最新观测 · 北京时间",note("仅查询本地最近一次观测。请核对时间，历史读数不代表设备当前在线；允许加热不代表正在加热。")+
          table([...heads,"追溯"],rows),exportBtn());
      }
      const offset=Number(params.get("offset")||0);
      const dl=canExport&&items.length?btn("export","导出 CSV"):"";
      const plots=new Map();
      for(const r of items){
        if(["mode","wind_speed"].includes(r.capability))continue;
        const group=r.capability+"|"+(r.unit||"");
        if(!plots.has(group))plots.set(group,{label:metric(r.capability),unit:r.unit||"",series:new Map()});
        const map=plots.get(group).series;
        if(!map.has(r.device_id))map.set(r.device_id,{name:device(r.device_id).name,data:[]});
        const value=typeof r.value==="boolean"?Number(r.value):r.value;
        map.get(r.device_id).data.push({t:r.observed_at,y:value,tag:qualityOf(r.quality)[0]});
      }
      const chartList=[...plots.values()].filter(p=>[...p.series.values()].some(s=>s.data.some(d=>num(d.y))));
      let trends="";
      if(chartList.length){
        const controls=`<select aria-label="对比属性" data-plot>${options(chartList.map((p,i)=>[i,p.label+" "+p.unit]))}</select>`;
        const truncHint=data.more?` 当前区间原始记录超过单批上限，仅展示前 ${items.length} 条；可筛选单个属性或切换「按小时聚合」查看完整区间。`:"";
        trends=box("同类指标对比",'<div data-trend></div>'+note("按观测时间展示本批数据，折线只连接样本，不补算缺失值。开关类 1 表示是，0 表示否。"+truncHint),controls);
      }
      const page=offset||data.more?`<div class="pc-toolbar">${offset?btn("prev","上一批"):""}${data.more?btn("next","下一批"):""}</div>`:"";
      const info=(agg?"仅统计实测样本；数值按样本量加权，状态取末值。":"")+
        (items.length?"第 "+(offset+1)+"–"+(offset+items.length)+" 条。":"")+(data.more?"后续仍有记录。":"")+
        (canExport?"CSV 按筛选导出，最多 50000 条。":"");
      const html=trends+box("观测明细 · "+pick(grains,data.grain,"历史记录"),note(info)+table([...heads,"追溯"],rows)+page,dl);
      if(trends)queueMicrotask(()=>{
        const chooser=$("[data-plot]");
        if(!ctx.current()||!chooser)return;
        chooser.onchange=()=>{
          const p=chartList[Number(chooser.value)];
          $("[data-trend]").innerHTML=chart(e,[...p.series.values()],p.unit);
        };
        chooser.onchange();
      });
      return html;
    }
    const energyValue=m=>fmt(m?.kwh," kWh",5);
    const cost=m=>fmt(m?.cost," 元",4);
    const energyTag=m=>dataBadge(m?.quality||"missing")+(m?.partial?" "+badge("覆盖不全","amber"):"");
    function consumption(data){
      const periods=[["当前总功率",null],["今日",data.today],["昨日",data.yesterday],["本周",data.week],["本月",data.month],["所选区间",data.selected]];
      const totals=periods.map(([label,m])=>`<div class="pc-box"><span class="pc-muted">${label}</span>
        <strong>${m?energyValue(m):fmt(data.current_w," W")}</strong>${m?energyTag(m)+'<p class="pc-muted">费用估算 '+cost(m)+'</p>':data.current_partial?badge(num(data.current_w)?"部分设备实测":"缺少有效实测","amber"):note("最新有效实测")}</div>`).join("");
      const peak=Math.max(0,...data.devices.map(r=>r.kwh??0));
      const ranking=[...data.devices].sort((a,b)=>(b.kwh??-1)-(a.kwh??-1));
      const rooms=data.rooms.filter(r=>num(r.kwh)&&r.kwh>0);
      const sum=rooms.reduce((a,r)=>a+r.kwh,0);
      const share=rooms.map((r,i)=>{
        const percent=r.kwh/sum*100;
        return `<div class="an-share" title="${safe(r.room)} · ${energyValue(r)}"><span>${safe(r.room)}</span>
          <div><i style="width:${percent}%;background:${color(i)}"></i></div><b>${fmt(percent,"%",1)}</b></div>`;
      }).join("");
      const trend=chart(e,[{name:"每日用电",data:data.trend.map(p=>({t:parse(p.day+"T00:00:00"),y:p.kwh,tag:qualityOf(p.quality)[0]}))}],"kWh",true);
      const columns=["电量 (kWh)","实测","估算","覆盖","费用估算 (元)","清零","间断"];
      const cells=m=>[fmt(m.kwh,"",5),fmt(m.measured_kwh,"",5),fmt(m.estimated_kwh,"",5),energyTag(m),fmt(m.cost,"",4),fmt(m.resets),fmt(m.gaps)];
      const raw=m=>[m.kwh,m.measured_kwh,m.estimated_kwh,qualityOf(m.quality)[0]+(m.partial?" · 覆盖不全":""),m.cost,m.resets,m.gaps];
      const devHeads=["设备","房间","当前 W","待机 W",...columns];
      addCsv("已接入设备用电量 · 当前功率 "+fmt(data.current_w," W"),["时段",...columns],periods.slice(1).map(([k,m])=>[k,...raw(m)]));
      addCsv("设备排行",devHeads,ranking.map(d=>[d.name,d.room,d.current_w,d.standby_w,...raw(d)]));
      addCsv("房间分布",["房间",...columns],data.rooms.map(d=>[d.room,...raw(d)]));
      addCsv("历史趋势",["日期",...columns],data.trend.map(d=>[d.day,...raw(d)]));
      const devicesTable=table([...devHeads,"追溯"],ranking.map(d=>[
        safe(d.name)+(peak&&num(d.kwh)?`<progress max="${peak}" value="${d.kwh}" aria-label="用电量"></progress>`:""),
        safe(d.room),fmt(d.current_w),fmt(d.standby_w),...cells(d),historyLink(d.device_id)]));
      const breakdown=(heading,title,rows,k)=>box(heading,table([title,...columns],rows.map(d=>[safe(d[k]),...cells(d)])));
      return box("已接入设备用电量",note("仅统计筛选范围中的有效计量设备，并非全屋电量。当前与自然日、周、月概览不随自选时间改变。"+
        (num(data.price)?"按 "+fmt(data.price," 元/kWh",5)+" 估算费用。":"未设置电价。")+
        (Array.isArray(data.excluded)&&data.excluded.length?"已排除 "+data.excluded.length+" 项，避免重复计量。":""))+
        '<div class="pc-facts">'+totals+'</div>',exportBtn())+
        '<div class="pc-split">'+box("每日用电趋势",trend)+box("房间用电占比",share?'<div class="an-shares">'+share+'</div>':empty("暂无可计算占比的用电量"))+'</div>'+
        box("设备用电排行",devicesTable+note("计量优先采用累计电量差值，功率积分量标为估算。待机功率取关机状态与实测功率相隔不超过 15 分钟的样本均值。间断表示无法拼接的区间，缺失不按零计。"))+
        breakdown("房间用电明细","房间",data.rooms,"room")+breakdown("日用电明细","日期",data.trend,"day");
    }
    function performance(data){
      const op=data.operations||{};
      const metrics=[["自动化执行",fmt(op.automation_count)],["定时任务执行",fmt(op.timer_count)],["定时成功率",fmt(op.timer_success_rate,"%",1)],
        ["指令数",fmt(op.commands)],["指令确认率",fmt(op.confirmed_rate,"%",1)],["平均响应",fmt(op.avg_ms," ms",1)]];
      const heads=["运行时长","开关次数","离线次数","异常次数"];
      const row=d=>[time(d.runtime_seconds),fmt(d.switches),fmt(d.offline_count),fmt(d.fault_count)];
      const groups=new Map();
      for(const d of data.daily){
        if(!groups.has(d.device_id))groups.set(d.device_id,{name:device(d.device_id).name,data:[]});
        groups.get(d.device_id).data.push({t:parse(d.day+"T00:00:00"),y:d.switches});
      }
      const devHeads=["设备","房间","最近在线",...heads];
      addCsv("执行摘要",metrics.map(m=>m[0]),[metrics.map(m=>m[1])]);
      addCsv("设备统计",devHeads,data.devices.map(d=>[d.name,d.room,date(d.last_online),...row(d)]));
      addCsv("每日运行",["日期","设备",...heads],data.daily.map(d=>[d.day,device(d.device_id).name,...row(d)]));
      return facts(ctx,metrics)+box("每日开关次数",chart(e,[...groups.values()],"次")+
        note("相邻实测样本间隔不超过 15 分钟才计入运行时长及状态变化。自动化按批次去重，定时成功率按可见完整任务的确认结果计算。未确认不计成功，缺失值以 — 表示。"+
          (op.commands==null?"当前没有可关联的指令审计统计。":"")),exportBtn())+
        box("运行概况",table([...devHeads,"追溯"],data.devices.map(d=>[safe(d.name),safe(d.room),date(d.last_online),...row(d),historyLink(d.device_id)])),
          '<a class="pc-link" href="/admin/executions">查看执行记录</a>')+
        box("每日运行明细",table(["日期","设备",...heads],data.daily.map(d=>[safe(d.day),name(d.device_id),...row(d)])));
    }
    async function settings(button){
      if(!canConfigure)return;
      button.disabled=true;
      try{
        const current=await get(api+"/config");
        if(!ctx.current())return;
        const retention=[["raw_days","原始采样"],["hour_days","小时聚合"],["day_days","日聚合"]].map(([k,title])=>
          field(title+"（天）",`<input type="number" name="${k}" min="1" max="3650" step="1" value="${e(current[k])}" required>`)).join("");
        const meters=devices.filter(d=>d.capabilities?.some(k=>["electric_power","energy_kwh"].includes(k))||current.excluded.includes(d.device_id));
        const exclude=meters.map((d,i)=>`<label><input type="checkbox" name="excluded" value="${i}" ${current.excluded.includes(d.device_id)?"checked":""}> ${safe(roomName(d))} · ${safe(d.name)}</label>`).join("");
        const settings=energy?field("统一电价（元 / kWh）",`<input type="number" name="price" step="any" min="0" max="100" placeholder="不估算费用" value="${e(current.price??"")}">`)+
          '<h3>不计入统计的设备</h3>'+note("插座与下游设备均有计量时，请排除其中一项。此设置对全平台统计生效，不关闭设备或停止采集。")+
          (exclude?'<div class="an-exclude">'+exclude+'</div>':note("暂无具备功率或电量记录的设备。")):
          retention+note("原始保留期 ≤ 小时保留期 ≤ 日保留期。保存策略不会在此删除数据；清理需另行预览、备份和授权。");
        const sheet=ctx.panel(energy?"电价与计量设置":"数据保留策略",
          '<form class="pc-stack an-config">'+settings+'<div class="pc-toolbar">'+btn("cancel","取消")+'<button class="pc-btn primary" type="submit">保存设置</button></div></form>',
          {drawer:true});
        sheet.querySelector("[data-an=cancel]").onclick=ctx.close;
        sheet.querySelector("form").onsubmit=async ev=>{
          ev.preventDefault();
          const node=ev.currentTarget,values=new FormData(node),submit=node.querySelector("[type=submit]");
          if(submit.disabled)return;
          const {price,raw_days,hour_days,day_days,excluded}=current;
          const payload={price,raw_days,hour_days,day_days,excluded};
          if(energy){
            payload.price=values.get("price")===""?null:Number(values.get("price"));
            payload.excluded=excluded.filter(id=>!meters.some(d=>d.device_id===id)).concat(values.getAll("excluded").map(i=>meters[i].device_id));
          }else{
            for(const k of ["raw_days","hour_days","day_days"])payload[k]=Number(values.get(k));
            if(payload.raw_days>payload.hour_days||payload.hour_days>payload.day_days)return toast("请按从短到长设置保留天数",true);
          }
          if(!await ctx.confirm("确认保存全平台设置？此操作不发送设备指令。"))return;
          submit.disabled=true;
          try{
            const check=await get(api+"/config");
            if(["price","raw_days","hour_days","day_days","excluded"].some(k=>JSON.stringify(current[k])!==JSON.stringify(check[k])))
              return toast("配置已被其他管理员更改，请关闭后重新核对",true);
            await send(api+"/config",payload,"PUT");
            if(ctx.current()){ctx.close();toast("设置已保存");await load()}
          }catch(err){toast(clean(err.message),true)}finally{submit.disabled=false}
        };
      }catch(err){toast(clean(err.message),true)}finally{button.disabled=false}
    }
    function build(){
      const params=new URLSearchParams(),ids=selection();
      if(ids.length)params.set("device_ids",ids.join(","));
      if(controls.room.value)params.set("room_id",controls.room.value);
      if(sample&&controls.capability.value)params.set("capability",controls.capability.value);
      if(!live){
        if(controls.range.value!=="0")controls.range.onchange();
        const start=parse(controls.start.value),end=parse(controls.end.value);
        const maxDays=history&&controls.grain.value!=="raw"?3660:366;
        if(!num(start)||!num(end)||start>=end)throw Error("截止时间必须晚于开始时间");
        if(end-start>maxDays*86400)throw Error("查询区间不能超过 "+maxDays+" 天");
        params.set("start",start);params.set("end",end);
      }
      if(history){params.set("grain",controls.grain.value);params.set("limit",10000)}
      return params;
    }
    let appliedRange=0,lastRows="";
    const newer=document.createElement("button");
    newer.type="button";newer.className="pc-btn";newer.hidden=true;
    newer.textContent="数据有更新 · 查看第一页";report.before(newer);
    newer.onclick=()=>{const q=new URLSearchParams(lastQuery);q.delete("offset");load(q)};
    async function load(queryParams,background=null){
      let params;
      try{params=queryParams||build()}catch(err){return toast(err.message,true)}
      const run=++version;
      if(!background)picker.open=false;
      busy=true;
      if(!background)report.innerHTML='<div class="pc-box pc-muted">正在读取本地数据…</div>';
      try{
        const path=api+"/"+(live?"latest":key)+(params.size?"?"+params:"");
        const result=await (background?ctx.live.read(path,{signal:background}):get(path));
        if(background&&(background.aborted||report.contains(document.activeElement)))return;
        if(!ctx.current()||run!==version)return;
        if(history){
          const fingerprint=JSON.stringify(result.items||result.series||[]);
          if(background&&Number(params.get("offset"))>0){
            newer.hidden=fingerprint===lastRows;return;
          }
          lastRows=fingerprint;
        }
        if(!background&&!queryParams&&!live)appliedRange=Number(controls.range.value);
        newer.hidden=true;
        lastQuery=params;
        exportRows=[];
        const scope=live?"本地快照 · 查询于 "+date(stamp()):date(result.start)+" 至 "+date(result.end)+"（不含）";
        if(!history)exportRows.push(["北京时间",scope]);
        const contents=sample?measurements(result,params):energy?consumption(result):performance(result);
        const html=note("北京时间 · "+scope)+contents;
        if(!background)report.innerHTML=html;
        else window.AdminGrid.patch(report,html);
        const exportButton=$("[data-an=export]");
        if(exportButton){
          exportButton.disabled=!history&&exportRows.length<=1;
          exportButton.onclick=()=>history?downloadHistory(exportButton):download(exportButton);
        }
      }catch(err){
        if(!ctx.current()||run!==version)return;
        if(background)throw err;
        report.innerHTML='<div class="pc-box" role="alert">'+safe(err.status===403?"当前账户无相关数据权限":err.message||"数据暂不可用，请重试")+"</div>";
      }finally{if(run===version)busy=false}
    }
    selection();
    form.onsubmit=ev=>{ev.preventDefault();load()};
    const config=$("[data-an=config]");
    if(config)config.onclick=()=>settings(config);
    if(history)report.onclick=ev=>{
      const action=ev.target.closest("button")?.dataset.an;
      if(!lastQuery||!["prev","next"].includes(action))return;
      const params=new URLSearchParams(lastQuery),step=Number(params.get("limit"));
      params.set("offset",Math.max(0,Number(params.get("offset"))+(action==="next"?step:-step)));
      load(params);
    };
    if(energy&&window.AdminEnergyGrid){
      const gridHost=$("#anGridHost"),devPane=$("#anDevicesPane");
      let devLoaded=false;
      root.querySelectorAll("[data-en-pane]").forEach(btn=>{
        btn.onclick=async()=>{
          const pane=btn.dataset.enPane;
          root.querySelectorAll("[data-en-pane]").forEach(b=>b.classList.toggle("pc-primary",b.dataset.enPane===pane));
          if(gridHost)gridHost.hidden=pane!=="grid";
          if(devPane)devPane.hidden=pane!=="devices";
          if(pane==="devices"&&!devLoaded){devLoaded=true;await load();}
        };
      });
      await window.AdminEnergyGrid.mount(gridHost,ctx,chart);
    }else{
      await load();
    }
    ctx.live?.watch({seconds:60,events:live?["telemetry.persisted"]:key==="performance"?["device.command_updated"]:[],
      run:({initial,manual,events,signal})=>{
        if(!lastQuery||busy||(!manual&&(initial&&!events.length||live&&!controls.auto.checked)))return;
        const params=new URLSearchParams(lastQuery);
        if(appliedRange>0){
          const end=stamp();params.set("end",end);params.set("start",end-appliedRange);
        }
        return load(params,signal);
      }});
  }
  for(const key of ["realtime","history","energy","performance"])window.AdminPages[key]=analytics;
})();
