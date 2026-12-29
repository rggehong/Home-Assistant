# 部署、回滚与后续去品牌化迁移手册

## 1. 当前线上部署拓扑
- 运行主机：`143`（公网 SSH 别名 `143-public`）
- 当前部署目录：`/opt/gree-ac-control`
- 当前系统服务：`gree-ac-control.service`（运行用户 `gree-home:gree-home`，监听 `127.0.0.1:8765`）
- 反向代理：`/etc/nginx/conf.d/nginx-home.conf` → `http://127.0.0.1:8765`

## 2. 标准部署与验证步骤
```bash
cd /opt/gree-ac-control
sudo .venv/bin/python -m unittest discover -s tests
sudo systemctl restart gree-ac-control
sleep 4
sudo systemctl is-active gree-ac-control
```

## 3. 快速回滚方案
```bash
cd /opt/gree-ac-control
sudo git revert --no-edit <commit_sha>
sudo systemctl restart gree-ac-control
```

## 4. 后续平滑去品牌化迁移方案（`/opt/gree-ac-control` → `/opt/smarthome`）

> 现阶段代码已通过 `app/core/config.py` 同时支持 `SMARTHOME_*` 与历史 `GREE_*` 环境变量。当您选择窗口期更正部署路径与服务名时，按以下**零数据丢失、可秒级回滚**步骤执行：

1. **备份数据目录**：
   ```bash
   sudo tar -czf /root/smarthome-data-backup-$(date +%Y%m%d%H%M).tar.gz /opt/gree-ac-control/data /opt/gree-ac-control/.env
   ```
2. **停止旧服务并迁移目录（保留软链接兼容历史脚本）**：
   ```bash
   sudo systemctl stop gree-ac-control
   sudo mv /opt/gree-ac-control /opt/smarthome
   sudo ln -s /opt/smarthome /opt/gree-ac-control
   ```
3. **新增 `smarthome.service` 并切换**：
   - 将 `/etc/systemd/system/gree-ac-control.service` 复制为 `/etc/systemd/system/smarthome.service`，把 `WorkingDirectory`、`EnvironmentFile`、`ExecStart` 中的 `/opt/gree-ac-control` 替换为 `/opt/smarthome`；
   - `sudo systemctl daemon-reload && sudo systemctl disable gree-ac-control && sudo systemctl enable --now smarthome`；
4. **环境变量逐步替换**（可选）：在 `.env` 中将平台级 `GREE_API_TOKEN` 等逐步改名为 `SMARTHOME_API_TOKEN`（格力空调专属的 `GREE_TARGET_IPS` / `GREE_DISCOVERY_SECONDS` 保留不变）。
5. **回滚**：如遇异常，停用 `smarthome.service`、移除软链接并 `mv /opt/smarthome /opt/gree-ac-control` 后启动 `gree-ac-control.service` 即可 30 秒恢复。

## P13 标准化迁移完成记录 (2026-12-29)
- 生产目录已切换至 `/opt/smarthome`（独立新建 `/opt/smarthome/.venv` Python 3.14 虚拟环境）。
- Systemd 服务已切换至 `/etc/systemd/system/smarthome.service`（已启用并运行），旧 `gree-ac-control.service` 已停止并禁用，确保严格单实例运行。
- 旧目录 `/opt/gree-ac-control` 保留为只读冷备快照，确认稳定运行一段时间后可按需归档清理；如需回滚，须先 `systemctl stop --now smarthome.service` 再启用旧服务，严禁双实例并存。
