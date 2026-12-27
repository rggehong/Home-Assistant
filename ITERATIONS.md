# 智能家居项目迭代记录

本文件记录每次可发布迭代的内容、影响与验证方式。今后的功能提交应在本文件顶部追加记录，且不得写入密码、令牌、私钥、摄像头验证码或家庭画面。

## 2026-12-27 — 自动化规则多时段支持、5 级冲突检测与智能安全合并（MTW-1 ~ MTW-4）
- **多时段模型与跨午夜区间评估（`app/automation/models.py`、`evaluator.py`）**：`ConditionNode` 新增 `time_windows: list[TimeWindowSpec]`（支持自定义时段名称、独立启停、开始/结束时间、每天/工作日/周末/自定义星期、跨午夜星期归属与全天 24 小时），采用 `[start, end)` 半开区间与多时段 `OR` 逻辑；严格区分「未设时间限制」与「所有时段均已停用」；100% 向下兼容旧版单时段规则。
- **5 级关系分类与智能合并/撤销（`app/automation/validator.py`、`store.py`、`routers/automations.py`）**：引入周分钟区间投影与延时跨时段溢出检测，将规则关系细化为 `互不干扰`（低干扰普通信息提示，不再误报黄色警告）、`建议合并`、`重复规则`、`潜在冲突`、`明确冲突`；新增 `automation_merges` 表与 4 个接口（`GET /api/automations/merges`、`POST /api/automations/merge/preview`、`POST /api/automations/merge/apply`、`POST /api/automations/merge/{merge_id}/revert`），仅允许 10 维逻辑完全等价的规则合并，合并前展示对比、经人工确认后才执行，保留原规则及历史执行日志并支持一键撤销；绝不未经确认修改实机规则。
- **H5 & Web 多时段卡片与 24h 时间轴（`app/static/automations.js?v=3`、`automations.css?v=4`）**：升级为多时段卡片组件（新增/复制/删除/独立启停/自动标注次日与重叠告警）、可视化 24 小时生效时间轴、5 级关系样式区分与合并前后对比/一键撤销面板。
- **验证**：新增 `tests/test_multi_time_window.py`（全覆盖多时段 OR、跨午夜边界、全停用区分、重叠单次触发、延时跨时段存活、5 级分类与安全合并/撤销）；**218/218 Python 单测 + 全量 Node 测试**通过；无头 Chrome 5 档移动端视口（`360×800`–`430×932`）零溢出验收通过、服务 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — 智能家居自动化规则系统全面优化（Automation System V2.0）
- **引擎可靠性与安全增强（`app/automation/engine.py`、`evaluator.py`、`models.py`、`store.py`、`validator.py`）**：统一使用 `Asia/Shanghai` 时区；未知/离线设备状态严禁默认视为关闭或条件成立；`TIME_RANGE` 新增 `date_start` / `date_end` 日期范围支持；新增 `parallel`（有界 4 并发 + 同设备冲突拦截）与 `notify`（复用 `app/alerts.py` 飞书通知）动作类型；新增静态规则完整性、互斥条件、并行冲突与跨规则循环触发检测器 `validator.py` 与运行时循环深度保护；新增只读模拟执行 `simulate_rule()`（仅读取真实设备状态并推演触发/条件/预期动作，绝不发送写指令）；SQLite 自动增量迁移 `category` 与 `priority` 字段（兼容旧库），并支持规则复制与执行成功率统计。
- **REST API 扩展（`app/routers/automations.py`）**：新增 `POST /api/automations/validate`、`POST /api/automations/{automation_id}/duplicate`、`POST /api/automations/{automation_id}/simulate` 三个接口（共 129 条路由，写接口统一 `require_same_origin`），`GET /api/automations` 自动附带每条规则的 `stats` 与 `conflicts`。
- **H5 & Web 自动化规则编辑器全面重构（`app/static/automations.js?v=2`、`automations.css?v=3`）**：采用中文自然语言结构（当发生 / 同时满足 / 执行操作 / 完成后 / 高级设置折叠），实时生成自然语言规则预览；彻底移除手填底层协议枚举值（如 `"1,2"`），升级为业务名称多选胶囊（如 `✓ 弱暖风`、`✓ 强暖风`）、布尔分段按钮与区间双输入；列表页支持搜索、分类筛选、成功率徽章、冲突告警、只读模拟推演、复制与滚动位置保持。
- **验证**：新增 `tests/test_automation_v2.py` 完整覆盖场景 A（夜间浴霸零冷水联动）、场景 B（退出暖风自动恢复并取消延时）、场景 C（强弱暖切换与重复上报防重触发）、场景 D（离线未知保护、只读模拟、冲突/循环检测、并行与通知）；**215/215 Python 单测 + 全量 Node 安全/UI 回归**全通；无头 Chrome 5 档移动端视口（`360×800`–`430×932`）全部 `0` 横向溢出、`0` 控制台报错、服务 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — 跨设备联动定时任务及可视化工作流编排（WF-1 ~ WF-3）
- **统一工作流编排引擎（`app/timer_workflow.py`、`app/timers.py`、`app/routers/timers.py`）**：在定时任务中心 V2.0 基础上增量扩展 8 类标准节点：`device_action`（设备控制）、`scene`（智能场景，含循环引用防护）、`delay`（秒/分/小时延时，SQLite `timer_workflow_checkpoints` 断点持久化支持服务重启续跑）、`wait_state`（真实设备状态轮询确认与超时策略）、`condition`（AND/OR 条件判断）、`branch`（IF/ELSE 条件分支）、`parallel`（有界并发执行并拦截同设备冲突动作）及 `notify`（复用 `app/alerts.py` `send_notice()` 飞书通知）。
- **触发器与安全边界增强（`app/automation/capabilities.py`、`app/alerts.py`）**：支持生效日期范围（`date_start` / `date_end`）与触发前置条件（`entry_condition`）；未知或离线设备状态严格禁止默认视为关闭或条件成立；`GET /api/timers/catalog` 新增 `condition_devices`（全部可读状态属性）与 4 套基于真实家庭设备的一键联动模板；新增 `GET /api/timers/checkpoints` 与 `DELETE /api/timers/checkpoints/{checkpoint_id}`（共 126 条路由）。
- **H5 可视化工作流编排器与执行追踪（`app/static/timers_v2.js`、`timers_v2.css`、`h5.html`）**：新建/编辑底部弹层新增「快捷定时 / 跨设备工作流」双模式切换、一键套用联动模板条、可视化步骤时间线、8 类节点一键添加面板、日期范围与前置条件折叠区及自然语言实时预览；主页支持待续跑延时工作流卡片与取消操作，执行记录页展示节点级追踪与分支走向详情。
- **验证**：新增 `tests/test_timer_workflow.py`（6 项核心单测覆盖 8 类节点、未知/离线安全策略、同设备并行冲突拦截、日期范围与重启断点续跑）；**210/210 Python 单测 + 全量 Node 安全/UI 回归**全通；无头 Chrome 实测 `360×800` ~ `430×932` 五档视口 `0` 横向溢出、`0` 控制台报错、服务 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — 定时任务中心 V2.0：持久化调度引擎、全设备能力扩展与 H5 UI 重构（TIMER-1 ~ TIMER-6）
- **统一设备定时能力模型（`app/automation/capabilities.py`、`device_hub.py`）**：为 `CapabilitySpec` 增补 `unattended_safe` / `supports_delay_off` 安全边界；新增 `tv.input_uri` 信号源切换与 `is_timer_action_allowed()` / `build_timer_catalog()`，禁止只读/未验证设备（`ezviz` / `xiaomi-scale` / `ais-light`）、晾衣机机械升降与蒸烤箱无人值守高温烹饪进入通用定时。
- **SQLite 持久化定时调度中心（`app/timers.py`、`app/routers/timers.py`、`app/main.py`）**：新建 `timers` / `timer_followups` / `timer_runs` 三表与 13 个 `/api/timers*` REST 接口（全部 `require_token`，写接口统一 `require_same_origin`）；支持单次、倒计时、每天、工作日、周末、自定义星期、多动作序列、持久化延时关闭（服务重启自动恢复）、原子抢占防重复触发、错过执行保护（`skip` / `compensate_off`）、手动立即执行（不破坏周期 `next_run_at`）及失败重试；完整保留旧版 `/api/schedules` 与奥普 30 分钟原子定时兼容。
- **H5 定时任务中心 UI 重构（`app/static/timers_v2.css`、`timers_v2.js`、`h5.html`、`h5.js`）**：主页升级为任务管理优先布局（真实调度状态指示、3 指标精简统计、`全部任务 / 待执行 / 执行记录` 分段切换、任务卡片开关/编辑/复制/立即执行/记录/删除、待执行延时关闭与旧版快捷定时兼容区）；新建/编辑底部弹层支持按房间分组动态设备与场景选择、动态参数控件、快捷倒计时高亮与自然语言预览；执行记录页支持状态/任务筛选、分步设备回执详情与失败重试。
- **验证**：新增 `tests/test_timers_v2.py`（5 项核心单测）并更新 `tests/test_router_registration.py`（124 条路由）；**204/204 Python 单测 + 全量 Node UI/安全回归（含 `test_timer_safety.cjs` 6/6）**全通；无头 Chrome 实测 `360×800` / `375×812` / `390×844` / `393×852` / `430×932` 五档视口全部 `0` 横向溢出、`0` 控制台错误、服务 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — 索尼电视遥控器 UI/UX 布局及状态反馈专项优化（TV-UI-0 ~ TV-UI-3）
- **根因修复（电源按钮无状态变色）**：定位 `#tvPowerButton` 虽然已被 `renderTV()` 正确切换 `is-on`，但 `h5_devices.css` 的 `#tvView .remote-key` 选择器权重 `(1,1,0)` 覆盖了 `h5.css` 的 `.remote-power.is-on` `(0,2,0)`。在 `h5_theme_v21.css` 建立 `#tvView #tvPowerButton.remote-power` 全状态样式（`is-on` 品牌蓝 `#0066CC` + 白色图标、`is-off` 中性灰、`is-pending` 浅蓝等待态、`is-offline` 离线弱化态），与首页电视卡片视觉语义完全一致。
- **状态同步与防连点（`app/static/h5.js`）**：`renderTV()` 同步维护 `is-on`/`is-off`/`is-offline`/`is-pending`、真实 `mute===true` 高亮、真实 `volume` 数值展示（无值仅显示 `VOL`）并联动刷新首页电视卡片；`sendTVCommand()` 对电源指令增加 `tvPowerPending` 防重复点击与失败自动回滚。
- **空间重构与去重边框（`app/static/h5.html`、`h5_theme_v21.css`）**：去除外层 `.tv-card` 重复矩形边框仅保留单层圆角 `.tv-remote`；方向键由 `168px` 自适应收敛至 `148px`（小屏 `128px`）；释放空间分配至下半部分三列控制区（返回/静音/主页/菜单统一线性图标+文字、`44px` 触控区、`10px` 纵向间距，音量条 `98px` 等高对齐并去除厚重阴影）；新增轻量分隔线独立「一键清理后台应用」辅助区；重构信号源选择器为双层无黑框样式（`当前信号源` + 信号源名称 + 下拉箭头）；底部增加 `safe-area-inset-bottom` 留白。
- **验证**：静态资源递增为 `h5_theme_v21.css?v=11` / `h5.js?v=80`；**199/199 Python 单测 + 全量 Node 测试（含 `test_tv_refresh` 11/11）**全通；无头 Chrome 实测 `360×800` / `390×844` / `393×852` / `430×932` 四档视口全部单屏无滚动、`0` 横向溢出、电源键实测 `rgb(0, 102, 204)` + `rgb(255, 255, 255)`（本地提交，未推送远端）。

