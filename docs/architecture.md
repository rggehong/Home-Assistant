# SmartHome 平台系统架构与模块依赖

## 1. 分层架构（模块化单体）
1. **前端交互层 (`app/static/`)**：基于全局 Design Tokens 与语义字典渲染首页、设备专属面板、智能场景、定时中心与摄像头中心。
2. **API 接口层 (`app/routers/`)**：FastAPI 路由、统一 Token + Same-Origin 鉴权与参数校验。
3. **核心基础设施层 (`app/core/`)**：统一配置中心（`SMARTHOME_*` 兼容 `GREE_*`）、统一异常体系（`SmartHomeError`）与自动脱敏日志（`smarthome.*`）。
4. **设备领域层 (`app/domain/`)**：统一设备模型（`UnifiedDevice` / `DeviceStateSnapshot`）、适配器契约（`BaseDeviceAdapter` / `AdapterRegistry`）、统一指令执行器（`DeviceExecutor`）与内部事件总线（`EventBus`）。
5. **编排领域层 (`app/automation/`, `app/timers.py`, `app/scenes.py`)**：能力注册中心、生活化语义字典、自动化执行引擎、冲突检测与定时工作流。
6. **厂商协议适配层 (`app/huawei_cloud/`, `app/ezviz*.py`, 后续渐进迁入 `app/adapters/`)**：封装各品牌鉴权、局域网/云端协议、状态解析与错误处理。

## 2. 依赖方向规范
- 上层可依赖下层，禁止下层反向依赖上层；
- 禁止新模块使用 `from app import main`；
- 编排层禁止直接引用厂商私有 API，必须通过 `domain` / `device_hub` 统一执行接口。
