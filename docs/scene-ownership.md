# 智能场景控制权及恢复可靠性 · SCENE-01

2026-12-30，Asia/Shanghai。以下为发布前审计快照。已获准合并、推送、重启与单条规则修复；实机测试由用户进行，不操作家电或取流。基线：143-public，`/opt/smarthome`，`smarthome.service`，单进程，生产 main 与 GitHub main 均为 `362f3a5`；候选分支 `codex/scene-ownership`。审计初查 18:16、约 18:43 复核配置。以下时刻均为北京时间。

## 1. 根因与证据

**高置信度：规则配置与执行前提互相矛盾。** 欧普灯是触发器；操控的是客厅摄像头通道的 `ezviz:cam-living:privacy_mask`。旧 `AutomationEngine._run_exit_condition` 在既无待执行延时、也没有本规则归属、且退出动作全要求归属时，先返回 `no_active_task_or_ownership`，没有记本次跳过。入口未申请归属，退出自然不能恢复。手动写入原来也没撤权，适配器把接口受理当作确认，导致旧日志不足以证明镜头真实状态。**不能靠关掉退出校验解决。**

| 版本/时间 | 开始：申请 / 同态跳过 | 退出要求 | 保留记录 | 依据和局限 |
|---|---|---|---|---|
| v7，旧目录快照 | 否 / 否 | 否 | 10 次 completed、6 次 exited，最后退出 12-29 07:23:53 | 旧库只读对比。没有取得过归属；能退出也可能误解用户手动遮蔽 |
| v9，12-29 17:40:22 | 否 / 否 | 是 | 11 次 completed、0 次 exited | PC-13、PC-15 两个发布前历史备份中的规则字段一致，问题早于 PC-15，不是这次实时推送产生 |
| v10，12-30 18:02:21 更新后 | 无独立原文 | 无独立原文 | 18:02:43 一次试执行 completed、未记归属 | 不能由结果反推完整配置 |
| v11，12-30 18:02:54 | 否 / 否 | 是 | 18:03:08 一次 completed、0 次 exited | 生产规则 JSON：只控制遮蔽，未保留 v7/v9 的撤防动作；当前无该规则的归属记录 |

- 数据取自 SQLite `mode=ro` + `query_only`：automations、automation_executions、automation_logs、automation_device_ownership、automation_delayed_tasks、automation_merges、admin_audit；萤石运行事件源在旧路径 `/opt/gree-ac-control/data/ezviz.db`。生产 app 目录与历史数据目录不要混用。仅提取必要字段，未导出认证信息。
- 12-30 17:59:14 关灯，17:59:29 手动解除。18:02:21、18:02:54 规则 PUT。18:03:01 关灯请求、18:03:05 有关闭状态；18:03:08 开灯及规则触发，18:03:09 遮蔽开启记录，18:03:12 手动解除记录。历史 control 事件是受理记录，非物理遮蔽证据。停止点前未见 v11 成功自动退出，不能推断每次关灯均已被引擎采到。
- **旧编辑器缺陷可复现，具体操作者不能归因。** 用基线 `app/static/automations.js` 的转换函数对 v7 型数据做无修改往返：`ruleToDraft` 丢失单动作退出要求，`draftToPayload` 用全局 `ownershipTracking` 重建 `require_ownership`，false 变 true，入口 claim 仍 false；还可能扁平化分支。旧 PC 与后端也允许矛盾组合。v8、v10 缺完整历史快照，旧 PUT 缺逐字段差异与可靠编辑端标志，故可证明该机制足以造成 v9，但不能指认哪次保存、哪个人或哪台终端。

## 2. 全量生产规则风险表

