const test=require("node:test");
const assert=require("node:assert/strict");
const vm=require("node:vm");
const fs=require("node:fs");
const path=require("node:path");
const code=fs.readFileSync(path.resolve(__dirname,"../app/static/admin/realtime.js"),"utf8");

function environment(){
  let at=1000,id=0;
  const timers=new Map(),streams=[],states=[],reads=[],grants=[];
  const document=new EventTarget(),window=new EventTarget(),navigator={onLine:true};
  class ES{
    constructor(url){this.url=url;streams.push(this)}
    close(){this.closed=true}
    frame(type,revision,events=[],stream_id="s"){
      this.onmessage({data:JSON.stringify({type,stream_id,revision,events})});
    }
  }
  const clock=(fn,ms,every)=>{timers.set(++id,{fn,at:at+ms,repeat:every?ms:0});return id};
  const cancel=i=>timers.delete(i);
  vm.runInNewContext(code,{window,document,navigator,EventSource:window.EventSource=ES,
    DOMException,AbortController,AbortSignal,Date:{now:()=>at},setTimeout:clock,
    setInterval:(f,t)=>clock(f,t,true),clearTimeout:cancel,clearInterval:cancel});
  const mock={revision:0,stream_id:"s",devices:{}};
  const get=async (p,signal)=>{
    reads.push(p);
    if(mock.fail)throw Error("失联");
    if(p.startsWith("/api/test/"))return new Promise((resolve,reject)=>{
      grants.push({signal,resolve});signal.addEventListener("abort",()=>reject(signal.reason));
    });
    return {...mock};
  };
  const controller=window.AdminRealtime.create({get,changed:(...args)=>states.push(args),
    denied:()=>states.push(["denied"]),alerts:()=>{}});
  const tick=async ms=>{
    const end=at+ms;
    for(let i=0;i<500;i++){
      const entry=[...timers.entries()].filter(([,t])=>t.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];
      if(!entry){at=end;return}
      const [k,t]=entry;
      at=t.at;if(t.repeat)t.at+=t.repeat;else timers.delete(k);
      t.fn();await new Promise(r=>setImmediate(r));
    }
    throw Error("runaway timer");
  };
  const owner=new AbortController();
  const view=controller.scope(owner.signal);
  const updates=[];
  view.watch({events:["device.*"],run:({snapshot,events})=>updates.push([snapshot.revision,events.length])});
  controller.start();
  return {tick,streams,controller,view,reads,states,mock,document,window,updates,timers,grants,owner};
}

test("One stream, coalesced revisions, no stale snapshots or duplicate events",async()=>{
  const {tick,streams,updates,mock,controller,owner,timers}=environment();
  await tick(1);
  const [s]=streams;
  const ev={event_id:"s:2",revision:2,event_type:"device.online"};
  mock.revision=2;s.frame("batch",2,[ev,ev]);s.frame("batch",1,[{...ev,revision:1,event_id:"s:1"}]);
  await tick(180);
  assert.deepEqual(updates,[[0,0],[2,1]]);
  owner.abort();s.frame("reset",0,[],"next");mock.stream_id="next";mock.revision=0;
  await tick(300);
  assert.equal(updates.length,2);
  assert.equal(controller.scope(new AbortController().signal).snapshot().stream_id,"next");
  controller.stop();assert.ok(s.closed);assert.equal(timers.size,0);
});

test("Heartbeat timeout, bounded exponential redial, recovery and tab lifecycle",async()=>{
  const {tick,streams,controller,document,reads,timers}=environment();
  await tick(10);
  streams[0].frame("heartbeat",0);
  await tick(25100);
  assert.ok(streams[0].closed);
  await tick(2010);assert.equal(streams.length,2);
  streams[1].onerror();await tick(3000);streams[2].onerror();
  assert.equal(controller.info().mode,"轮询模式");
  await tick(5000);streams[3].frame("heartbeat",0);
  await tick(300);
  assert.equal(controller.info().mode,"实时同步中");
  assert.ok(reads.length>=2);
  document.hidden=true;document.dispatchEvent(new Event("visibilitychange"));
  assert.equal(timers.size,0);assert.ok(streams[3].closed);
  const count=reads.length;await tick(90000);assert.equal(reads.length,count);
  document.hidden=false;document.dispatchEvent(new Event("visibilitychange"));await tick(10);
  assert.equal(reads.length,count+1);
  assert.equal(streams.length,5);controller.stop();
});

test("Failed reads do not advance timestamp, permission loss terminates stream",async()=>{
  const {tick,controller,mock,streams,timers,states}=environment();
  await tick(20);
  const previous=controller.info().lastOK;
  mock.fail=true;
  await controller.sync();
  assert.equal(controller.info().lastOK,previous);
  assert.equal(controller.info().mode,"连接异常");
  mock.fail=false;await tick(6200);assert.ok(controller.info().lastOK>previous);
  streams[0].frame("auth.changed",1);
  assert.deepEqual(states.at(-1),["denied"]);assert.equal(timers.size,0);
  assert.equal(controller.info().paused,false);
  controller.stop();
});

test("Concurrent GETs share a request and release only the departing consumer",async()=>{
  const {view,grants,controller}=environment();
  const one=new AbortController(),two=new AbortController();
  const a=view.read("/api/test/coalesce",{signal:one.signal});
  const b=view.read("/api/test/coalesce",{signal:two.signal});
  assert.equal(grants.length,1);
  one.abort();await assert.rejects(a,{name:"AbortError"});assert.equal(grants[0].signal.aborted,false);
  grants[0].resolve(11);assert.equal(await b,11);
  const c=view.read("/api/test/coalesce",{signal:two.signal});
  two.abort();await assert.rejects(c,{name:"AbortError"});assert.ok(grants[1].signal.aborted);
  controller.stop();
});
