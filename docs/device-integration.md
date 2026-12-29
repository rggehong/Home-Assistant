# 新增设备接入规范 (SOP)

1. **协议与能力核实**：通过官方文档或只读实机探测确认型号、固件与真实支持的能力；未验证的能力必须标为 `unknown` 或 `unavailable`，严禁臆测。
2. **实现厂商适配器**：继承 `app/domain/adapter.py` 中的 `BaseDeviceAdapter`，封装鉴权、超时控制、状态读取（区分 `reported` / `cached` / `unknown`）与写后回读确认。
3. **注册能力与生活化语义**：
   - 在 `app/automation/capabilities.py` 注册可读写属性、枚举选项、数值范围与约束；
   - 在 `app/automation/semantics.py` 补充生活化名称、触发事件动词、当前状态描述与动作动词。
4. **接入统一执行与路由**：通过 `AdapterRegistry` / `DeviceExecutor` 接入，使首页、详情页、定时任务与智能场景自动共享同一套执行与确认链路；所有写接口强制 `require_token` + `require_same_origin`。
5. **补齐测试与安全核验**：编写隔离单元测试（覆盖在线、离线、授权过期、未确认回读与脱敏），确认 `unittest discover -s tests` 全绿。