## 2026-12-27 — 首页设备卡片关键运行参数专项优化（统一摘要引擎 + 全设备指标）
- **统一设备卡片状态摘要（`app/static/home_dashboard.js`、`h5_theme_v21.css`、`h5.html`）**：抽取纯函数 `buildDeviceTelemetrySummary(kind, data, ctx)`，按「故障异常 > 离线/待授权 > 运行状态 > 核心实时参数 > 次要参数」优先级动态生成单行 `·` 分隔摘要，统一单位（`℃` / `W` / `%` / `K` / `min`）并支持语义化红色异常状态，零新增接口请求与零新增轮询。
- **史密斯净水机**：直接复用 `/api/purifier` `metrics[key="hot_water_temperature"]` 真实水温，升级为 **`加热中 · 100℃ · TDS 22`**（停热仍显示实际水温；缺实际水温时仅以 `设定XX℃` 显式回退，绝不冒充实际水温）。
- **全屋 16 张卡片增量优化**：修复格力空调大小写模式键导致模式名丢失的缺陷，支持 `制热 · 22℃ · 室温22℃`、`已关闭 · 室温18℃`、`化霜中`/`自动清洁中`/`8℃保温` 与 `KFR-72LW` 自动模式隐藏设定温度；燃气热水器区分为 `待机 · 设定45℃` / `加热中 · 水温XX℃` / `零冷水` / 故障；欧普照明增加色温（`已开启 · 100% · 5700K`）；插座区分 `0W` 与空值及故障；追觅支持清扫进度与电量；好太太修复字段映射并继续禁用后台轮询；萤石按实际在线摄像头数统计（不暴露视频地址/凭据）。
- **验证**：新增 `tests/test_home_summary.cjs`（5 组单测全通），**199/199 Python 单测 + 全量 Node 安全/导航回归**通过；无头 Chrome `393×852` 实测 16 张卡片高度完全一致（`113px`）、`0` 横向溢出、`0` 文字截断（本地提交，待验收后推送）。

## 2026-12-27 — A6-AC / AC-6：最终文档收口与线上核验
- **线上只读核验通过**：`/h5` 加载 `v=9` / `v=79` 且 DOM 含 `#auxHeatRow`、`#acModeHint`、`#acDiagBadges`、`#acDiscoverButton`；`/api/devices?refresh=true` 客厅 `KFR-72LW` 全量新字段正常返回、卧室 `KFR-35GW` 严格隔离；`/api/capabilities` 输出 `16` 台设备 / `92` 项能力（`70` 可写、`15` 支持定时）；手机端（`192.168.0.110`）连续 7 次实操指令均 `200 OK`。
- **文档收口**：同步更新 `docs/api/DEVICE_CAPABILITY_MATRIX.md`、`docs/api/API_AUDIT_REPORT.md` 与 `README.md` 变更记录（本地提交，未推送远端）。

## 2026-12-27 — A6-AC / AC-4：H5 客厅空调模式约束交互、三态电辅热与诊断徽章
- **三态电辅热控件（`app/static/h5.html`、`h5_theme_v21.css`、`h5.js`）**：新增 `#auxHeatRow` 紧凑三态分段器（自动 / 开启 / 关闭），仅在具备 `auxiliary_heat_tri_state` 的客厅 `KFR-72LW` 上显示，非制热模式自动禁用并提示「仅制热」；主卧/次卧 `KFR-35GW` 保持隐藏不受影响。
- **前端运行模式约束与互斥同步**：新增 `kfr72lwModeLocks()`，在 `auto` 模式禁用温度环与加减键及睡眠/静音/强劲/电辅热，在 `dry` 模式强制显示并锁定低风速且禁用睡眠/静音/强劲/电辅热，在 `fan` 模式禁用睡眠/静音/强劲/电辅热；`#acModeHint` 展示简短禁用原因；`quiet` 与 `turbo` 切换时乐观互斥清零；新增 `.is-mode-disabled` 虚线弱化态区分于普通关闭态。
- **只读诊断徽章**：新增 `#acDiagBadges`，仅在 `defrost` / `auto_clean` / `steady_heat` 为 `true` 时显示轻量胶囊标识，常规状态下零占位。
- **验证**：静态资源递增为 `h5_theme_v21.css?v=9` / `h5.js?v=79`，全量 **199/199 Python 单测 + 全量 Node 安全/导航回归**全通，服务 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — A6-AC / AC-3：客厅格力空调模式约束、三态电辅热（AssHt）与只读诊断字段
- **多列状态读取支持（`app/gree_feedback.py`）**：`read_status` / `set_verified` 兼容 `str | Sequence[str]`，保留卧室 `KFR-35GW` 单字段行为同时支持客厅 `KFR-72LW` 读取已证实的扩展字段元组。
- **客厅 `KFR-72LW` 专属三态 `AssHt` 与模式约束（`app/main.py`）**：
  - 接入实机只读对照定型的 `AssHt` 三态映射（`off`=0 / `on`=1 / `auto`=2），新增 `Command.auxiliary_heat_mode`（兼容旧 `auxiliary_heat` 布尔字段），卧室 `KFR-35GW` 未实测前继续保持 HTTP `422` 保护。
  - 新增 `_validate_kfr72lw_mode_constraints()` 并结合在线实时模式校验（`auto` 禁调温/睡眠/静音/强劲/电辅热；`dry` 强制低风且禁睡眠/静音/强劲/电辅热；`fan` 禁睡眠/静音/强劲/电辅热；`cool` 禁电辅热；`quiet` 与 `turbo` 互斥且开启其一自动清零另一项）。
  - `_serialize()` 补齐 `capabilities.xfan`、`auxiliary_heat_tri_state`、`mode_constraints`、`defrost_status`、`auto_clean_status` 及顶层 `auxiliary_heat_mode`、`steady_heat`、`power_save`、`defrost`、`auto_clean`、`timer_on`、`timer_off`。
- **统一能力模型与自动化引擎复用（`app/automation/capabilities.py`、`device_hub.py`）**：新增 `ASS_HEAT_MODE_OPTIONS` 与 `validate_ac_mode_constraints()`，仅对具备 `mode_constraints` 标记的 `KFR-72LW` 生效，拦截非法自动化动作。
- **验证**：新增 `tests/test_ac3_kfr72lw.py`（5 项用例），全量 **199/199 Python 单测 + 全量 Node 安全/导航回归**全通，线上只读回读核验成功，`SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — A7：全量回归验收（A6-1 ~ A6-5 阶段汇总）
- **单测与前端回归**：`deploy/verify-and-restart.sh` 全通，**194/194 Python 单测 + 全量 Node 安全/导航回归**零失败，服务 `SERVICE_HEALTHY`（3/3 格力空调在线），启动日志无异常报错。
- **线上只读冒烟验证（16/16 通过，零真实设备写入）**：
  - `/health`（`200`）、`/h5`（确认加载 `h5_theme_v21.css?v=8` 与 `h5.js?v=78`）、`/desktop`（`200`）；
  - 未鉴权访问 `/api/capabilities`、`/api/automations/capabilities`、`/api/water-heater`、`/api/aligenie/setup`、`/api/aligenie/personal/setup` 与跨域 `POST /api/discover` 均被拦截（`401`）；
  - 鉴权只读 `GET /api/capabilities` 返回 `version=1.0`、`16` 台设备实例（13 类静态 + 3 台空调）、`85` 项能力（`66` 可写、`15` 支持定时），`ais-light` 如实标记 `unverified`；
  - `GET /api/automations/capabilities` 返回 `registry_version=1.0`（`16` 台设备）；
  - `GET /api/water-heater` 返回脱敏 `mqtt_diagnostics`（零敏感键泄露）；
  - `GET /api/aligenie/setup` 与 `/api/aligenie/personal/setup` 均包含 `Cache-Control: no-store` 且默认无敏感密钥泄露；
  - `GET /api/overview` 返回 `200`。
- **仓库安全审计**：无 `.env`/`.pem`/`.key` 纳入版本控制；`cb4a1f1..HEAD` 的 `app/` 新增代码中无疑似硬编码长密钥。
- **待用户决策**：全部 6 个本地提交（A6-1 ~ A6-5 + A7 验收记录）当前位于本地 `main`，尚未推送至 `origin/main`。

## 2026-12-27 — A6-5：前端轮询显式化、ais-light 评估决策与手动重新发现空调入口
- **手动重新发现空调（`app/static/h5.html`、`h5_theme_v21.css`、`h5.js`）**：在不影响 `#controlView` 单屏无滚动布局的前提下，于 `#acInfoDialog` 底部新增「重新发现空调」按钮，接入已有 `POST /api/discover`（带 `require_token` + `require_same_origin`），提供扫描禁用态、结果反馈与列表实时刷新；资源版本递增为 `h5_theme_v21.css?v=8` / `h5.js?v=78`。
- **前端轮询策略收口（`app/static/h5.js`）**：复核全部设备视图显式轮询周期（`hood`/`oven` `10s`、`hotata` `0` 禁用轮询），显式补齐 `scenes: 0`、`automations: 0`，避免编辑自动化草稿时后台刷新覆盖未保存内容。
- **`ais-light` 评估结论**：经核查环境配置，`AIS_LIGHT_PID` 与 `AIS_LIGHT_SECRET` 均未配置，且 AIS 应用层绑定无法通过普通蓝牙配对完成；按真实性约束**暂缓接入前端控制卡片**，在能力注册表中继续保持 `unverified` 只读标注。
- **验证**：全量 **194/194 Python 单测 + 全量 Node 安全/导航回归**全通，服务健康检查 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — A6-4：全部设备能力补齐（注册表 + device_hub 全设备覆盖）
- **索尼电视扩展能力（`tv`）**：基于 `app/sony.py` 真实协议补齐 `volume`（`0–100%`）、`mute`、`remote`（11 个真实按键，指令下发不伪造回读确认）与 `launch_app`（`bilibili` / `iqiyi` / `iptv` / `netease`）。
- **新增剩余 4 类设备至注册表与 `device_hub`**：
  - `hotata`（好太太晾衣机）：按需读取固定使用 `force=False`（绝不恢复后台轮询以免影响官方 App），支持 `light`、`disinfection`、`motor_mode`（只读）与 `action`（`up`/`down`/`stop`/`best_position`）。
  - `ezviz`（萤石摄像头）：只读监测 `online_count`、`total_count`、`all_online`（禁止写入）。
  - `xiaomi-scale`（小米体脂秤）：只读汇总 `latest_kg`、`count`（复用 `summary()`，不触发 BLE 扫描，禁止写入）。
  - `ais-light`（蓝牙灯具）：如实标记 `verification_status="unverified"` / `availability="unverified"` 并禁止自动化写入，待实机绑定验证后再开放。
