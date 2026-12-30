# PC-15 · 管理后台实时同步交接

2026-12-30（北京时间），Git 基线 a542cfce756f7c5afcb188b02eee834c521c3b0d，独立工作区 smarthome-pc15，分支 codex/pc-15-realtime。生产 /opt/smarthome 与 GitHub main 在开工核验时一致。开发阶段仅研发及隔离回归，无提交、远端推送、生产重启、配置变更、实机测试或新增数据库迁移。 后续已授权 PC-15 合并、推送和生产上线，发布批次 PC15-rpb7vcqkj，实际提交和验收结果以发布记录为准。

## 页面刷新矩阵

核对基线 shell.js 的 render(scrollY)、各模块挂载函数和入口 index.html：实际为 **31 个菜单**，附设备、规则和任务详情。没有可跨页面复用的业务 SSE 或 WebSocket；音视频、MQTT 与内部 EventBus 并非浏览器业务订阅通道。下表各行除特别注明外均为原首屏 GET + 手动刷新。共用一个连接和刷新调度器；“默认”指 30 秒，可改 15 / 30 / 60 / 120。初次订阅立即读取快照，切页注销，隐藏/离线取消在途被动读取并暂停；当前页配置之外另有全局告警快照。各子页的具体接口、局部节点及保留项参阅[设备视频](15-devices.md)、[场景任务](15-tasks.md)、[运维告警](15-ops.md)。

|菜单与子页面|改前来源与局限|改后信号 / 兜底|局部更新与缓存|
|---|---|---|---|
|系统概览|诊断、目录和活动，重新挂载|设备、资源、任务、告警、系统 / 默认|授权目录去重，保留趋势、分类与房间选项和 SVG|
|全部设备及详情、控制抽屉|能力、连接缓存；进入详情和人工读取查询驱动|device、resource / 默认|设备 ID、版本、时间；只改变化行与属性|
|设备台账|admin/resources|resource、device / 默认|保留搜索、分页和批量选择|
|品牌管理、接入管理|台账与本地授权摘要|resource、device / 默认|更新连接与品牌，不发现、验证或续约|
|设备分类、房间管理|台账分组|resource / 默认|分组变化局部替换，弹窗草稿提示|
|设备能力|capabilities|resource / 默认|保留设备选择|
|智能场景|scenes|scene / 默认|最近运行和详情；受限用户只读受权 GET|
|自动化规则、编辑与过程|automations、摘要、日志|automation / 默认|步骤、延时、筛选、展开和草稿|
|定时任务、工作流及编辑|timers、summary、runs、followups、checkpoints|schedule、workflow / 默认|当前节点与结果；保留页签|
|专属计划、一次性计划|schedules 及厂商计划|schedule、命令摘要 / 默认|仅重读对应计划，不读设备|
|执行记录、执行分析|本地活动、最近定时批次|自动化和任务、场景 / 默认|历史分页提示，统计不冒充设备确认|
|实时监控、录像回放|摄像头状态、手动播放|device / 默认|普通同步不重建播放器；遮蔽或失效停止，解除后不自动播|
|抓拍相册、监控事件|本地媒体记录|摄像头变化 / 默认|不自动拉流或同步云告警|
|实时数据|analytics/latest 可选独立 60 秒计时器|telemetry.persisted / 60 秒，默认开启可单独暂停|本地提交后读取，未写入历史的观测仅在设备页更新|
|历史数据、能耗分析、运行统计|analytics 路径下对应报表|60 秒；运行统计另响应命令摘要|已提交的查询条件、滚动区间和分页，未应用表单不覆盖|
|当前告警、通知设置|原告警查询、设置|alert、notification / 默认|只读上次监测，详情、分级、未读和表单冲突|
|系统状态|system/diagnostics|system、设备连接、调度 / 10 秒|本地共享采样、数据库业务读取、MQTT 连接标志|
|设备诊断|授权目录|device、resource / 15 秒|状态和能力；保留筛选|
|操作记录|自动化及任务日志|automation、schedule、workflow / 默认|不在每一步重查历史|
|操作审计|admin/audit|audit / 默认|原筛选第一页，历史提示|
|用户管理、角色权限|admin/users|access、resource / 默认|本地目录、会话、权限矩阵；弹窗不改|

## 事件和恢复

```mermaid
flowchart LR
  A[已有读取/回读/MQTT] --> B[白名单状态投影]
  C[执行器审计/规则/定时/告警] --> D[有界进程内事件日志]
  B --> D
  D --> E[鉴权 SSE]
  E --> F[AdminRealtime]
  F -->|仅 GET| G[权限过滤快照/本地业务记录]
  G --> H[路由订阅及局部 DOM]
  F -.断线补偿.-> G
```