| 规则名称 / 状态 | 触发动作 | 退出动作 | 控制权配置 | 手动保护 | 潜在风险 | 修复建议 | 等级 |
|---|---|---|---|---|---|---|---|
| 回家隐私保护（摄像头）v11，启用 | 欧普 power 进入 true → 客厅遮蔽 true | 进入 false 且复核关灯 → 遮蔽 false | 入口不申请、不跳同态；退出要求；全局跟踪开启 | 配置开；旧手动接口未撤权 | 无法退出；若裸放开退出将误开镜头 | 只修该规则两个入口字段，执行层强制确认与撤权，见第 6 节 | 高 |
| 浴霸智能热水联动 v10，启用 | 每日 06:30–08:30、15:00–次日 01:00，浴霸进入弱/强暖 → 零冷水 preheat=true | 退出暖风并复核即关，或 300 秒到期关 | 申请、两条关均要求；同态跳过原为关 | 开 | 同态旧逻辑可能接管手动已开；发现 12-28 22:12:45 的 v7 water-heater:power 旧归属，非当前 preheat | 不转移旧归属；确认手动预热不被关，验证早晚窗口与延时；另行授权再调配置 | 中高 |
| 当欧普照明开关等于关闭，同时满足时间在 夜间时段… v3，停用 | 每日 22:00–次日 01:00 关灯 → 净水加热关、空调关 | 无 | 加热关申请且跳同态；空调关不申请 | 开 | 无反向动作却登记加热归属，可能残留；重新启用影响独立窗口 | 保持停用，需启用前复核必要性，不补任何加热开启动作 | 中（停用） |

- 共 3 条，2 启用；延时历史 16 已完成、16 已取消，均属于浴霸；复查 pending/running=0；合并记录 0，规则内无 execute_scene。未发现额外照明、插座或第二套早晨/夜间热水规则。历史备份不计入当前。
- timers.db 在检查时无定时规则，旧 schedules 59 条无待执行；独立热水器、蒸烤箱计划无启用项。净水机独立窗口 05:45–06:00、18:30–23:00 使用 T-14 自己的加热授权、结束与回读，不将其当作自动化归属。生产扫描没有执行计划、修改配置或触发摄像头取流。
- 入口审计：规则和通用定时走 DeviceHub → DeviceExecutor；认领式专用定时经 dispatch_claimed，规则外写入不会伪装成自动化。原生手动命令、语音及内置 SceneManager 仍有直连控制器路径，接入同一属性锁与撤权通知而非重写协议。保留厂商/控制器自身保护停机（如热水器内置预热倒计时）；它们不都经过统一执行器，不能推断操作人。平台外按钮、原厂云、离线后重新上线须依赖后续真实观测。

## 3. 谁可以恢复设备

1. 资源按设备 ID（含通道）与具体属性分隔；插座 on 对齐 power，浴霸关机对应 mode=0，净水机旧开关对应 heating，不碰整机电源。先判断触发边沿、冷却、权限、规则版本，再按属性串行，手动意图在等待锁前就使旧操作过期。
2. 受保护动作读取真实状态；目标已满足时不重发、不抢占。写入后必须经适配器确认且目标字段匹配；隐私还要求本地与云端在线、同一绑定、独立查询、版本只跨过一次状态转变。API 受理不算设备已完成，确认超时不自动重写。确认后保存规则 ID、版本、执行 ID 及前后值（原表 + automation_meta），隐私连续观测凭据仅在本进程保留。非布尔手动遮蔽请求 422，受理未确认 409。
3. 退出时核实归属、版本、触发条件和设备状态，临近发出前再检查；手动同值写入同样撤权，其他规则争用同一隐私需求时禁止自动解除。其他属性不受影响。缺归属、离线、反馈断档、镜头换绑、重启、旧请求或用户接管都不得解除。恢复未确认不记录成功；原归属可能保留为调查证据，但隐私凭据失效。成功恢复后释放；已处目标、归属失效和用户接管单独说明。
4. 纯遮蔽场景可在快速关→开后重新核对，不借机回放混合场景。延时原子认领，核对版本、手动介入、原始执行与每个后续属性；多分支全部结束后再结算。重启不重发未完成或过期写入。变更动作/策略、停用、合并、删除使旧任务及归属作废；编辑前先检查处于保护窗口内的设备，不依赖已取消的旧延时关机。
5. 设备动作日志含规则、执行号、版本、来源、时间、资源、前后观测、归属变化、原因码、耗时；未发生写入或拿不到回读时允许为空。独立跳过事件使用 event_ 编号，不冒充设备执行。详情脱敏、截断、最多 2000 条，重复相同状态不触发。不追写旧历史。执行完成与状态确认分开看。

## 4. PC、H5 和接口对照