- **格力空调精确化（`ac:*`）**：修正 `target_temperature` `step` 为 `0.5`（对齐 `main.Command` 的 `multiple_of=0.5`），并在 `AC_EXTRA_FLAGS` 中补齐 `xfan`（干燥防霉，仅在机型实际支持时动态暴露）。
- **验证**：新增 `tests/test_capabilities_a6_4.py`（4 项用例），全量 **194/194 Python 单测 + 全量 Node 安全/导航回归**全通，服务健康检查 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — A6-3：统一设备能力注册机制（Device Capability Registry）
- **新增轻量级能力注册中心（`app/automation/capabilities.py`）**：建立 `CapabilitySpec` / `DeviceSpec` 单一事实源（`REGISTRY_VERSION = "1.0"`），覆盖 `device_type`、`device_id`、`capability`、`display_name`、`property`、`action`、`event`、`data_type`、`allowed_values`、`min/max/step`、`unit`、`readable/writable`、`trigger/condition/action/schedule_supported`、`availability`、`constraints`、`confirmation_required`、`safety_level` 与 `verification_status`；动态适配格力空调机型能力，绝不虚构未支持的功能。
- **增量复用与参数校验（`app/automation/device_hub.py`）**：移除重复硬编码的选项/标签常量并由 `capabilities.py` 统一导出，`list_capabilities()` 直接基于注册表输出兼容格式；`execute_device_action()` 增加 `validate_action_against_registry()` 写前校验（拦截只读属性、越界数值与非法枚举值，蒸烤箱动作清单直接复用注册表）。
- **只读能力注册表接口（`app/routers/automations.py`）**：新增受鉴权保护的 `GET /api/capabilities`（返回 `version`、`devices`、`capabilities` 扁平清单与 `summary` 统计），`GET /api/automations/capabilities` 保持向后兼容并补充 `registry_version`。
- **验证**：新增 `tests/test_capabilities_a6_3.py`（5 项用例）并同步更新 `tests/test_router_registration.py` 路由快照，全量 **190/190 Python 单测 + 全量 Node 安全/导航回归**全通，服务健康检查 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — A6-2：华为 MQTT 状态可靠性优化（去重、乱序/重启/Retain 保护与脱敏诊断）
- **协议解析增强（`app/huawei_cloud/mqtt/protocol.py`）**：新增 `parse_protocol_timestamp`（兼容秒/毫秒时间戳、`YYYYmmddTHHMMSSZ` 与 ISO 8601），并在 `HuaweiMqttMessage` 上新增 `message_id`、`request_id`、`timestamp_seconds`、`sequence`（忽略 `-1` 占位符）及 `event_kind`（区分 `command_ack` / `state_report` / `event`）。
- **MQTT 连接与脱敏诊断（`app/huawei_cloud/mqtt_client.py`）**：支持 `set_message_meta_handler(topic, payload, retained)` 透传 Broker `retain` 标记并保持 2 参数回调兼容；追踪 `connection_state`、`connected`、`subscribed`、`subscription_filters`、`subscription_qos`、`generation`、`last_connected_at`、`last_disconnected_at`、`last_disconnect_reason`（脱敏且同步脱敏错误日志）、`reconnect_count` 与 `last_message_at`，严禁暴露凭据或原始报文。
- **去重、保序、Retain 与重启容错（`app/water_heater.py`）**：新增有界过期去重缓存（上限 `512` / TTL `300s`，无标识报文按 `(dev_id, sid)` `2s` 连续重复指纹抑抖且不误丢 `on->off->on`）；按 `(dev_id, sid)` 维护序号与时间戳水位，兼容设备重启/序号归零（`seq` 回落 `≥1000`）与时钟回跳（`ts` 回跳 `≥3600s`），不盲目丢弃缺失排序字段的报文；`retain` 快照仅在冷启动或时间戳更新时采纳，不覆盖已观察到的实时状态；严格区分 `published` / `gateway_acked` / `state_confirmed` / `unconfirmed` / `rejected` / `failed` 阶段并在 `status()` 中返回脱敏 `mqtt_diagnostics`。
- **验证**：新增 `tests/test_mqtt_reliability_a6_2.py`（11 项模拟用例），全量 **185/185 Python 单测 + 全量 Node 安全/导航回归**全通，服务健康检查 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — A6-1：API 安全加固（严格同源校验 + 可信代理 + AliGenie 高权限脱敏）
- **严格同源与可信代理校验（`app/main.py`）**：将 `require_same_origin` 升级为标准化 `(scheme, host, port)` 三元组精确比对，拒绝子串伪造、userinfo、错端口/错协议与 `Sec-Fetch-Site: cross-site`；仅在直连对端为回环或 `GREE_TRUSTED_PROXIES` 时信任 `X-Forwarded-Proto`；为显式携带合法 `X-API-Token` / `Bearer` 的非浏览器客户端放行。
- **全写接口统一覆盖**：将 `POST /api/auth/logout` 与 `app/routers/automations.py` 全部写路由统一挂载为 `Depends(main.require_same_origin)`，消除全部重复包装函数。
- **AliGenie 敏感凭据纵深保护（`app/routers/aligenie.py`）**：`GET /api/aligenie/setup` 与 `GET /api/aligenie/personal/setup` 强制添加 `Cache-Control: no-store` 与 `Pragma: no-cache`，默认脱敏；`?reveal=true` 仅允许携带合法 API Token 请求，纯 Cookie 会话返回 `HTTP 403`。
- **验证**：新增 `tests/test_security_a6_1.py`（8 项安全回归测试），全量 **174/174 Python 单测 + 全量 Node 安全/导航测试**全通，服务健康检查 `SERVICE_HEALTHY`（本地提交，未推送远端）。

## 2026-12-27 — 全量 API 接口审计与 Phase R1–R3 修复（自动化 P0 缺陷 + 能力扩展 + 同源安全统一）
- **API 资产与能力审计归档**：新增 `docs/api/API_INVENTORY.md`（106 条路由 + 协议通道）、`docs/api/DEVICE_CAPABILITY_MATRIX.md`（15 类设备全链路矩阵）与 `docs/api/API_AUDIT_REPORT.md`。
- **Phase R1（P0/P1 缺陷修复，`app/automation/device_hub.py`）**：修复自动化引擎调用 `main_module.opple`（应为 `opple_light`）导致的 100% `AttributeError`；修复空调目标温度传入 `temperature`（应为 `target_temperature`）导致的 100% `HTTP 422`；统一所有设备动作的诚实回读确认判定（不再无条件返回 `confirmed=True`，且热水器不再以缓存字段掩盖 `command_confirmed=False`）。
- **Phase R2（能力扩展与 MQTT 防乱序）**：`app/automation/device_hub.py` 补齐格力空调按机型能力动态暴露的 `fan_speed`/`vertical_swing`/`horizontal_swing`/`sleep`/`light`/`quiet`/`lower_outlet`/`anti_direct`/`turbo`/`health`、油烟机风速/延时/烟灶联动/清洁锁屏、净水机保温温度/补水模式、蒸烤箱（`oven`）及追觅扫地机（`dreame`）10 项动作；`app/water_heater.py` 为华为 MQTT 入站报文增加基于时间戳的乱序旧包丢弃保护。
- **Phase R3（安全一致性与轮询显式化）**：抽取共享 `main.require_same_origin(request)` 消除 4 份重复实现并覆盖全部鉴权写接口；`GET /api/aligenie/setup` 与 `GET /api/aligenie/personal/setup` 默认脱敏密钥（显式 `?reveal=true` 才返回）；`app/static/h5.js` 显式列出 `hood`/`oven` `10_000ms` 轮询周期。
- **验证**：新增 `tests/test_api_audit_fixes.py`（7 项专项用例），全量 **166/166 Python 单测 + 全量 Node 安全/导航回归**全部通过，服务健康检查 `SERVICE_HEALTHY`。

## 2026-12-27 — 空调控制页（#controlView）UI/UX 专项缺陷审计与增量修复
- **顶部背景无缝衔接与图标统一**（`h5.html`、`h5_theme_v21.css`）：同步首屏防闪烁脚本读取 `smartHomeThemeV3`（默认 `neutral`），移除空调页顶部 `bg-ambient` 与 `.climate-card::before` 叠加光晕，消除状态栏/导航/卡片之间的灰蓝暖分层；统一顶部 4 枚功能图标尺寸（`18px` / `40×40px` 触控区）并与左返回箭头垂直居中。
- **温度仪表盘几何对齐与状态语义修正**（`h5.js`、`h5_theme_v21.css`）：修正滑块半径由 `42%` 至 `46.5%` 并收紧 `11px` 圆弧轨道，使滑块精确居中于圆弧中心线；以绝对定位 `°C` 单位实现温度数字几何居中并增大内圈空间，消除室温文字截断与圆弧重叠；补全自动/制冷/除湿/送风/制热 5 档语义色，关机态仪表盘与选中模式退为中性灰，电源键仅表达开关状态避免与模式色混淆。
- **房间/机型去重、IP 收纳与舒适功能矩阵修复**（`h5.html`、`h5.js`、`h5_theme_v21.css`）：房间切换栏增加实时运行状态圆点，卡片标题改为机型标识（`格力柜机 · KFR-72LW` / `格力挂机 · KFR-35GW`）与实时运行状态徽章；将 IP/设备编号/协议/固件收纳至「设备信息」诊断弹层；修复 `.switch-card` `display: flex !important` 覆盖 `[hidden]` 导致不支持能力（客厅防直吹、卧室下出风、全屋辅热）误显并报 422 的缺陷，重构为对称 `3×2` 网格并增加非纯色激活圆点与虚线禁用态；消除 `上下扫风 / 上下扫风` 字段与选项值重复。
- **验证**：159 项 Python 单测 + 全量 Node 安全/导航回归全通，无头 Chrome 实测 `375×667` / `390×844` / `393×852` / `430×932` 及深色模式 `0` JS 报错、`0` 横向溢出。

## 2026-12-27 — 全局 UI 配色体系重构与现代极简 Design System V3.0
- **全局 Design Tokens 架构**（新增 `app/static/design_tokens.css`，升级 `h5_theme_v21.css`、`theme_manager.js`、`desktop_polish.css`）：移除大面积灰绿色背景与绿色渐变，确立 `#F5F5F7` 中性浅灰画布、`#FFFFFF` 纯白卡片、`#1D1D1F` / `#526071` 清晰字阶、`#E5E7EB` 边框、`#007AFF` / `#0066CC` 品牌蓝主色及 `#0B0C0E` 纯净深色模式；清理 `h5.css`、`styles.css`、`scenes_alerts.css`、`purifier.css`、`water_heater.css`、`automations.css`、`h5_v2.css`、`h5_polish.css`、`h5_devices.css`、`h5.js` 中分散的硬编码旧版绿色色值。
- **设备状态与局部语义色规范**：首页与桌面总览卡片统一保持 `#FFFFFF` 纯白表面（禁止整卡大面积染色），清晰区分运行中（`#16A34A` 状态点 + 品牌蓝交互）、已关闭、待机、离线（`#9CA3AF` 降权图标 + 高对比度说明）与异常（`#DC2626` 局部标识）；在设备详情页引入克制语义色（空调制冷冰川蓝、制热/热水器/浴霸/蒸烤箱暖橙、照明暖黄、净水机清水蓝、安防蓝紫、插座品牌蓝），并将桌面端电视遥控器重构为现代极简浅色触控面板。
- **验证**：159 项 Python 单测 + 全量 Node UI/安全测试全通；无头 Chrome 全站 H5（17 视图 + 浅/深色 + 主题弹层）与桌面端（5 工作区）实测 0 横向溢出、WCAG AA 4.5:1 对比度达标。

