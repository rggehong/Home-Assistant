// PC-15. One authenticated transport per document; subscriptions belong to route signals.
(() => {
  "use strict";
  const choices=[15,30,60,120];
  const matches=(pattern,name)=>pattern==="*"||pattern===name||
    pattern.endsWith(".*")&&name.startsWith(pattern.slice(0,-1));
  const abort=()=>new DOMException("已取消","AbortError");
  const now=()=>Date.now();
  const snapshotPath="/api/realtime/snapshot";

  function create({get,changed,alerts,denied,authorized}){
    const listeners=new Set(), pending=new Map(), queued=new Map();
    const session=new AbortController();
    let last=null,stream=null,source=null,cursor=0,beat=0,timer,flush,attempt=0,next=0;
    let lastOK=0,cycle=null,active=false,paused=false,refreshAll=false,backoff=0;
    let interval=30,connected=false,mode="",failures=0;
    try{
      const v=Number(localStorage.getItem("pc.syncEvery"));
      if(choices.includes(v))interval=v;
      paused=localStorage.getItem("pc.syncPause")==="true";
    }catch{}
    function status(){
      const state=paused?"已暂停":!navigator.onLine||backoff?"连接异常":connected?"实时同步中":
        attempt>=3||!window.EventSource?"轮询模式":"正在重新连接";
      if(mode!==state){mode=state;changed(state,lastOK)}
    }
    const running=()=>active&&!paused&&!document.hidden&&navigator.onLine;
    function read(path,{signal=session.signal}={}){
      if(signal.aborted||session.signal.aborted)return Promise.reject(abort());
      // A route cancellation must not abort a shared in-flight read for another view.
      let req=pending.get(path);
      if(!req){
        const ctrl=new AbortController();
        req={ctrl,users:0};
        req.promise=get(path,ctrl.signal).finally(()=>{if(pending.get(path)===req)pending.delete(path)});
        pending.set(path,req);
      }
      req.users++;
      return new Promise((resolve,reject)=>{
        let done=false;
        const finish=(fn,val)=>{
          if(done)return;
          done=true;
          signal.removeEventListener("abort",cancel);
          if(!--req.users&&pending.get(path)===req){pending.delete(path);req.ctrl.abort()}
          fn(val);
        };
        const cancel=()=>finish(reject,abort());
        signal.addEventListener("abort",cancel,{once:true});
        req.promise.then(v=>finish(resolve,v),e=>finish(reject,e));
      });
    }
    function close(){
      if(source)source.close();
      connected=false;
      source=null;
    }
    function lost(){
      close();
      next=now()+Math.min(30000,1000*2**Math.min(5,attempt++))+Math.random()*350;
      status();
    }
    function queue(all=false,delay=110){
      refreshAll||=all;
      if(flush||cycle||!running()||now()<backoff)return;
      flush=setTimeout(()=>{flush=null;sync()},delay);
    }
    function connect(){
      if(!running()||source||!window.EventSource||now()<next||!stream)return;
      let es;
      try{es=new EventSource("/api/realtime/events?after="+encodeURIComponent(stream+":"+cursor))}
      catch{lost();return}
      source=es;
      beat=now();
      es.onerror=()=>{if(source===es)lost()};
      es.onmessage=e=>{
        if(source!==es)return;
        let data;
        try{data=JSON.parse(e.data)}catch{lost();return}
        if(!data||!Number.isSafeInteger(data.revision)||!Array.isArray(data.events)){lost();return}
        if(data.type==="auth.changed"){
          close();last=null;stream=null;queued.clear();suspend();denied();return;
        }
        beat=now();
        const reconnect=attempt>0&&!connected;
        connected=true;attempt=0;status();
        if(data.type==="reset"||stream!==data.stream_id){
          stream=data.stream_id;cursor=data.revision;queued.clear();last=null;
          queue(true);return;
        }
        if(data.revision>cursor){
          for(const ev of data.events){
            if(ev.revision<=cursor||ev.revision>data.revision||
               ev.event_id!==stream+":"+ev.revision||typeof ev.event_type!=="string")continue;
            queued.set(ev.event_id,{...ev,type:ev.event_type});
            if(queued.size>512){queued.clear();refreshAll=true;break}
          }
          cursor=data.revision;
        }
        if(queued.size||refreshAll||reconnect)queue(reconnect);
      };
    }
    function period(item){
      return 1000*(item.seconds===30?interval:item.seconds);
    }
    async function sync(manual=false){
      if(!active||!manual&&!running())return;
      if(cycle){if(manual)refreshAll=true;return}
      const ctrl=cycle=new AbortController();
      const all=manual||refreshAll;
      refreshAll=false;
      const events=Array.from(queued.values());
      queued.clear();
      const due=Array.from(listeners).filter(item=>all||!item.ready||now()>=item.due||
        events.some(ev=>item.events.some(x=>matches(x,ev.event_type))));
      const start=now(),expected=stream;
      try{
        const data=await read(snapshotPath,{signal:ctrl.signal});
        const elapsedMs=now()-start;
        if(ctrl.signal.aborted||!active)return;
        if(!data?.stream_id||!Number.isSafeInteger(data.revision)||!data.devices)throw Error("快照格式错误");
        if(data.audience&&authorized&&!authorized(data.audience)){
          last=null;stream=null;suspend();denied();return;
        }
        // A data response is not an SSE acknowledgement. Keep the stream cursor
        // independent, or events for other pages can vanish between two reads.
        if(expected!==stream||data.stream_id===stream&&data.revision<cursor){
          refreshAll=true;return;
        }
        if(data.stream_id!==stream){
          if(stream){close();queued.clear();refreshAll=true}
          stream=data.stream_id;cursor=data.revision;
        }
        last=data;
        connect();
        alerts(data.alerts,events);
        const reads=due.map(async item=>{
          if(!listeners.has(item)||item.signal.aborted)return;
          const initial=!item.ready;
          item.due=now()+period(item);
          try{
            await item.run({events,snapshot:data,initial,manual,elapsedMs,
              signal:AbortSignal.any([ctrl.signal,item.signal])});
            if(!item.signal.aborted)item.ready=true;
          }catch(e){
            if(!item.signal.aborted&&!ctrl.signal.aborted){item.due=now()+5000;throw e}
          }
        });
        const settled=await Promise.allSettled(reads);
        if(ctrl.signal.aborted)return;
        if(settled.some(v=>v.status==="rejected"))throw Error("模块更新未完成");
        failures=0;backoff=0;
        lastOK=now();status();changed(mode,lastOK);
      }catch(err){
        if(!ctrl.signal.aborted){
          backoff=now()+Math.min(30000,5000*2**Math.min(3,failures++));refreshAll=true;status();
          for(const item of due)if(!item.ready&&listeners.has(item))item.error?.(err);
        }
      }finally{
        if(ctrl===cycle){
          cycle=null;
          if(paused&&manual&&!backoff&&Array.from(listeners).some(i=>!i.ready))sync(true);
          if(!backoff&&(refreshAll||queued.size||Array.from(listeners).some(i=>!i.ready)))queue();
        }
      }
    }
    function tick(){
      if(!running())return;
      if(source&&now()-beat>24500)lost();
      connect();
      if(now()>=backoff&&(refreshAll||queued.size||!last||now()-lastOK>=interval*1000||
          Array.from(listeners).some(i=>i.due<=now())))queue(false,0);
      status();
    }
    function scope(signal){
      function watch({events=[],seconds=30,run,error}){
        if(signal.aborted)return ()=>{};
        const item={events,seconds:Math.max(5,seconds),run,signal,ready:false,due:0,error};
        const drop=()=>{listeners.delete(item);signal.removeEventListener("abort",drop)};
        listeners.add(item);
        signal.addEventListener("abort",drop,{once:true});
        if(paused&&active)queueMicrotask(()=>{if(!cycle&&paused&&listeners.has(item))sync(true)});
        else queue(false,0);
        return drop;
      }
      return {watch,read:(p,opts)=>read(p,{signal,...opts}),snapshot:()=>last};
    }
    function suspend(){
      clearInterval(timer);clearTimeout(flush);flush=null;close();
      cycle?.abort();cycle=null;
      for(const item of pending.values())item.ctrl.abort();
      pending.clear();queued.clear();
      status();
    }
    function resume(){
      suspend();
      if(!running())return;
      next=0;backoff=0;
      timer=setInterval(tick,1000);
      queue(true,0);
    }
    function configure(value,stop){
      if(choices.includes(value))interval=value;
      paused=!!stop;
      try{
        localStorage.setItem("pc.syncEvery",String(interval));
        localStorage.setItem("pc.syncPause",String(paused));
      }catch{}
      resume();
    }
    for(const name of ["online","offline"])window.addEventListener(name,resume,{signal:session.signal});
    document.addEventListener("visibilitychange",resume,{signal:session.signal});
    return {
      scope,start(){active=true;resume()},
      stop(){active=false;suspend();session.abort();listeners.clear();last=null},
      info:()=>({interval,paused,lastOK,mode}),configure,
      sync:()=>sync(true)
    };
  }
  window.AdminRealtime={create};
})();
