# 管理后台扩展库：离线迁移及撤回

只在既有 settings.data_dir 内新增 admin.db。服务启动、普通 GET 不执行 DDL，不复制厂商密钥，也不写旧数据。单进程、单调度器不变。开工前用独立环境复核工具版本；以下为运维手册，不是已执行的生产命令。

1. 确认已得到维护、备份、停写、迁移、上线/回退各项授权。记录实际版本和目录，确认没有运行中的安全关断、媒体任务或必须按时执行的计划。退出其他写入程序。以服务用户使用加密离线备份保存旧配置与全部 SQLite、JSON、自定义文件，SQLite 用备份 API 或完全停写后连 WAL 一致性复制；确认可恢复。勿上传备份。
2. 运行 `python scripts/admin_db.py preview --db /隔离副本/admin.db`。不创建文件；返回当前版本、目标版本、记录数。已有库执行完整性和外键检查。正式路径用 settings 默认值或明确同名绝对路径。未知版本禁止升级。
3. 对脱敏副本演练：`python scripts/admin_db.py apply --db /隔离副本/admin.db --save /隔离副本/pre-upgrade.sqlite --offline-confirm`。新库 0600；旧版本先备份，禁止覆盖备份；同版本幂等。版本与表结构处于同一事务。使用 verify 检查。可单独用 backup --save 新文件 --offline-confirm。失败保留现场，检查磁盘、权限、空库文件，不删除旧库。
4. 上线前重核验差异、服务属主和备份可恢复性。核验迁移前后规则/定时数量及目标 ID 集合、房间映射、内置场景目标和历史，旧 ID、调度器、协议文件不转换。先完成隔离回归，获批后才能停服、应用并只启动原 smarthome.service。检查健康、鉴权和业务 GET，不自动补发错过的任务。
5. 回滚需停写并单独批准：`python scripts/admin_db.py rollback --db /隔离副本/admin.db --save /隔离副本/post-upgrade.sqlite --restore /隔离副本/pre-upgrade.sqlite --offline-confirm`。新装退旧系统省略 --restore。--save 必须全新、同目录、支持硬链，保留完整后置库；只在回退版本代码配套时启用。不能自动将撤回后的新成员、授权或设备历史合入旧快照；人审差异，撤销有风险的会话，检查授权再恢复。禁止以回滚绕开设备保护。

## v11

admin_devices 用 device_id 作为不可改主键，仅覆盖名称、类别、房间、排序、启用、收藏、备注、隐藏及本地移除标记；admin_rooms 预留 household/residence/floor，逻辑删除后不重新生成历史归属；admin_categories 与类型解耦，admin_brand_aliases 只存别名。首次读取虚拟映射不写入，房间默认 UUID 由原房间名确定；修改时固化。未迁移时原管理入口继续工作，新页面提示不可用。