## 2026-12-26 — 自定义智能自动化引擎 V1.0（事件驱动 + SQLite 持久化 + 可视化编辑器）
- **通用规则引擎与数据模型**（新增 `app/automation/`、`app/routers/automations.py`）：建立独立于前端页面的事件驱动自动化引擎，支持 6 类触发器（`time`、`device_state`、`device_online`、`device_offline`、`sensor_value`、`schedule`）、13 种条件运算符（`AND`/`OR`/`NOT`、`EQ`/`NE`/`GT`/`GTE`/`LT`/`LTE`/`IN`/`NOT_IN`/`BETWEEN`/`STATE_DURATION` 及跨午夜时段 `TIME_RANGE`）和 10 类动作（设备开关/模式/设值、`delay`、`wait_until`、`condition`、`action_group`、`cancel_task`、`execute_scene`）；复用现有全屋设备通信协议、鉴权与同源校验，不改动既有 MQTT Topic/Payload。
- **SQLite WAL 持久化与重启恢复**（`data/automations.db`）：持久化规则、执行实例、延时任务（创建/延长/重置/取消/服务重启自动恢复）、设备归属权与执行日志；内置重复状态去重、同规则防重入、有限重试回读确认、设备离线诚实报错与用户手动覆盖优先（热水器/浴霸/插座/照明/净水机手动指令接入 `on_manual_control`）。
- **预置示范规则「夜间浴霸智能热水联动」**：每日 `21:00–06:00` 奥普浴霸进入强暖/弱暖时检查燃气热水器零冷水，仅在关闭时由自动化开启并创建持久化 `300s` 自动关闭任务（不接管用户手动开启的零冷水）；强暖↔弱暖切换不误退出；浴霸关闭加热后校验真实状态并立即关闭自动化开启的零冷水、取消未到期延时任务。
- **H5 与桌面端可视化编辑器**（新增 `app/static/automations.js`、`automations.css`）：在「场景」模块新增 `快捷场景 | 自动化规则` 分段切换，提供无代码 WHEN/IF/THEN/EXIT 编辑器、运行中延时任务实时管理与可筛选执行日志。
- **验证**：159 项 Python 单测（含 `tests/test_automation_engine.py` 6 项端到端用例与 `tests/test_router_registration.py` 110 条路由登记）+ 全量 Node UI/安全测试全通；无头 Chrome 实测 H5（`393×852`）与桌面端渲染及 `/api/automations/*` 只读接口均正常。

## 2026-12-26 — UI/UX V2.1 沉浸式多主题、统一色彩规范、全局返回导航与首页高频控制升级
- **沉浸式视觉与多主题系统 V2.1**（`h5_theme_v21.css`、`theme_manager.js`、`warm_home.webp`）：独立全屏背景渲染层 + 4 套主题（自然轻奢/冰川科技/温暖家居/静谧夜色）+ 跟随系统深浅色 + 自定义背景图压缩与亮度自适应遮罩 + 设备局部克制氛围光。
- **全局语义化色彩体系**：统一 18 项标准 Design Tokens（`--color-primary: #327864` 等），消除跨设备橙绿混用与硬编码色值，统一 H5 与桌面端卡片材质、图标底色、阴影与快捷按钮风格。
- **统一 AppBar 与上下文感知返回栈**（`app_nav.js`、`tests/test_navigation.cjs`）：全站 17 页面统一极简左箭头（`44×44px` 触控区）、真实历史返回栈、滚动与筛选状态保留、弹层优先关闭与系统返回手势兼容。
- **首页高频快捷控制与热水器/净水机体验**：底栏第二项改为「电视」、常用场景「沐浴准备」前置至「开始烹饪」前、修复横向滑动刷新回弹；索尼电视置顶并支持一键电源；空调卡片实时显示室温；净水机新增「加热」开关、燃气热水器新增「零冷水」开关（服务端 5 分钟自动关闭倒计时，修复实时状态同步并取消日常高频二次弹窗）。

## 2026-12-26 — 智能家居移动端 UI/UX 全局深度重构 V2.0（单屏无滚动 + 场景操作优先）
- **V2.0 统一 Design System**（新增 `app/static/h5_v2.css?v=2`）：落地低饱和度松绿主题（`#387D68` / `#E7F1EC` / `#F4F6F5` / `#FFFFFF` / `#202723`）及自动深色模式；顶部移除重型圆形图标背景框并压缩高度至 44px；底部导航轻量化为顶部细指示条 + 语义图标文字。
- **空调控制页单屏无滚动专项重构**（`#controlView`）：紧凑温控圆盘（`clamp(138px, 18.2vh, 156px)`，模块高度缩减 35%）、3 列等宽带图标风向选择格、4×2 语义图标功能控制矩阵（睡眠/屏显/静音/下出风/防直吹/强劲/健康/辅热），在 `390×844`、`393×852`、`402×874`、`430×932` 四大主流尺寸下全部 **100% 单屏零滚动**。
- **智能场景页操作优先信息架构重构**（`app/static/scenes_alerts.js?v=2`）：全屋状态压缩为单行轻量化指标条 + 「设备状态 ›」Bottom Sheet；核心常用场景置顶为 2 列语义图标卡片网格，独立区分「详情」（规则 Bottom Sheet）与「执行」入口，保留逐台设备回读确认与底部轻量化运行中设备列表及飞书告警配置。
- **全量其余设备单屏紧凑化**：米家插座升级为 4 列语义图标矩阵、史密斯油烟机升级为 3 列功能矩阵、史密斯蒸烤箱/索尼电视/欧普照明/奥普浴霸/好太太晾衣机/萤石摄像头/天猫精灵/定时页在 `393×852` 下全部达成 **100% 单屏零滚动**（11/17 视图零滚动，动态列表与历史记录页按需平滑滚动）。
- **验证**：147 项 Python 单测 + 59 项 Node UI/安全测试全部通过；无头 Chrome 实测 `375×667` / `390×844` / `393×852` / `402×874` / `430×932` 全部 0 JS 报错、0 横向溢出，场景 Bottom Sheet 交互验证通过。

## 2026-12-26 — 空调控制页及全站 H5 移动端底部溢出与滚动裁切根治
- **根因定位**：
  1. `h5.css` 第 509–546 行将 `#controlView` 锁死在 `grid-template-rows: minmax(0, 1.08fr) minmax(0, 0.92fr)` 固定比例网格，并对 `.climate-card` 与 `.control-panel` 施加 `overflow: hidden`，导致底部功能开关（防直吹/强劲风/健康/辅热）向下溢出被硬裁切且无法滚动。
  2. `h5.css` 第 879/1127/1214 行将 `#plugView`、`#hotataView`、`#xiaomiScaleView` 等单卡片滚动容器设为 `display: grid`，在小屏（`375×667`）下导致网格行被钳制、子元素底部超出可滚动范围。
  3. `h5.css` `@media (max-height: 720px)` 曾隐藏 `.control-panel .section-title` 并压缩按钮/拨盘尺寸。
- **彻底修复**（`app/static/h5_devices.css?v=7`）：
  - 统一 `.app-shell` 为 `100dvh` 弹性列布局，顶部与底部 `.view-nav`（完整保留 `env(safe-area-inset-bottom)` 安全区）严格固定不收缩（`flex: 0 0 auto`）。
  - 将全部 17 个视图容器统一升级为可滚动内容视口（`flex: 1 1 0%; min-height: 0; overflow-y: auto; padding-bottom: 24px`），单卡片视图激活态统一为 `display: block` 避免 Grid 行高钳制；`#controlView` 改为自然堆叠弹性流，温度环 `− / ＋` 居中对齐，取消小屏暴力压缩。
- **多尺寸真机实测验证**：覆盖 `360×740`（Android）、`375×667`（iPhone SE 小屏）、`390×844`（iPhone 14）、`393×852`（iPhone 16 Pro）、`430×932`（iPhone 16 Pro Max），空调页全部 18 个交互控件 `elementFromPoint` 命中率 100%、底边距导航栏净空 24px、0 裁切、0 横向滚动；其余 16 个视图在 `375×667` 下全部 0 底部遮挡；147 项 Python + 59 项 Node 回归测试全通。

## 2026-12-26 — 第二轮全设备 H5 UI/UX 深度审查与 ≥90 分达标重构
- **消除全局卡片套娃**：将 12 个设备页外层容器转为透明画布堆叠，各核心功能区直接以纯白（深色模式 `#18181B`）独立卡片浮于画布之上，彻底消除三层嵌套边框与奥普浴霸异常留白。
- **专项审查缺陷清零**：
  - 史密斯蒸烤箱：对齐后端实况字段（`device_status` / `temperature` / `modes` / `default_min`），解决运行态识别与切模式时长显示问题，优化定时表单双行排版。
  - 史密斯燃气热水器：合并重复调温控件，在主视觉区提供步进后内联「确认调整」栏，并将用水模式升级为 4 键分段按钮。
  - 索尼电视：解除 `.tv-remote` 660px 限高截断、开启视图滚动并居中底部键区，使「一键清理」与「直接切换信号源」完整容纳于遥控器底座内。
  - 追觅扫地机 X30：折叠 10 项低频高级开关使页面高度由 1809px 降至 1282px，修复耗材百分比换行与 2 列进度条布局。
  - 奥普浴霸 / 净水机 / 欧普灯 / 插座 / 晾衣机 / 电子秤 / 天猫精灵 / 定时页：修复深色浴霸按钮底色、净水机孤立尾卡跨列、插座 `<1%` 精准负载、空调自适应风向列与电源图标统一、电子秤空期 `—` 展示与零截断、定时页无截断下拉选择器。
- **验证**：147 项 Python 单测 + 59 项 Node 安全测试全部通过；无头 Chrome `393×852 @2x` 全部 15 个视图 **0 JS 异常、0 横向溢出、0 过小触控目标（<34px）、0 文字截断**，非破坏性交互实测 100% 通过。

## 2026-12-26 — 全设备 H5 控制界面产品级 UI/UX 重构与真机视口巡检
- **统一 Design System**：新增 `app/static/h5_devices.css?v=2`（浅色暖白灰 + 自动深色模式双主题，Apple Home × 米家 × Aqara Home 设计规范，全量 14 类设备统一间距、开关对齐、字号与触控反馈）。
- **逐设备专属面板重构**：
  - 格力空调：动态制冷/制热/除湿环形光晕 + 线性 SVG 模式选择条 + 横向苹果风功能开关卡。
  - 欧普智能灯：动态亮度/色温氛围灯盘 + 真实 2700K–6500K 光谱滑块 + 4 档一键氛围预设（夜灯/暖光/自然/明亮）。
  - 米家智能插座 3：实时功率负载仪表条 + 首屏快捷「定时开关」操作条 + 折叠式断电记忆与过载配置。
  - 奥普浴霸：动态热感/换气状态主视觉 + 首屏独立照明开关 + 2 列模式与 30 分钟定时磁贴。
  - 史密斯净水机/热水器：净水 TDS 专属青蓝主卡、热水器大号水温步进器与三键快捷热控。
  - 史密斯油烟机/蒸烤箱（`kitchen_panels.js?v=5`）：彻底区分油烟机风速脉冲仪表控制台与蒸烤箱腔体监测/步进烹饪/定时控制台。
  - 索尼电视：磨砂质感工业级虚拟遥控器与 4 枚精工快捷应用徽章。
  - 好太太晾衣机：可视化晾衣杆升降轨道与金色最佳收衣点标尺 + 折叠式行程校准。
  - 追觅扫地机 X30：主清洁与基站任务分区、iOS 风格开关升级及 5 项耗材可视化寿命进度条。
  - 萤石摄像头/小米电子秤/天猫精灵：16:9 悬浮 LIVE 徽章安防视口、健康传感面板与语音指令胶囊。
