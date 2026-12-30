# PC-15 · 场景、规则与任务同步矩阵

范围：仅 `/admin`。默认 30 秒兜底，跟随管理后台统一的刷新频率、暂停、页面可见性、离线恢复与权限生命周期。首屏复用原 GET；到达步骤事件时只更新进度，收到结束或配置变更后重读授权的本地记录。弹出的规则过程窗口可在执行中重读该规则的阶段记录。没有额外的设备查询、控制、任务重放、数据迁移或独立定时器。

| 入口 | 触发与本地来源（路径省略 `/api`） | 局部更新与保留项 |
| --- | --- | --- |
| `/admin/scenes` | `scene.*`，`/scenes` | 场景最近动作、耗时、失败和跳过计数，打开的详情同步；按 ID 绑定，保留设备、动作目标与搜索条件。关联窗口为用户打开时的快照。 |
| `/admin/rules` | `automation.*`，`/automations`、`/automations/status/summary`、必要时 `/automations/merges` | 步骤、运行统计、延时队列与合并记录；保留搜索光标、筛选、所选规则、更多操作和滚动。执行过程窗口按执行编号保留折叠状态，仅读该规则最近 100 条 `/automations/logs/list`，关闭即退订。 |
| `/admin/schedules`、`/admin/workflows` | `schedule.*`、`workflow.*`，`/timers` 及 `summary`、`followups`、`checkpoints`、`runs?limit=60` | 启停、上次/下次、等待节点、步骤、最近运行、失败与耗时；保留列表／等待／记录页签、任务筛选和操作展开状态。历史明细为指定执行记录，后续续跑为新记录。 |
| 一次性计划 | `schedule.*`、`device.command_updated`，`/schedules` | 保留原表单；按既有权限显示取消入口。不根据动作事件推断执行结果。 |
| `/admin/plans` | `schedule.*`、相关 `device.command_updated`，`/{purifier,water-heater,oven}/schedules` | 仅当前计划类型，执行时段、保护、下次、记录与打开的详情；保留周期、启停筛选和草稿。烹饪模式仍仅用户主动编辑时读取。 |
| 规则／定时／工作流编辑页、专属计划编辑窗口 | 对应事件与列表 GET | 只更新预览中的线上状态或变更提示，不重建编辑表单。发现删除或配置变化时保留草稿、提示重新核对；仅客户端提示，非数据库乐观锁。 |
| `/admin/executions` | 上述执行事件，`/automations/activity`、`/timers/runs?limit=200`、有权限时 `/scenes` | 原口径：最近 12 个自动化批次、200 条定时及每个场景最后一次。第一页更新；第二页起保持原记录并提示，点击或回首页应用新数据。共用表格的操作记录同样处理。 |
| `/admin/analysis` | `automation.*`、`schedule.*`、`workflow.*`，`/automations/activity`、`/timers/runs?limit=200` | 北京时间近七日执行次数、失败、流程结束、定时明确回读。只更新改变的数字、统计日期和进度条。 |

## 事件与回读

- `automation`、`schedule`、`workflow`、`scene` 下的 `started` / `step` / `finished` 以规则、任务或场景 ID 定位。可携带 `status`、`step`、`action`、`duration_ms` 和相应 ID。`automation.log` 用于未进入执行批次的跳过等日志失效。不发送动作参数、设备详情、通知正文、错误原文。父层按权限筛选，受限账号未收到细粒度事件时仍依赖原受权 GET。
- `accepted` 为已受理，`running` 为执行中，`waiting_delay` 为延时，`waiting_state` 为等待状态。步骤按执行顺序计数，分支、并行与续跑不是固定百分比。事件展示最新进度，不作为持久化执行账本；详细结果仍以原接口为准。历史规则 `ok` 只显示已处理。
- `completed` 是流程结束。设备结果必须有明确回读才标已确认；场景内逐项没有明确确认字段、存在跳过或只下发时不显示整场景确认。定时统计不将等待、条件、跳过、通知或仅有场景汇总的执行计为设备已确认。部分失败、失败、取消单列。各流程原有调度、重试、回读及返回值不变。

## 离线验证

- `python -B -m unittest tests.test_pc15_jobs`：临时 SQLite 和模拟调用，4 项通过；Windows 沙箱须允许 asyncio 初始化本机回环。
- `node --test tests/pc15_tasks.cjs tests/pc_planner.cjs tests/pc15_ops.cjs`：13 项通过（含共享表格与状态口径相关回归）。
- `node scripts/pc15_jobs_check.cjs`：本机 Chrome、Playwright（可配置 `PLAYWRIGHT_PATH`），断网、纯模拟 GET、无应用服务器；搜索选区、滚动、选中、草稿、步骤、详情、分页与分析共 13 项通过。

以上不代表真实设备确认、实际调度触发、生产链路或长期运行已验证。