- 单进程、单页面一个 EventSource；多标签分别授权接收同一事件，不共享凭据或状态。服务端复用现有 telemetry.observe / EventBus、DeviceExecutor 的审计出口、原控制器读回及任务生命周期；不再执行第二次命令。系统摘要 10 秒、活动/通知配置 30 秒单飞缓存，按事件提前失效。进程内回放 512 条；决不作持久化审计或命令队列。
- GET /api/realtime/events?after=<stream_id>:<revision>；Last-Event-ID 优先，Cookie 或现有 Header 授权，不接受 URL 凭据。SSE 的 id 为流标识和序号，data 为 JSON：type=batch / heartbeat / reset / auth.changed，另有 stream_id、revision、events。单条为 event_id、event_type、timestamp（Unix 秒）、resource_id、revision、payload。仅业务 ID、枚举、步骤、耗时等白名单；禁止传原始响应、请求参数和授权信息。顺序基于服务端 revision，过滤后允许跳号。每批有事件时复核会话，空闲最长 5 秒，撤销时关闭。权限变更重新核验身份；快照也校验授权范围，降级时生效时间取决于成功轮询。已暂停或离线的页面不保证立即清除既有 DOM。
- device.online / offline / status_unknown / state_changed / command_updated；resource.updated、access.updated、audit.created、telemetry.persisted、system.metrics_updated（MQTT 连接变化）；automation / schedule / workflow / scene 的 started、step、finished，自动化另有 log，配置变动按入口 updated。alert.created / resolved，notification.created / updated。ack 不推断真实状态；finished 配合 status 判结果。未读角标按当前页面会话内未读的活动告警计数，进入告警页视为已阅；不是跨端持久消息中心。通知配置与最近投递结果另在通知页展示。
- GET /api/realtime/snapshot 返回 stream_id、revision、audience（身份及当前授权范围，不含会话凭据）、devices 和授权允许的 system / alerts / overview。每台含 revision、observed_at、quality、online、state。reported 仅表示已有观测，不证明命令成功；cached 不视为新回读；unknown 不等于离线；观测超过 600 秒或源标为过期则 stale。已有连接缓存无采样时间时用 null。相同值不重复发事件，兜底快照推进显示时间。只认设备读回，不能据允许加热推断加热器在工作。
- SSE 服务器每 250ms 检查内存游标，空闲 10 秒发心跳。浏览器 24.5 秒无帧判失联；约 1/2/4/8/16/30 秒加抖动退避，失败 3 次显示轮询，仍尝试恢复。快照失败 5/10/20/30 秒退避，时间戳不推进。事件约 110ms 合批，过期游标、进程更换、重新前台强制补读。路由 AbortSignal + 请求引用计数，使用原 17 秒 GET 超时；手动改设置和控制不做自动重试。
- 响应设置 X-Accel-Buffering: no、Cache-Control: private, no-store, no-transform。只读检查 nginx-home.conf：上游 127.0.0.1:8765，HTTP/1.1，proxy_read_timeout 30s；10 秒心跳留有余量。未实测该域名下新 SSE。发布后先用有权浏览器核验帧间隔、代理超时、退出撤权；若有缓冲，单独匹配 /api/realtime/events，沿用现有全部访问控制、TLS、请求头和上游，关闭 proxy_buffering、proxy_cache 和 gzip，读超时可调 60s。先 nginx -t，获准后再 reload；本次未改 Nginx。

## 修改范围

- app/：main.py、admin_policy.py、admin_audit.py、admin_resources.py、telemetry.py、realtime.py、realtime_state.py、realtime_metrics.py、routers/realtime.py；automation/{device_hub,engine,store}.py、alerts.py、scenes.py、timers.py、timer_workflow.py。
- 原读取点：app/adapters/gree/ac.py、app/{ailink_kitchen,aupu,dreame,ezviz_cloud,hotata,opple,plug,purifier,sony,water_heater}.py。没有增加周期真实设备调用；未接入上报的设备在平台获得观测前仍为未知。异常端点、实体设备、外部 App 不能保证物理变化两秒内被平台发现。
- app/static/admin/：index.html、realtime.js、shell.js/css、overview.js/css、devices.js、controls.js、video.js、resources.js、identity.js、analysis.js、analytics.js、history.js、ops.js、plans.js、rules.js/css、tasks.js。H5 与旧桌面代码未改。
- scripts/：pc_sandbox.py、pc_admin_e2e.cjs、pc_workspace_check.cjs、pc_browser_check.cjs、pc15_jobs_check.cjs、pc15_realtime_e2e.cjs、pc15_soak.py。tests/：test_router_registration.py、test_pc15_{device_feedback,jobs,metrics,realtime}.py、pc15_{devices,ops,realtime,tasks}.cjs。