| 入口 | 旧行为 | 候选行为 |
|---|---|---|
| PC / H5 / 旧桌面共用编辑逻辑 | 全局开关可能覆盖单动作；复杂树丢字段 | 共用 scene_editor.js，以原动作树往返。提供「仅恢复由本场景改变的状态（推荐）」「保持设备当前状态」「按指定条件执行结束动作」及「手动操作优先」。仅在用户明确选择时应用保护；保持状态不静默删除延时；复杂树不能安全编辑时 H5 保留原树并提示用 PC |
| 保存与复制 | 缺少确定冲突检查；旧页可能覆盖新配置 | 前端提示，后端检查同设备同属性、执行先后、互斥路径、分组/并行/延时，复杂可达性给警告。无效配置 422，但允许停用；复制新 ID、默认停用、不带控制权。编辑带 expected_version；版本不符 409。旧客户端无版本不能提供同等防覆盖保证 |
| 模板与日志 | 离家模板可无条件解除；无权退出无日志 | 安全模板禁止裸解除；回家模板标出还会撤防，**不是本次生产修复载荷**。PC/H5 展示结束依据、手动优先、归属、原因、执行编号。手动按钮状态不明只核实，未确认不显示为解除 |
| 摄像头 | 仅 ACK 或未返回状态时误显示 | 真实回读与媒体锁分离；反馈未知、开启尚未证实时封流。H5 与 PC 查证后才能继续操作，摄像头授权在手动云同步后再次复核 |

目标规则预览含义：当欧普灯打开，若客厅摄像头未遮蔽则自动开启；关灯只解除本次规则实际开启且未被接管的遮蔽。您原本开启、手动再次开启或来源不明时，系统不自动解除。通用“恢复”是受归属保护的**指定结束动作**，不是给任意设备推断相反命令；不创建隐式加热、燃气或摄像头动作。

## 5. 验证记录

- 无生产数据副本的候选归档通过 SHA-256 检查，独立临时目录、空环境变量、独立数据目录、低权限账号和断网命名空间。Linux Python 3.14.4：`python -B -m unittest discover -s tests` **530 项通过**（49.383 秒）。非 vendor JS 语法检查通过，`node --test tests/*.cjs` **110 项通过、0 跳过**。Windows 首轮全量受 POSIX fchmod、路径分隔符和旧回执 fixture 影响，不能当作 Linux 结果；首轮 Linux 另发现权限检查次序和 T14 锁替身问题，已修复并复跑。未修改生产运行时或在生产目录跑测试。
- 真实 Chrome，静态隔离数据或本机临时 ASGI 服务。9 个入口：scripts/ 下 scene_editor_check、scene_privacy_check、pc_admin_e2e、pc_browser_check、pc_workspace_check、pc15_jobs_check、pc15_realtime_e2e，以及 tests/ 下 pc_video、pc15_devices（均 .cjs）。新建/无损交叉保存、复制调用、简单及嵌套树、320px H5、旧桌面、待确认查证只读、工作台布局、任务切页、实时恢复和视频隐私回归通过；浏览器复制只验证调用，实际持久化另由隔离接口测试覆盖。没有真实视频、云调用或真实家电写入。
- 用例对应：1、11 真实引擎 → SQLite → DeviceHub → DeviceExecutor → 欧普、萤石适配器 → 模拟 API，含独立读回、错值和超时；2–5 已遮蔽、手动关、同值重新开启、关灯竞态及冷却期再次开灯；6–8 多规则、断线、重启；9–10 新建/编辑/复制、并发 409、跨端配置；12–14 受保护延时、多个分支、禁用/编辑/删除、无权跳过；15 原有定时、净水、热水、设备和 PC-15 回归。见下方测试文件。
- 能力边界：只能识别平台接管与已经观测到的云端变化。厂商接口未提供可靠操作者或同值操作序号；两次观测间厂商 App 关后又开、同值重设无法证明。设备与云没有跨系统原子写入，最后核查与设备生效之间仍有窗口。约 3 秒轮询可能错过短于采样间隔的完整灯光周期。实机若要求鉴别任意平台外同值操作，**未获可验证的厂商事件序号前应保持自动解除停用**，不要把本地 revision 当成厂商审计记录。

## 6. 授权后才可执行：单规则修复、发布与回滚