- **验证**：无头 Chrome `393×852 @2x`（iPhone 16 Pro 视口）遍历 17 个 H5 页面 + 4 个深色模式页面截图巡检，0 JS 报错、0 横向溢出；147 项 Python 单测 + 6 组（59 项）Node UI/安全测试全部通过。

## 2026-12-26 — Web 桌面端（/desktop）商业级左侧导航与家庭总览重构

- 新增 `app/static/desktop_dashboard.js?v=1` 并升级 `app/static/desktop_polish.css?v=6`（`index.html`、`app.js?v=59`），与 H5 端统一为同一套商业级智能家居设计语言（浅色暖白优先 + 自动深色主题 + 1.75px 统一线性 SVG 图标 + 克制鼠尾草青与暖杏语义色）。
- 彻底告别原先 14 个设备纵向堆叠的超长页面，重构为 **固定 228px 左侧导航栏 + 5 大聚焦工作区**：「家庭总览」（4 项环境 KPI、8 大一键场景网格、房间筛选 + 4 列实时设备控制卡片且支持空调/照明/插座/油烟机一步开关）、「空调与定时」、「厨卫家电」、「全屋与影音」与「场景与告警」；点击总览卡片即可直达对应设备精调区，零删除原有功能与 API。

## 2026-12-26 — 修复油烟机/蒸烤箱控制请求失败并新增蒸烤箱定时烹饪功能

- 修复 `app/routers/appliances.py` 中 `hood_command` 与 `oven_command` 引用不存在属性 `main.PUBLIC_BASE_URL` 导致所有写入指令返回 HTTP 500 的缺陷，统一改用与 `purifier_command` 一致的 `same_origin` 校验；同步将 `app/ailink_kitchen.py` 的 `/device/invokeMethod` `profile` 收敛为官方 3 字段格式 `{deviceId, productType, deviceType}`。
- 新增 `app/oven_schedules.py` 蒸烤箱定时烹饪调度器及 `/api/oven/schedules` 增删改查接口（接入 `app/main.py` 后台常驻任务）：支持按北京时间 `HH:MM` 设定单次（执行后自动停用）/ 工作日 / 周末 / 每天定时启动任意模式、温度与时长，持久化至 `data/oven_schedules.json`（`0600`），并强制复用炉门闭合安全校验。
- 更新 `app/static/kitchen_panels.js?v=2`，在 H5 与桌面端蒸烤箱卡片内集成「定时烹饪任务」添加表单与启停/删除列表；新增 `tests/test_oven_schedules.py` 并更新 97 路由回归测试。

## 2026-12-26 — 接入史密斯油烟机与蒸烤箱，并新增厨房常规联动场景

- 新增 `app/ailink_kitchen.py` 及 4 条鉴权接口（`GET/POST /api/hood`、`/api/oven`），复用已有 AI-LiNK 家庭授权零配置接入 **史密斯油烟机（CXW-350-Q2CAi/Wi）**（电源、0–4 档风速/爆炒、照明、延时关机、烟灶联动、新风换气、清洁锁屏）与 **史密斯蒸烤箱（KZQ45-M1Wi）**（实时模式/温度/剩余时间/炉门/水箱/除垢状态读取，以及门闭合安全拦截下的电源、炉灯、暂停/继续/停止与 9 种常用烹饪模式启动）。
- 新增共享前端控制面板 `app/static/kitchen_panels.js?v=1` 并接入 H5（首页 2 列设备卡片含油烟机一步快捷开关 + `#hoodView`/`#ovenView` 精调页，`home_dashboard.js?v=3`、`h5_polish.css?v=6`、`h5.js?v=68`）与 Web 桌面端（`#desktopHood`/`#desktopOven`，`desktop_polish.css?v=5`、`app.js?v=58`）。
- 升级 `app/scenes.py` 为全屋 8 大场景：将油烟机与蒸烤箱安全纳入「离家全关」「安心睡眠」，并新增「开始烹饪」（油烟机中速+灶台照明+热水器零冷水+净水机加热）与「饭后净味」（油烟机低速+3分钟延时关机+关灯，不打断烹饪中的蒸烤箱）；`app/alerts.py` 同步纳入两台设备及蒸烤箱除垢提醒。

## 2026-12-26 — 修复奥普浴霸与米家插座并发误报离线，并升级全屋 6 大智能场景

- **根治 miIO UDP 并发冲突误报离线**：为 `app/aupu.py` 与 `app/plug.py` 的 `status()` 加上 `asyncio.Lock` 串行保护、3 秒读取缓存（写入命令时立即失效刷新）及 150ms 瞬时重试，解决首页并发查询 `/api/overview` 与 `/api/aupu`/`/api/plug` 时触发 UDP 冲突导致显示离线的问题。
- **修正首页设备字段映射（`home_dashboard.js?v=2`）**：修复米家插座读取 `on` / `electric_power`（快捷开关发送 `{ on }`）、奥普浴霸读取 `mode_name` / `light`、净水机读取 `control.heating`、燃气热水器读取 `preheat` / `burning`、追觅扫地机读取 `status_text`，并将 `/api/overview` 置后读取命中热缓存。
- **升级全屋 6 大联动场景（`app/scenes.py` + `app/alerts.py`）**：将史密斯燃气热水器（一键零冷水）、史密斯净水机（加热开关）与追觅扫地机（回充静音）纳入联动，完善「离家全关」「安心睡眠」「回家清凉」「回家温暖」，并新增「沐浴准备」（零冷水+浴霸强暖风照明）与「客厅影院」（电视开机+欧普观影暖光+扫地机回充静音）；同时将燃气热水器纳入全屋告警总览。

## 2026-12-26 — H5 智能家居商业级产品体验与首页信息架构重构

- 新增商业级首页总览模块 `app/static/home_dashboard.js?v=1` 与设计体系 `app/static/h5_polish.css?v=5`（`h5.html` / `h5.js?v=67`），参考 Apple Home、米家与 Aqara Home 重构信息架构：
  - **首页总览**：顶部「我的家」+ 实时环境摘要 + 消息告警铃铛红点角标；中部「常用场景」横向快捷执行胶囊；主区域「房间分类筛选 + 2 列统一尺寸实时设备控制卡片」，高频设备（3 台格力空调、欧普照明、智能插座）支持卡片内一步快捷开关与清晰在线/离线/运行/执行中反馈。
  - **导航重构**：将原 14 项横向滚动品牌字底栏重构为固定 4 标签线性 SVG 图标导航栏（首页 / 空调 / 场景 / 定时），进入具体设备控制页自动呈现原生风格「‹ 返回」子页导航栏。
  - **全站视觉与深浅双色统一**：全站统一 1.75px 线性图标、克制的鼠尾草青与暖杏语义色、柔和卡片阴影及自动跟随 iOS 系统的浅色/深色主题；不修改任何后端 API 与业务逻辑，保留全部 14 类设备功能。

## 2026-12-26 — Web 桌面端建筑感极简主义视觉重设计

- 重构 `app/static/desktop_polish.css?v=4`（支持自动浅色/深色系统外观）：剔除霓虹渐变光斑、重度毛玻璃与彩色图标杂烩等模板痕迹，采用温润建筑石材浅色（暖米灰 `#F4F2ED` + 暖白纸面 `#FCFBF9` + 哑光石墨主按钮）与哑光玄武岩深色（`#141413` / `#1B1B19`）双色系，仅在运行、照明、告警语义处克制点缀鼠尾草绿、拉丝黄铜与陶土红。
- 修复 `styles.css` 在桌面宽屏（`>=1100px`）强制 `100dvh; overflow: hidden` 导致下半区设备卡片被挤压裁切的结构缺陷，重排为自然舒展的 16px 网格节奏、统一 16px 卡片圆角、同色系建筑徽章与宽敞的 3 列空调 + 330px 右侧边栏布局。

## 2026-12-26 — H5 淡雅浅色去蓝调重构与空调模块圆润苹果字体优化

- 升级 `app/static/h5_polish.css?v=4`：大幅减少高饱和蓝色色块，改为 Apple Home 风格浅色柔和中性基调（暖白底 `#F6F6F8`、淡雾青浅色主按钮 `#EAF2EE`、柔和浅灰次按钮与底部栏选中胶囊、淡雾绿温控圆环与低饱和语义绿开关），兼顾自动浅色/深色模式切换。
- 空调模块（房间切换、温度圆环、模式分段、风速/扫风与舒适开关）全面切换为 iOS 原生圆体 `ui-rounded`（`SF Pro Rounded`）+ 苹方常规/中等字重（`400`/`500`）与舒展字距，消除机械生硬观感。

## 2026-12-26 — 柔和苹果字阶调优与 iPhone 自动跟随系统浅色/深色模式

- 调优 `app/static/h5_polish.css?v=3` 与 `app/static/desktop_polish.css?v=3` 字重与字阶：将标题/数值/下拉框从偏粗扎眼的 `700`/`20px–28px`/`16px select` 整体收敛为柔和克制的苹果字阶（常规 `400`、标签与按钮 `500`、标题 `16px 600`、弱眩光深灰 `#1D1D1F` / 暗色柔白 `#E5E5EA`），兼顾 iPhone 16 Pro 观感舒适度与清晰度。
- 为 H5 全部 14 个页面及所有弹窗完整接入 `@media (prefers-color-scheme: dark)` 自动深色模式（OLED 纯黑底 `#000000` + `#1C1C1E` 卡片 + `#2C2C2E` 内嵌控件 + 苹果暗色系统语义色），并在 `h5.html` 配置双 `theme-color` 元标签跟随系统切换 Safari 状态栏色调。

## 2026-12-26 — 全面对齐 Apple iOS 18 / macOS Sequoia 视觉规范

- 升级 `app/static/h5_polish.css?v=2` 为原生 Apple iOS / Apple Home 视觉语言：采用标准 `systemGroupedBackground`（`#F2F2F7`）与纯白分组卡片、苹果系统蓝（`#007AFF`）主交互色与 iOS 语义绿（`#34C759`）/ 暖橙（`#FF9500`）/ 警示红（`#FF3B30`）；将房间切换栏与空调模式栏重构为原生 iOS 分段控制器（Segmented Control），升级拨动开关为原生 iOS `UISwitch` 风格，底部导航升级为通栏磨砂 `UITabBar`，并同步 Safari 状态栏 `theme-color` 为 `#f2f2f7`。
- 升级 `app/static/desktop_polish.css?v=2` 为 macOS Sequoia 暗色毛玻璃材质（中性纯黑/深灰 `#1C1C1E` Vibrancy + 顶部高光细线 + `#0A84FF` / `#30D158` / `#FF9F0A` 暗色系统语义色），全站桌面设备卡片与弹窗均与 macOS 风格协调统一。

## 2026-12-25 — 全局 H5 与桌面端字体排版及视觉体系美化升级

- 新增 `app/static/h5_polish.css?v=1` 与 `app/static/desktop_polish.css?v=1` 并在 `h5.html`、`index.html` 末位引入，统一全站字体栈为现代系统无衬线字体（SF Pro / PingFang SC / HarmonyOS Sans / Microsoft YaHei），开启抗锯齿渲染与全局等宽数字（`tabular-nums`），消除旧版中宋/Georgia/DIN/Arial 混排割裂感。
- 全面修复 H5 移动端 14 个页面的微缩字号（将 6px–9px 提升至 10.5px–12px 可读层级），升级底部导航为毛玻璃可滚动胶囊栏（`backdrop-filter`），统一圆角、微阴影、按压反馈与纵向滚动安全留白，并同步 iOS `theme-color`。
- 彻底修复桌面端暗色主题下的亮白卡片对比度冲突：将场景告警（`.desktop-scenes-alerts`）、好太太晾衣机（`.desktop-hotata`）、天猫精灵/追觅（`.desktop-smart-card`）、萤石摄像头（`.desktop-cameras` 及大图弹窗）与燃气热水器控件/授权弹窗统一为深邃暗色玻璃质感。

