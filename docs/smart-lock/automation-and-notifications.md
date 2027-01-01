# 智能门锁自动化联动与脱敏通知规范

---

## 1. EventBus 离散事件触发与防误触三道闸

门锁属于离散瞬时事件设备（例如连续两次不同成员门外开锁），不能依赖轮询状态差分。`SmartLockService` 将实时事件发布至 `container.event_bus`，由 `AutomationEngine.on_domain_event()` 与 `AlertMonitor.on_lock_event()` 订阅处理，并经过三道强制防误触闸门：

1. **历史回填过滤**：凡标记 `is_backfill=True` 或 `source="backfill"` 的启动/分页补拉事件直接丢弃，绝不触发灯光、摄像头或通知。
2. **120 秒过期保护**：事件真实发生时间距当前超过 `120s` 自动丢弃，防止云端延迟积压或断网重连瞬时爆发引发半夜误开灯。
3. **有界事件去重**：按 `event_id` 维护 512 容量 LRU 去重缓存，保证同一物理事件至多触发一次联动与一次通知。

支持的离散事件类型（`TriggerType = "device_event"`）：
- `unlocked_outside`（门外开锁，支持按 `actor_name` / `auth_method` 筛选）
- `unlocked_inside`（门内开锁）
- `doorbell_ring`（有人按门铃）
- `human_wandering`（门口异常徘徊）
- `alarm`（门锁异常告警）
- `low_battery`（门锁电量偏低）
- `offline`（门锁离线）
- `door_open_too_long`（入户门未关超时 — **仅当硬件 `supports_door_sensor=True` 时开放**）

---

## 2. 7 套默认停用生活场景模板

全部内置于 `app/automation/semantics.py`（`LIFE_SCENE_TEMPLATES`），初始均为 `enabled: False`，按需启用：

| 模板 ID | 场景名称 | 触发条件 | 联动动作与安全约束 |
| :--- | :--- | :--- | :--- |
| `lock_night_home_light` | 夜间回家自动开灯 | `unlocked_outside` + 跨午夜 `18:00–06:00` + 欧普灯当前关闭 | 开启欧普客厅灯 |
| `lock_home_privacy_camera` | 回家隐私保护（门锁联动） | `unlocked_outside` + **强制按具体家庭成员筛选** | 开启萤石摄像头隐私遮蔽（未替换 `__SELECT_MEMBER__` 禁止启用；绝不由门锁事件自动解除遮蔽） |
| `lock_doorbell_notify` | 访客门铃提醒 | `doorbell_ring` | 统一消息中心 + 脱敏飞书提醒 |
| `lock_wandering_alert` | 门口异常徘徊告警 | `human_wandering` | 高亮告警消息 + 脱敏飞书提醒 |
| `lock_low_battery_notify` | 门锁低电量提醒 | `low_battery` | 告警消息 + 脱敏飞书提醒 |
| `lock_door_open_too_long` | 入户门未关闭提醒 | `door_open_too_long`（门磁硬件门控） | 告警消息 + 脱敏飞书提醒（无门磁硬件时启用被校验器拦截） |
| `lock_leave_home_reminder` | 离家提醒（仅通知） | `unlocked_inside` | 仅发送安全提醒通知，**不自动断电或关闭关键设备** |

---

## 3. 统一消息中心与飞书脱敏规则

- **分类开关与防轰炸冷却**：支持按事件类别独立控制通知开关与冷却间隔，避免连续按铃或门口徘徊刷屏。
- **静默时段**：默认 `23:00–07:00` 抑制低优先级提醒（如门内开锁、低电量），高优先级安全事件（`alarm`、`doorbell_ring`）允许穿透。
- **飞书安全红线**：
  - 飞书文本卡片仅包含脱敏事件摘要与引导提示（如「请打开 SmartHome 门锁中心查看详情」）。
  - **严禁包含**任何一键开锁链接、`unlock_nonce`、`stepup_token`、`vendor_pin`、云端 Token、上游 CDN 地址或 `.mjif` 解密密钥。
  - **默认不向飞书上传访客抓拍原图**（`upload_visitor_photo_to_feishu = False`），保护家庭与访客隐私。
