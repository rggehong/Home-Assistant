# 智能门锁运维手册与 LOCK-P7 实机验收清单

---

## 1. 数据文件与备份恢复

| 路径 | 权限 | 用途 |
| :--- | :--- | :--- |
| `/opt/smarthome/data/smart_lock.db` | `0600`（`gree-home:gree-home`） | 设备、成员本地备注、事件、抓拍索引、门铃呼叫、策略/授权、WebAuthn 公钥、哈希链审计日志 |
| `/opt/smarthome/data/smart_lock_vault.key` / 加密凭据文件 | `0600`（`gree-home:gree-home`） | KiwiOT 账号会话与 Refresh Token 加密存储 |
| `/opt/smarthome/data/lock_media/<device_id>/` | 目录 `0700` / 文件 `0600` | 本地代理缓存的访客抓拍与 `.mjif` 解密关键帧（自动按 7/14/30 天 TTL 与 200 张 / 100 MB 上限清理） |

备份建议（使用 SQLite 在线备份命令避免锁竞争）：
```bash
sudo -u gree-home sqlite3 /opt/smarthome/data/smart_lock.db ".backup '/tmp/smart_lock_backup.db'"
```

---

## 2. 自动化回归验证命令

```bash
cd /opt/smarthome
sudo -u gree-home /opt/smarthome/.venv/bin/python -W error::ResourceWarning -m unittest   tests/test_smart_lock_p2.py   tests/test_lock_p3_ui.py   tests/test_lock_p4_media_and_call.py   tests/test_lock_p5_unlock_security.py   tests/test_lock_p6_automation_notifications.py
```

---

## 3. 常见运维排障

1. **门铃响了但抓拍图方向歪斜**：在 H5「门锁 → 设置」或 PC「智能门锁 → 访客记录与抓拍」中调整「猫眼画面方向」（`0°/90°/180°/270°`），新抓拍与已缓存关键帧均按设定方向规范化。
2. **iPhone 无法注册 Face ID 通行密钥**：确认使用公网 HTTPS 域名（`https://home.gezhixin.cn:4430`）访问；局域网纯 HTTP 环境浏览器安全策略会禁用 `PublicKeyCredential`，此时自动降级使用账号密码二次验证即可。
3. **点击远程开锁提示未启用或未授权**：检查 PC 后台 `/admin/locks?tab=security` 三重门控（总开关、实机核验开关、当前账号在显式授权表中已开启），并确认门外刚按下门铃且仍在有效窗口内。
4. **验证审计日志哈希链**：打开 `/admin/locks?tab=audit`，确认顶部绿条显示「哈希链校验通过 · 已核验 N 条不可篡改记录」。

---

## 4. LOCK-P7 真实 iPhone 与物理门锁受控实机验收清单

> 以下项目需在生产上线后由房主本人使用真实 iPhone 与物理星月神门锁逐项核验勾选，未完成前不得声称物理远程开锁已实机验收通过。

- [ ] **R1 · 优智云家 App 共存验证**：SmartHome 在线监听 24 小时期间，iPhone 原厂「优智云家 App」未被顶号、门铃呼叫与推送正常。
- [ ] **R2 · 真实门铃呼叫浮窗与抓拍**：门外按下门铃后，iPhone Safari / PWA 与 PC 管理后台弹出 `#smarthomeCallPortal` 呼叫浮窗、倒计时准确，抓拍图可正常加载且方向正确；点击「忽略」后多端同步关闭。
- [ ] **R3 · H5 Lightbox 与返回层级**：在 iPhone Safari / PWA 中点击抓拍大图支持双指缩放、保存与返回，系统左滑返回不直接退出应用、底部导航无遮挡。
- [ ] **R4 · 真实 iPhone Face ID 通行密钥注册**：通过 `https://home.gezhixin.cn:4430` 在门锁设置页完成本机 Face ID 通行密钥注册并在 PC 后台可见。
- [ ] **R5 · 受控物理远程开锁核验（可选）**：仅在门内有人看守、手动开启三重门控并显式授权本人账号后，门外按门铃 → 长按 2 秒 → Face ID + 原厂 6 位安全密码确认，核验物理门锁是否响应以及状态是否准确从 `accepted` 变为 `unlocked_confirmed`，并核对「门锁审计日志」哈希链记录。
- [ ] **R6 · 实机自动化与飞书脱敏通知**：启用「访客门铃提醒」或「夜间回家自动开灯」模板，实测门外按铃/开锁触发时效，确认飞书通知无敏感字段、无开锁链接、未上传访客照片。