## 2026-12-25 — 史密斯净水机定时加热任务与 iPhone 16 Pro 界面适配

- 新增 `app/purifier_schedules.py` 周期时段调度器及 `/api/purifier/schedules` 增删改查接口：一条规则统一管理加热开启与关闭时段（`HH:MM ~ HH:MM`，支持跨午夜），重复周期可选「工作日（周一~五）」「周末（周六~日）」「每天」，原子持久化至 `data/purifier_schedules.json`（`0600`），按日幂等防重复触发，并在 AI-LiNK 回读偏慢时补查一次设备状态防误报失败。
- 优化净水机 H5 视图适配 iPhone 16 Pro（`purifier.css?v=4`）：数据指标卡片调整为紧凑 3×2 网格、启用 `#purifierView` 纵向顺滑滚动与底部安全区留白、下拉框与时间输入统一 `16px` 防止 iOS Safari 聚焦放大。
- 新增独立前端定时面板 `app/static/purifier_schedules.js?v=1` 并同时挂载至 H5（`h5.js?v=66`）与桌面端（`app.js?v=57`），新增 `tests/test_purifier_schedules.py` 并更新 89 路由回归测试。

## 2026-12-25 — 燃气热水器一键零冷水周期定时与 iPhone 16 Pro 界面适配

- 新增 `app/water_heater_schedules.py` 持久化周期调度器及 `/api/water-heater/schedules` 增删改查接口：支持按北京时间任意 `HH:MM` 定时开启或关闭一键零冷水，重复周期可选「工作日（周一~五）」「周末（周六~日）」「每天」。
- 调度器原子持久化至 `data/water_heater_schedules.json`（`0600`），按日幂等防重启重放；开启窗口限制在 2 分钟内防逾期误开，关闭窗口 5 分钟，并复用华为云端安全门禁与 MQTT ACK 确认。
- 优化燃气热水器 H5 卡片适配 iPhone 16 Pro 一屏布局与纵向顺滑滚动，直接在卡片内集成「一键零冷水定时」添加表单（原生时间滚轮）和规则启用/暂停/删除列表（`water_heater.css?v=3`、`water_heater.js?v=4`）。

## 2026-12-25 — 接入华为智慧生活云端协议实现史密斯燃气热水器控制

- 引入适配自 `duanyudan86/ha-huawei-smarthome`（GPL-3.0）的纯 Python 华为智慧生活云端协议层 `app/huawei_cloud/`（含 RSA-OAEP IDM 登录、CAS 二次验证码、HMS-lite/OAuth 自动刷新、设备发现、动态状态查询、华为 CDN Profile 缓存及 TLS 8883 MQTT 指令网关），新增依赖 `paho-mqtt>=2.1.0,<3`。
- 重构 `app/water_heater.py` 并在 `app/routers/appliances.py` 新增 6 条接口：`/api/water-heater/auth/begin`、`/auth/send-code`、`/auth/verify`、`/auth/logout`、`/select`、`/command`（同源校验 + 故障拦截 + 35–60℃ 安全温度范围 + 单项修改），会话凭据原子写入 `data/huawei_water_heater.json`（`0600`），不保存账号密码。
- 新增 Web/H5 共享前端模块 `app/static/water_heater.js` 与 `water_heater.css`（`h5.js?v=65`、`app.js?v=56`），支持两步华为账号登录/短信验证码授权、手动设备绑定以及电源开关/设定温度/零冷水预热的二次确认控制。
- 验证：新增 `tests/test_water_heater.py` 并更新 81 路由回归测试，全量 134 项 Python 与 6 套 Node 测试通过；生产服务重启健康，待用户在页面完成首次华为智慧生活授权实机验收。

## 2026-12-25 — 修复史密斯净水机按钮不可点及其他前后端缺陷

- 适配 DR1600HF2 事件驱动上报特性：将 `app/purifier_data.py` 中 `heating_block()` 的 `eventTime` 过期拦截从 30 分钟放宽至 24 小时（继续严格保留在线状态 `devState=1`、电源、童锁、故障码与告警检查），解决净水机静置超过 30 分钟后全部远程按钮被锁死的问题。
- 修复 `app/purifier.py` 两处写入控制缺陷：云端明确返回拒绝或授权过期时立即清零 `_control_wait_until`（不再误锁按钮 30 秒）；写入回读时钟容差从 `-5s` 放宽至 `-120s`（仍要求 `reported > before` 与目标值一致）。
- 修复 `app/static/purifier.js`（`v=4`）与 `h5.js`（`v=64`）/ `app.js`（`v=55`）：`api()` 错误对象保留 HTTP `status`，遇到 `400/403/409/415/422` 前置拒绝时如实展示后端原因且不再卡死 `readbackRequired`；清理短信验证码倒计时定时器。
- 修复 Web 桌面端 `app/static/app.js` 漏调 `scenesAlertsPanel.load()` 导致桌面版场景联动与告警总览面板空白的缺陷。
- 验证：全量 129 项 Python 测试与 6 套 Node 测试通过；生产服务重启健康，实机只读验收 `/api/purifier` 三个控制项均恢复 `can_write: true`。

## 2026-12-23 — 好太太云端低频化改造（消除与官方 App 互踢和 403 限流）

- 取消 `401/1073` 时的静默 `refreshToken` 自动抢登，避免与手机官方好太太 App 同账号互踢并触发 `403 操作过于频繁`。
- 精简云端状态查询为单次 `property/get`（减少一半云端调用），云端状态缓存提升至 5 分钟，遇 `403` 直接进入 10 分钟保护静默期；`update_settings` 仅更新本地校准值，完全不请求云端。
- 取消 H5 好太太页面的后台定时自动轮询（`hotata: 0`，`h5.js?v=63`），改为切页/手动刷新/发完指令按需更新，并解除 `HOTATA_PAUSED` 暂停状态。

## 2026-12-23 — 好太太云端限流保护与状态缓存

- 修复好太太云端返回 `403 操作过于频繁` 时被静默误判为离线并禁用全部按钮的问题。
- 在 `app/hotata.py` 中增加 15 秒云端状态缓存（保存本地收衣点/耗时设置不再重复请求云端）以及 35 秒限流自动退避（限流期间保留最近 5 分钟内已知在线状态，避免界面锁死）。
- 将 H5 端好太太自动轮询间隔从 5 秒调整为 15 秒（`h5.js?v=61`），显著降低触发云端限流的概率；新增对应回归测试，全量 127 项 Python 与 6 套 Node 测试通过。

## 2026-12-23 — 修复好太太晾衣机最佳收衣点调整回弹与 0% 失效

- 修复 `app/hotata.py` 中 `int(config.get("best_position") or 50)` 与 `simulated_position` 在值为 `0` 时被误判为假值并回退为 `50%` / `100%` 的缺陷。
- 修复 Web/H5 端每 5 秒无感刷新直接覆盖正在拖动的「最佳收衣点」滑块与「完整升降耗时」输入框的问题；编辑期间锁定草稿并在「保存收衣点*」按钮标示未保存状态，保存成功后同步服务端回读值。
- 新增 `tests/test_hotata.py` 回归测试并升级前端静态资源版本号（`h5.js?v=60`、`app.js?v=54`）；全量 126 项 Python 与 6 套 Node 测试通过，生产服务重启健康。

## 2026-12-23 — Phase 3 产品升级：一键场景联动、全屋状态总览与飞书异常告警

- 新增场景联动引擎 `app/scenes.py` 与接口 `GET /api/scenes`、`POST /api/scenes/{scene_id}/run`（同源校验 + 执行防重入）：内置「离家全关」「睡眠模式」「回家制冷」「回家制热」四大场景，单台设备离线或失败不阻塞其余设备，逐台回读确认并持久化执行记录（`data/scenes_state.json`，`0600`）；「离家全关」默认不动智能插座、「睡眠模式」保留卧室空调原状。
- 新增全屋总览与飞书告警模块 `app/alerts.py` 与接口 `GET /api/overview`、`GET /api/alerts`、`GET/PUT /api/alerts/config`、`POST /api/alerts/test`：后台每 5 分钟静默巡检空调连续久开/离线、浴霸久开、史密斯净水机滤芯低寿命，支持飞书机器人 HTTPS Webhook 与可选 HMAC-SHA256 签名校验、告警冷却去重与恢复通知，凭据原子写入 `data/alerts_config.json`（`0600`）且不回传明文。
- 新增 Web/H5 共享前端模块 `app/static/scenes_alerts.js` 与 `scenes_alerts.css`：H5 底部导航新增「场景告警」页，Web 端顶部新增总览与场景面板，支持二次确认执行、逐台回读结果展示及飞书配置/一键测试推送。
- 验证：全量 125 项 Python 测试（含 `tests/test_scenes_alerts.py` 与 75 路由回归测试）及 6 套 Node 测试通过；生产服务重启健康，实机只读验收 `/api/scenes`、`/api/overview`、`/api/alerts/config` 与公网 H5/Desktop 页面正常。

## 2026-12-23 — 服务降权：迁移至专用非 root 用户 `gree-home`

- 新建不可登录系统账号 `gree-home`（加入 `bluetooth` 组以保留蓝牙体脂秤与 AIS 灯访问能力），将 `data/`、`secrets/`、`.env` 属主收敛至 `gree-home:gree-home`。
- 更新 `systemd/gree-ac-control.service` 与生产单元：切换为 `User=gree-home` / `Group=gree-home`，显式配置 `HOME=/var/lib/gree-home`、`ANDROID_USER_HOME=/var/lib/gree-home/.android`，并启用 `NoNewPrivileges=true` 与 `PrivateTmp=true`。
- 迁移并重新配对索尼电视无线调试 ADB 至 `gree-home` 账号下运行。
- 实机验收：`/health`（3/3 空调在线）、空调/浴霸/插座/欧普/净水机/晾衣机/萤石摄像头/定时任务全部返回 HTTP 200；索尼电视 `/api/tv/foreground` 与 `/api/tv/screenshot`（PNG）均返回 HTTP 200。

## 2026-12-23 — Phase 2 架构减债：按设备领域拆分 FastAPI 路由

- 将原 `app/main.py`（2,053 行、64 个业务路由）按设备与功能域拆分为 6 个独立 `APIRouter` 模块：`app/routers/web_auth.py`（页面/健康检查/登录鉴权）、`app/routers/ac_schedules.py`（格力空调与定时任务）、`app/routers/tv.py`（索尼电视）、`app/routers/appliances.py`（浴霸/晾衣机/插座/欧普/AIS灯/净水机/热水器/天猫精灵/追觅）、`app/routers/media_health.py`（萤石摄像头/小米体脂秤）、`app/routers/aligenie.py`（AliGenie OAuth2/云端网关/个人技能回调）。
- `app/main.py` 缩减至 940 行（减少约 54%），保留全部兼容导出符号与单测 `patch.object(main, ...)` 行为，零接口路径或协议变更。
- 新增路由一致性回归测试 `tests/test_router_registration.py`（校验全部 68 条注册路由），防止后续重构漏挂路由。
- 验证：全量 117 项 Python 测试与 6 套 Node 测试通过；`deploy/verify-and-restart.sh` 重启验收 `/health`（3/3 空调在线）及公网 HTTPS H5/Desktop 页面正常。

