# PC-04 ｜规则与任务编排

基线 c170c7d；原界面参见 [PC-00 留档](00-audit.md)。按可独立操作或查看的业务功能组计数，同一能力的不同参数、重复入口不另计；不按接口条数计。迁移数表示管理端已实现该入口，不等同实机联调。以下新页面均不依赖旧 Desktop / H5 的脚本、DOM 或页面，沿用同源鉴权与服务端校验。

|原菜单、路由与源文件（app/static 下）|目标菜单、路由与新文件（app/static/admin 下）|原组数 → 已迁移组数与口径|复用接口（/api 下）|
|---|---|---|---|
|场景下自动化 /desktop#automations，automations.js|自动化规则 /admin/rules，rules.js、rules.css|13 → 13：列表筛选、启停、新建编辑、复制、删除、模拟、立即执行、规则关系、合并预览与应用、撤销合并、延时取消与延长、模板、执行日志入口|automations、capabilities、status/summary、merges、merge、tasks、simulate、run、duplicate，日志由 /admin/executions 统一展示|
|同上，旧规则编辑器|/admin/rules/{new 或 ID}，同上|10 → 10：基本信息、触发器、生效时段、条件组合、跨设备动作、延时、退出恢复、执行策略、语句预览、校验冲突|automations/validate，POST 创建、PUT 更新|
|定时中心 /h5?view=schedule，timers_v2.js|定时任务 /admin/schedules 与 /admin/schedules/{new 或 ID}，tasks.js、tasks.css；共享 rules.js、rules.css 表单|13 → 13：调度摘要、任务列表筛选、启停、创建编辑、复制、删除、立即执行、入口条件、顺序动作、后续动作与取消、执行保护、记录与分步失败明细、重试|timers、catalog、summary、toggle、duplicate、run、followups、runs、retry|
|同上，工作流模式|工作流管理 /admin/workflows 与 /admin/workflows/{new 或 ID}，同上|11 → 11：模板、步骤编排、设备、场景、延时、等待状态、检查条件、分支、并行、通知、检查点取消；不重复计算任务公共操作|与 V2 同一组接口，另用 timers/checkpoints|
|/desktop#timers，app.js、desktop_dashboard.js|/admin/schedules → 一次性计划，tasks.js、tasks.css|3 → 3：列表、创建、取消待执行计划|schedules，非 V2；专属品牌计划另见 /admin/plans|

## 交互与边界

- 管理页列表支持关联设备过滤（?device= 编码后的设备 ID）。规则管理支持同优先级排序；编辑器左栏按设备名或房间搜索，中央按触发、附加条件、动作、退出编排；右栏点击当前节点参数回到对应控件。时段在同一条件内用“增加时段”表达逻辑或，支持跨午夜、24 小时条和快捷星期预设；规则周一为 1，V2 周一为 0。预览是摘要，权威判断为后端校验和模拟。按引擎有效上限约束等待条件 120 秒与并行组 4 项。
- V2 一次、倒计时、每日、工作日、周末、指定星期分别保留；任务列表与工作流列表按 workflow_nodes 分开。调度摘要为全部 V2；各页记录限最近 60 条内仍能关联当前列表的运行，不能替代完整审计。使用已有能力目录约束可写属性；不把净水机加热当成整机开关。历史通用开关指令若指向净水机，需显式核对和重选属性，不能无声改写。
- 未新增服务端逻辑、后台轮询或任务写入。新建默认为停用；启用、执行、重试、取消、删除等敏感操作需确认。模拟与真实执行分开；真实执行、任务到期、设备回执均未在生产验证。

## 验收与回退

- 选择器：规则表 #rulesGrid、编辑器 .plan-layout、流程 #planFlow、当前节点 #ruleFocus、预览 #rulePreview、校验 #ruleCheck；任务/工作流列表 #taskGrid、分栏表单 .task-layout、步骤 .plan-node、记录/等待/旧计划入口 .plan-tabs。按可见文字操作，不使用易变的 data-plan 序号；下拉框按标签选择，以保持 API 的数字、布尔值和枚举类型。
- 独立 Node 语法检查及内存模拟渲染：三个模块各列表、新建、编辑共 9 条路径，含跨午夜、延时和条件分支。浏览器验收以主迁移矩阵及截图为准；不把模拟数据等同生产数据。未验收项不视为实机通过。
- 回退先取消后续页面对本模块的入口与引用，再回退 PC-04 静态文件及路由注册。无数据库、设备协议、服务单元变更。