1. 对照生产 main、GitHub、未提交文件、活动实例与服务环境；若基线漂移，先复核差异。只在无活动受保护执行、无倒计时、非热水/加热切换时段维护。确认可接受外部 App 可观测性限制；不接受则**不启用自动解除**。本次授权仅限合并、推送、服务切换和指定规则配置写入；禁止主动解遮蔽。
2. 写前导出当前规则原始 JSON、版本和绑定授权；采用 SQLite 一致性备份（含 WAL 已提交数据，勿只复制 .db），私有权限、加密、记录校验摘要和发布 ID，在隔离副本上查表/完整性和恢复演练。不把备份放入 Git。备份前后及写前重取规则核对 ID、版本、完整可写树与摘要。发布编号 `SCENE01-MTpKQsju`，备份与校验回执以服务器私有备份目录为准。
3. 发布候选应沿项目发布流程，切换前用同基线候选再跑门禁。仅一个进程持有调度器。禁止双跑及自动迁移所有生产规则。后端先升级，同批更新带版本的静态资源；检查健康、鉴权、PC/H5、日志和 SSE。重启将丢弃旧摄像头凭据、旧版本无效归属及过期延时，不自动补执行。
4. 只针对 `auto_dd587cb3e306`，期望版本 11、更新时间 12-30 18:02:54，入口唯一动作 `ezviz:cam-living / privacy_mask / true`，退出仍由欧普 power=false 触发且再次确认。任一不符停止。由新后端先 POST /api/automations/validate 校验合并后的完整候选，再通过鉴权同源 PUT /api/automations/{id} 传 expected_version=11 及从原文复制的完整 actions 数组，只改以下两处：

```diff
- actions[0].claim_ownership = false
- actions[0].skip_if_already_active = false
+ actions[0].claim_ownership = true
+ actions[0].skip_if_already_active = true
```

退出 require_ownership=true、verify_real_state=true、全局跟踪及手动优先保持 true；不恢复旧撤防、不开镜头、不写历史 ownership、不自动试运行。GET 回读预期 v12，除版本/时间和这两处外逐项比对。409 或 422 停止，分析冲突，不能覆盖。未确认已有遮蔽由谁开启时，修复后即使关灯也应保留，等待用户明确手动处置和新的完整周期。

5. 回滚：先在仍为候选版本时暂停该规则（带最新 expected_version），结束新写入，核对无自动执行、没有新的控制权可被旧逻辑利用。保留现场与变更后的审计。恢复已核验的上一个应用与静态资源版本，单实例恢复服务；仅在批准时恢复原规则配置且**保持暂停**。旧配置有矛盾，新校验会拒绝保存，绝不绕过或退到 v7 裸解除。不得整库覆盖、覆盖之后新数据或恢复旧权属；需要数据级恢复时仅在隔离库比对、按新版本前向修复。
6. 实机验收由用户执行：确认客厅通道绑定、合法云端开关状态与耗时、一次开灯/关灯只发一次、原本手动遮蔽及中途同值手动接管、多端快速切换、外部 App 可观测事件、断网/进程重启后安全保留、媒体锁与 PC/H5 一致、浴霸两时段/300 秒及 T14 定时互不干扰。每步以独立回读和现场观察为准，异常立即暂停，不以自动反向指令回滚。

## 7. 变更索引

- `app/automation/capabilities.py`、`app/automation/device_hub.py`、`app/automation/engine.py`、`app/automation/models.py`、`app/automation/ownership.py`、`app/automation/semantics.py`、`app/automation/store.py`、`app/automation/validator.py`
- `app/static/admin/index.html`、`app/static/admin/rules.css`、`app/static/admin/rules.js`、`app/static/admin/video.js`、`app/static/automations.css`、`app/static/automations.js`、`app/static/ezviz_center.js`、`app/static/h5.html`、`app/static/index.html`、`app/static/scene_editor.js`
- `app/adapters/platform.py`、`app/core/container.py`、`app/domain/executor.py`、`app/ezviz.py`、`app/ezviz_cloud.py`、`app/routers/ac_schedules.py`、`app/routers/aligenie.py`、`app/routers/appliances.py`、`app/routers/automations.py`、`app/routers/media_health.py`、`app/routers/tv.py`、`app/scenes.py`
- `tests/scene_editor.cjs`、`tests/test_p4_adapters_and_executor.py`、`tests/test_router_registration.py`、`tests/test_scene_camera_privacy.py`、`tests/test_scene_ownership.py`、`tests/test_scene_validation.py`、`tests/test_t01_device_executor.py`、`tests/test_t05_media.py`、`tests/test_t14_safety.py`
- `scripts/pc15_jobs_check.cjs`、`scripts/scene_editor_check.cjs`、`scripts/scene_privacy_check.cjs`
- `CHANGELOG.md`、`docs/handover.md`、`docs/known-issues.md`、`docs/project-status.md`、`docs/scene-ownership.md`、`docs/task-board.md`