## 2026-12-23 — Phase 1 工程加固与发布门禁升级

- 隔离单元测试数据目录：新增 `tests/_env.py` 与 `tests/__init__.py`，在导入 `app.main` 前默认将 `GREE_DATA_DIR` 指向临时目录并在退出时自动清理，修复非 root 环境下 5 个测试模块误读生产 `data/lan_identities.json` 导致的权限报错，全量 116 项 Python 测试与 6 个 Node 测试套件均可在无生产依赖下 100% 通过。
- 升级发布验证脚本 `deploy/verify-and-restart.sh`：将全量 Python/JS 语法检查（覆盖全部 `app/static/*.js`）、隔离环境 Python 单元测试、全部 Node `.cjs` 安全与 UI 测试纳入重启前强制门禁，新增 `--check-only` 预检模式与重启后轮询 `/health` 健康检查。
- 收敛目录与文件权限（`/opt/gree-ac-control` 由 `777` 收敛为 `755`、`requirements.txt` 由 `666` 收敛为 `644`、`secrets/` 收敛为 `700`），并将 `/opt` 下残留的 10 个历史迭代临时与备份目录归档至 `/opt/gree-ac-control-backups/legacy-20261223/`。
- 验证：非 root 用户执行 `deploy/verify-and-restart.sh --check-only` 全量通过；生产服务 `/health` 正常。

## 2026-12-20 — H5 防误缩放与索尼电视 IPTV 快捷入口

- 补录提交 `1981b61`：修复 H5 移动端误触缩放问题，并为索尼电视新增 IPTV 快捷启动入口及对应单元测试。

## 2026-12-20 — 史密斯 DR1600HF2 远程控制

- Web/H5 的净水机卡片增加远程加热开关、保温温度（80/90/98℃）及补水模式（空胆补水、智能补水）。沿用 AI‑LiNK 授权与家庭登录；安卓客户端加载新版 H5。
- 控制前核对当前家庭、唯一设备、控制权限及近期状态，遵守童锁、故障和设备电源状态。每次只尝试一次明确设值，以设备的新上报作为确认；超时不自动重发。
- 不接入立即补水、远程出水、童锁变更、定时或滤芯复位。真实设备验收只读取当前控制状态，写入及故障流程通过隔离模拟测试。

## 2026-12-19 — 史密斯 DR1600HF2 净水机云端读数

- 替换返回资源不存在的旧设备列表接口，改用家庭首页及必要时的设备详情。按型号、类别、设备 ID 匹配，合并房间与首页重复记录，不再把同家庭的热水器或其他型号视作目标设备。
- Web/H5 共用净水机卡片，按上报展示净水与原水 TDS、热水温度、当日用水量、复合滤芯和 RO 膜寿命。展示设备上报时间，区分云端连接、设备离线、数据延迟和短时缓存。
- 合并并发读取，避免重复短信请求、登录后旧数据覆盖和授权错误信息外泄。保留既有有效授权，不将原始厂商数据、带认证信息的详情地址或未经核对的 IP 交给前端。
- 隔离环境 101 项 Python、47 项 Node 测试通过。用现有授权只读验证两条云端接口及六项指标，未下发设备指令。

## 2026-12-13 — 第四阶段：迁移、发布与回归

- 家庭服务器内网地址更新为 192.168.0.143，公网 Web/H5 地址不变。页面文案不再依赖旧服务器编号；更新部署说明、身份配置示例和故障恢复规则。
- 在隔离副本中通过 79 项 Python 和 43 项 Node 测试；三台格力空调连续三轮读取均返回有效状态。控制与异常分支通过模拟验证，未为测试开关真实家电。
- 部署前校验文件哈希、待执行任务和版本，保留回滚副本。设备身份清单、运行数据、认证信息不随 Git 发布。

## 2026-12-13 — 第三阶段：电视重连与页面刷新

- 复用并发状态查询，电视待机、离线、切页时停止无效的前台查询。失败后逐步延长重试间隔，手动刷新和开机可提前重试。
- 无线调试仅重连目标电视的连接端点，检查 ADB 授权状态，不将配对端口用作控制端口；PSK 遥控继续独立工作。
- Web/H5 根据实际回包显示空调在线数；离线时禁用该机控件并丢弃未发送调温，失败时恢复最后确认值，保留后续新操作。

## 2026-12-13 — 第二阶段：地址恢复、回读和定时可靠性

- 按绑定身份恢复地址，换址不改变空调房间与能力。空调写入前验证设备，写入后独立读取结果；回显和过期响应不能当成成功。隐藏与 8℃ 保温混淆的辅热入口。
- 浴霸、插座核对设备身份与返回属性；欧普按灯具身份重新定位并验证结果。电视、音箱和摄像头使用本地身份清单；摄像头保持直连并限制 ONVIF 请求目标。
- 定时任务先记录执行状态，避免重启后重放开机。逾期超过两分钟的开机跳过，支持恢复中断关机、同刻关机优先、存储失败重试及同一设备积压任务合并。

## 2026-12-12 — 第一阶段：防止跨设备误操作和漏设浴霸关机

- Web/H5 按设备串行发送空调指令。切房间不会改变待发指令的目标，关机清除未发调温，迟到的状态响应不覆盖刚完成的操作。
- 浴霸六个模式的 H5“30分钟”改为单请求，先保存关机任务再启动；无法保存时不启动，启动结果不明时保留保护任务。普通定时只支持待机，兼容旧关机记录，拒绝空开机及冲突指令，切换模式或进入待机后取消旧任务。
- 插座定时入口不再回落到其他设备；调度开始执行后不再接受取消。桌面端正确标注浴霸定时并与 H5 一致限制为关机。
- “家庭管家”仅执行明确操作。空调需指定房间，正确处理简短关机、半度与模式切换；开启浴霸需指定模式，其他房间的灯不会转给餐厅灯。
- 增加 Python 和 Node 隔离回归用例，用模拟设备、延迟响应和故障注入验证。未通过真实家电执行测试。

## 2026-10-22 — 欧普照明与局域网设备地址巡检

- 通过欧普私有 UDP 发现协议和固定 MAC `68:79:C4:4A:E3:82`，确认餐厅灯由 `192.168.0.139` 迁移至 `.122`；同步更新后端、Web/H5 初始提示和示例配置。
- 通过固定 MAC 确认天猫精灵 2 由 `192.168.0.135` 迁移至 `.120`，更新在线监测目标和桌面端地址提示；天猫精灵 1 仍为 `.113`。
- 全网段复核三台格力空调、两台萤石摄像机、奥普浴霸、米家插座、好太太晾衣机和追觅扫地机，现有地址及设备身份保持一致。
- 索尼电视当前离线，未在缺少设备协议响应时猜测新地址；A.O.史密斯两个模组的固定 MAC 显示 `.111 → .133`、`.165 → .115`，但在无法区分净水机与热水器前不交换配置。

## 2026-10-22 — 三台格力空调 DHCP 地址恢复

- 修复家庭路由器重新分配地址后，三台空调全部无法控制的问题：客厅由 `192.168.0.124` 更新为 `.112`，主卧由 `.131` 更新为 `.114`，次卧由 `.134` 更新为 `.104`；设备 MAC 与原空调逐台核对一致。
- 同步更新运行配置、房间能力映射、示例配置及客厅协议诊断脚本，重启服务后重新完成三台设备发现、绑定和状态读取。
- 修复传输失败时沿用缓存状态并错误显示“在线”的问题；今后读取超时、地址被其他设备占用或连接被拒绝时，该设备会明确显示离线并附带错误。
- 验证：三台新地址均可达，实时 API 返回在线；在三台均为关机状态时分别下发“保持关机”命令，写入和回读全部成功，服务日志无新增连接拒绝或超时。

## 2026-09-30 — 智能插座定时开关入口

- 米家智能插座 3 页面新增“定时开关”入口，H5 会跳转到定时任务页并自动选中插座；插座当前通电时默认选择定时关闭，当前关闭时默认选择定时开启。
- 修复 H5 直接打开定时任务页时未加载插座状态、导致插座不出现在设备选择框的问题；电视、插座或浴霸某一状态接口失败时，不再影响其他可用设备创建定时任务。
- Web 桌面端在插座控制条增加同名入口，自动选中插座并滚动到定时设置区域，Web/H5 保持一致。
- 新增插座定时开、定时关的调度回归测试，以及 Web/H5 入口测试；未创建真实定时任务，也未改变插座当前开关状态。

## 2026-09-07 — 刷新容错与定时任务回归优化

- Web/H5 共用请求封装：状态读取和截图设置 30 秒超时，包含响应体读取；超时后释放页面加载状态，允许后续刷新恢复。控制请求保留 120 秒窗口以支持待机电视启动，不自动重试，超时时提示先确认实际设备状态。
- 三台空调状态并发读取，各设备有 8 秒上限并独立返回错误；保留注册表锁、客厅优先排序及原有协议逻辑。
- 修复调度器持有旧任务列表时仍可能执行已取消任务的问题；异常执行时间只标记对应任务失败，不再终止整个调度循环。
- 新增 4 项后端回归测试、5 项前端请求测试，连同已有测试共 16 项通过；Web/H5 脚本及 Python 编译检查通过。
- 部署前只读生产测速：空调刷新约 0.15 秒、电视约 0.20 秒、浴霸约 0.33 秒，未复现持续慢响应；本轮主要提升异常情况下的恢复能力，不宣称正常网络下的大幅提速。
- 部署后复查：三台空调无读取错误，刷新约 0.15 秒；电视、浴霸、插座、摄像头及定时任务接口均返回 200；公网 H5/Web 返回 200，共用请求脚本已上线，未登录设备 API 仍返回 401。
- 浏览器扩展连接提示 Debugger unattached，页面交互及手机视觉验收未完成；接口检查不触发设备开关、温度变化或创建真实定时任务。

## 2026-08-07 — 卧室空调防直吹与上下风向解耦

- 修复主卧、次卧把“防直吹”错误映射为固定上风向的问题，改用格力本地协议的独立 `AntiDirectBlow` 属性。
- 用户选择上下扫风或任一上下定格位置时会同步关闭防直吹，避免设备虽然报告 `SwUpDn` 已改变、实际导风板仍保持防直吹行为。
- 开关防直吹不再篡改当前上下扫风或定格位置；两项控制可以各自准确反映最近一次网页操作。
- 真机验证：两台 KFR-35GW 均接受“关闭防直吹 + 上下扫风”组合命令，回执为 `AntiDirectBlow=0`、`SwUpDn=1`。

## 2026-08-03 — Web/H5 全页面实时无感刷新

- H5 改为只轮询当前设备页：空调、电视、浴霸、插座和定时任务约 5 秒同步，欧普照明约 8 秒，摄像头与云端设备约 10 秒；切换设备页后按新页面周期刷新。
- 小米电子秤在页面打开期间使用较短 BLE 扫描持续发现称重广播，离开页面后不再占用扫描；手动“开始称重”仍保留完整扫描时间。
- Web 桌面端按空调、定时任务、本地设备和云端设备分组错峰刷新，避免原先一次性并发查询所有设备造成页面卡顿。
- 自动刷新不再显示加载提示或失败弹窗；页面进入后台时暂停，恢复前台后立即同步；弹窗打开、表单编辑、温度旋钮拖动或设备命令执行期间暂停覆盖界面。
- 空调草稿状态在安全时会从设备实况重新同步，因此通过遥控器、语音或其他客户端产生的状态变化可以自动反映到页面。
- 验证：真实接口并发耗时基线、Python 编译、Web/H5 JavaScript 语法、服务健康检查、生产资源版本及浏览器前后台/页面切换回归。