## 隔离回归与边界

- Linux 非特权、独立无网命名空间、临时数据，Python 3.14 环境，compileall、前端非 vendor JS node --check、python -B -m unittest discover -s tests 最终 466/466（44.621 秒），node --test tests/*.cjs 104/104。首包漏 CHANGELOG.md 与 config.example.env，2 个工程文件完整性检查失败；补齐输入文件后重跑，不跳过用例。首次隐私失效投影不应走真实回读，已拆分并补断言。Windows 回环专项亦测，不以 Windows 替代 Linux。
- Google Chrome 离线夹具：31 菜单 × 1366、1440、1920、2560；概览另含 1536；模拟任务、表单、图表、视频播放器和告警；无真实通知、录像、家电或厂商写入。pc_admin_e2e.cjs 在临时 ASGI 测 4 档、房间读写、授权和数据导出。
- pc15_realtime_e2e.cjs：真实本机 ASGI、Cookie、SSE、临时 SQLite 和两个独立浏览器上下文；仅 stdin 合成设备观测。最新双页同显 363ms（另两次 287、238ms，非生产 SLA）。100 次 SPA 切换前后均为 1 个活动流、1 个周期定时器；覆盖停用、手动、恢复、断网、同端口重启隔离进程、失效旧状态、保留筛选、弹窗草稿、权限撤销，0 页面异常，0 设备接口。最终完整会话合计 123 个快照、6 次 SSE 建连（含暂停重连、断网、重启和两个账户）；100 次切页前后累计建连计数未变。包括首屏和切换请求，非空闲流量。
- Linux 双连接稳定性实测（脚本 scripts/pc15_soak.py，独立网络空间只启用回环，临时授权与库，不启应用生命周期）：两条真实 HTTP SSE，每 15 秒模拟同一设备变化，每客户端 30 秒一份快照；每分钟采样。开发期传输版本连续运行 1800.01 秒：每路收到 120 条、121 个心跳，合计 240/240，快照 122 次，最大事件投递 252 ms，RSS 89960 → 90284 KiB（+324 KiB，含测试客户端与计数），FD 12 → 12，连接 2 → 2，关闭后 0。无丢失或 FD 持续增长证据，不据此证明长期零泄漏。
- 上述长测期间仍有权限摘要、驱动投影、监控采样与 UI 增量变更。最终候选另跑同脚本 60.01 秒：两路 8/8，6 次快照，最大 246 ms，RSS 89784 → 89928 KiB，FD 12 → 12，关闭后 0；最终全量版本未另跑 30 分钟。隔离日志位置 /var/tmp/PC15-my9c3kx3/{soak,final-smoke,final-node,final-py}.log，不含生产设备数据。

对比口径：基线多数页面打开后无后台请求也无同步，实时数据开启后约每分钟 1 次本地查询。新版本可见页面有 1 条 SSE，默认快照无事件约 2 次/分钟；系统 6 次/分钟、诊断 4 次/分钟；分析类报表另有约 1 次/分钟页面数据查询。事件按批增加快照和当前页需要的本地 GET；多页会增加平台 HTTP 流量，不能声称零开销。长测数字来自固定负载传输测试，不包括标签页业务 GET。未实测旧版同负载 RSS、生产峰值、反代时延及真实厂商数据质量。

## 部署与回滚（仅方案）

1. 先复核 GitHub、生产 main、工作区和本分支差异，若并发修改暂停。评审后按仓库规定在目标 Linux 环境再跑全量；备份发布前 SHA、应用文件及既有库的一致性备份，保留环境与设备配置位置和属主。无需新依赖、数据库迁移、MQTT 配置或另起 Worker。
2. 获准后前后端同一版本交付，继续单进程 systemd，选无关键任务窗口，确认后只重启 smarthome.service。验证 /health、匿名拒绝、登录后设备页与 /admin、SSE 心跳、事件恢复、静态资源版本、任务单实例、日志无异常、FD/RSS 和厂商调用计数。禁止用真实控制做无授权冒烟。推送和发布须另获确认。
3. 发现越权、重复动作、异常上游请求或资源持续飙升时中止；浏览器可先暂停自动刷新。获准后复原上一版代码和配套静态资源、重启单实例并核验。不要回写旧业务库、丢弃期间产生的审计或重放命令；若改过代理则单独恢复备份，检查后再批准重载。刷新已打开标签页清理旧资源。无需重置 Git 历史。