## 2026-08-03 — 电子秤称重场景与健康趋势体验优化

- 按实际称重流程重构 H5：首屏优先显示最近或本次稳定体重、相比上次变化、目标差距和测量时间；没有实时广播时自动回退到最近稳定记录，不再显示空白体重。
- “开始称重”会主动扫描电子秤，测量中、已稳定、已记录和等待唤醒均提供明确状态，稳定读数继续自动保存，无需二次确认。
- 趋势区新增 7 天、30 天和 90 天切换，集中展示阶段平均、变化、最低/最高值，并使用绿色面积折线图呈现体重变化。
- 最近记录增加逐次变化提示；目标体重、显示单位、数据导出、蓝牙地址和原始广播分别收纳到设置与设备折叠区，降低技术信息对主称重流程的干扰。
- 延续微信绿色主题并针对窄屏调整标题、状态标签、趋势按钮和数据卡片；称重历史与偏好文件继续保存在被 Git 忽略的 `data/` 目录。
- 验证：真实服务器接口状态/30 天摘要/历史结构、Python 编译、H5 JavaScript 语法、页面元素唯一性、服务健康检查和生产 HTTPS 页面资源检查。

## 2026-08-03 — 小米电子秤 H5 与称重历史

- H5 底部导航新增“小米电子秤”入口，展示 BLE 在线状态、当前体重、单位、稳定状态、蓝牙地址和原始广播。
- 新增“扫描并刷新”操作；页面只在进入电子秤视图或手动刷新时扫描，不发送配对或控制命令。
- 电子秤广播时间按 `Asia/Shanghai`（北京时间）转换显示；稳定且包含体重的广播会写入服务器 `data/xiaomi_scale_history.jsonl`。
- 新增称重历史接口与 H5 历史列表，记录测量时间、服务器记录时间、体重、单位、广播内容和信号强度；`data/` 已被 Git 忽略，家庭称重数据不进入版本库。
- 验证：Python 编译、Web/H5 JavaScript 语法、服务健康检查、生产 HTTPS 资源标记、Chrome H5 入口/历史区与控制台检查；未进行改变设备状态的控制操作。

## 2026-08-02 — 电视快捷应用待机唤醒

- 点击 bilibili、爱奇艺、Netflix 或网易云快捷键时，后端先读取索尼电视电源状态。
- 如果电视处于待机，自动开机并等待无线 ADB 就绪，再启动目标应用；电视已开机时保持原有快速启动流程。
- Web、H5 和安卓客户端显示“正在启动电视并打开应用”以及完成提示，调用期间避免重复点击。
- 应用启动后轮询确认前台包名，最长等待约 6 秒，改善电视刚唤醒时的状态同步。
- 验证：Python 编译、Web/H5 JavaScript 语法、待机与开机分支模拟测试、服务健康检查。

## 2026-08-02 — 索尼电视无线调试守护

- 新增独立电视端 APK，在开机、系统解锁和应用升级后后台检查无线调试状态。
- 通过 `BOOT_COMPLETED` 与持久化 `JobScheduler` 任务启用 `adb_enabled` 和 `adb_wifi_enabled`，不打开电视设置页面。
- 安装后仅需通过已配对 ADB 一次性授予 `WRITE_SECURE_SETTINGS` 权限；APK 本身不保存配对码、密钥或家庭账号。
- 146 服务器继续通过 mDNS 自动发现电视每次启动后的动态无线调试端口。
- 验证：Android Debug 构建、APK 安装、权限授予、启动任务执行、电视系统设置值和人工冷启动测试。

## 2026-08-02 — 摄像头导航与安卓客户端

- 修复摄像头 H5 页面内容较短时底部菜单上移的问题，让底部导航在手机视口底部保持与其他设备页面一致。
- 新增 `android/` 原生 WebView 客户端，默认加载生产 H5，复用现有登录、设备控制和摄像头直播能力。
- 客户端使用 HTTPS、启用 JavaScript/DOM 存储、支持系统返回键和网络失败重试，不重复实现设备协议。
- 生成 Debug APK：`android/app/build/outputs/apk/debug/app-debug.apk`；正式发布前需使用本地签名配置重新签名。
- 验证：H5 线上资源版本与菜单 CSS、Android Gradle Debug 构建、APK SHA-256 校验。

## 2026-08-01 — 萤石摄像头本地直播

- 接入卧室与客厅两台萤石摄像头，分别使用 RTSP 和 ONVIF 自动发现媒体流。
- Web 与 H5 新增独立摄像头页面、在线状态、快照和“实时观看”入口。
- 直播由 146 服务器直接连接摄像头并转换为 MJPEG，不依赖 EasyNVR 或其他第三方 NVR 服务。
- 按需求移除回看、录像、HLS 播放器和对应配置，直播为约 5 FPS、无音频。
- 将 `secrets/` 加入 Git 忽略，避免华为授权密钥或其他运行凭据进入版本库。
- 验证：Python 编译、Web/H5 JavaScript 语法、服务健康检查、两台摄像头实际直播画面。

## 历史迭代

| 日期 | 提交 | 内容说明 |
| --- | --- | --- |
| 2026-08-01 | `125c8df` | 优化首屏加载：空调优先刷新，其余设备页面按需独立加载。 |
| 2026-08-01 | `d2309ae` | 调整索尼遥控器按键间距与整体视觉平衡。 |
| 2026-08-01 | `705a702` | 对齐索尼遥控器下部控制按键。 |
| 2026-08-01 | `833c3c6` | 更新全局绿色主题并优化索尼遥控器枪灰视觉。 |
| 2026-07-31 | `2b86554` | 完善奥普浴霸模式定时规则，切换模式或待机时自动取消任务。 |
| 2026-07-31 | `fecc90d` | 为奥普浴霸六种功能模式增加 30 分钟自动关闭。 |
| 2026-07-31 | `5d03790` | 优化 H5 底部导航、品牌标识和电视面板样式。 |
| 2026-07-31 | `8eceebb` | 将 H5 整体界面更新为米家风格。 |
| 2026-07-31 | `85aee98` | 增加天猫精灵个人技能回调桥接。 |
| 2026-07-31 | `3bd604a` | 增加 AliGenie 智能家居技能网关与设备控制接口。 |
| 2026-07-31 | `2ec93a6` | 增加多类智能设备集成及追觅扫地机控制。 |
| 2026-07-31 | `508a5f5` | 将华为智慧生活授权入口改为可交互流程。 |
| 2026-07-31 | `cb18510` | 增加华为燃气热水器发现与授权状态模块。 |
| 2026-07-31 | `871e6a6` | 接入 A.O.史密斯净水机。 |
| 2026-07-30 | `e94672b` | 接入米家智能插座 3。 |
| 2026-07-30 | `320931c` | 米家账号绑定改用二维码登录。 |
| 2026-07-30 | `56ec0f6` | 接入奥普 Q360A-Pro 浴霸控制。 |
| 2026-07-30 | `007e852` | 优化页面头部与定时任务布局。 |
| 2026-07-30 | `0bbbbd4` | 增加索尼电视“一键清理”。 |
| 2026-07-30 | `88255ad` | 增加索尼电视常用应用快捷入口。 |
| 2026-07-30 | `c3dc7c1` | 识别并显示云视听小电视应用。 |
| 2026-07-30 | `f0cc04c` | 显示索尼电视当前前台应用。 |
| 2026-07-30 | `0471450` | 增加索尼电视画面截图能力。 |
| 2026-07-30 | `0f1c094` | 修复索尼电视定时任务并刷新定时界面。 |
| 2026-07-30 | `bba70fb` | 创建定时任务后保持当前页面并过滤无关控制项。 |
| 2026-07-30 | `967e793` | 修复 10 分钟至 8 小时的定时快捷按钮。 |
| 2026-07-30 | `b4e7c93` | 修正索尼电视“选项”遥控命令。 |
| 2026-07-30 | `ea0392c` | 优化定时执行时间控件。 |
| 2026-07-30 | `993445f` | 优化遥控器与定时任务布局。 |
| 2026-07-30 | `ef5415e` | 修复移动端定时执行时间输入框裁切。 |
| 2026-07-30 | `1286b8a` | 增加索尼电视定时开关机。 |
| 2026-07-30 | `6132146` | 增加完整索尼电视遥控器界面。 |
| 2026-07-30 | `1302b0d` | 首次接入索尼电视本地控制。 |
| 2026-07-30 | `f643313` | 移除“所有调节都会立即生效”提示文案。 |
| 2026-07-30 | `646e94e` | 按设备能力隐藏不支持的空调控制项。 |
| 2026-07-30 | `736c113` | 增加不同空调型号对应的舒适、健康与辅热功能。 |
| 2026-07-30 | `7fedd4f` | 精简温度旋钮提示文字。 |
| 2026-07-30 | `6c77e5e` | 修复客厅空调缺失并设为默认第一项。 |
| 2026-07-30 | `887462b` | 增加基于 Cookie 的家庭 Web 登录。 |
| 2026-07-29 | `742b410` | 建立格力空调局域网控制项目和首版 Web/H5。 |

## 后续记录规范

每次发布至少记录：日期、功能范围、用户可见变化、兼容性或安全影响、验证结果。提交前应检查 `.env`、`data/`、`secrets/`、日志、缓存和设备凭据均未进入暂存区。
## 2026-08-08 — 好太太智能晾衣机接入

- 确认 `192.168.0.107` 与设备 MAC `40:2A:8F:56:45:28` 完全匹配；局域网未开放可用控制端口，采用好太太云端接口接入。
- 新增好太太 App 手机号/密码一次性授权；服务器仅持久化访问令牌和刷新令牌，不保存账号密码，`data/hotata.json` 继续受 `.gitignore` 保护。
- Web 与 H5 同步增加独立晾衣机控制区，支持上升、下降、暂停、照明、除菌、状态同步和五秒无感刷新。
- 增加可配置最佳收衣点及完整升降耗时；未完成行程校准时自动定位保持禁用，避免机械误动作。
- 云端签名与控制协议基于 C3H3-AI/duola 的 `ha-hotata-airer` 3.0.2 进行非商业适配，原项目采用 CC BY-NC 4.0。
- 验证：Python/JavaScript 语法、HTML ID 唯一性、模拟登录与停止指令测试、服务器服务健康与生产页面检查；部署阶段不主动执行升降动作。
## 2026-08-08 — 客厅下出风枚举修复与菜单排序

- 实机只读查询确认客厅 KFR-72LW 暴露 `UDFanPort`；进一步写入/回读验证值 `2` 才是强制开启下出风，原布尔值 `1` 虽被协议确认但不会强制打开物理下风口。
- 下出风开启改为发送 `2`、关闭发送 `0`，页面仅在回读值为 `2` 时显示开启；上下扫风等既有字段保持独立。
- H5 底部菜单将萤石摄像头移动到智能插座之后，并把天猫精灵、史密斯净水机和燃气热水器放在最后。
- 验证：客厅机实际接受并回读 `UDFanPort=2`，Python/JavaScript 回归、服务健康检查和生产 H5 菜单验收。
