# 管理后台扩展库：离线迁移及撤回

只在既有 settings.data_dir 内新增 admin.db。服务启动、普通 GET 不执行 DDL，不复制厂商密钥，也不写旧数据。单进程、单调度器不变。开工前用独立环境复核工具版本；以下为运维手册，不是已执行的生产命令。

1. 确认已得到维护、备份、停写、迁移、上线/回退各项授权。记录实际版本和目录，确认没有运行中的安全关断、媒体任务或必须按时执行的计划。退出其他写入程序。以服务用户使用加密离线备份保存旧配置与全部 SQLite、JSON、自定义文件，SQLite 用备份 API 或完全停写后连 WAL 一致性复制；确认可恢复。勿上传备份。
2. 运行 `python scripts/admin_db.py preview --db /隔离副本/admin.db`。不创建文件；返回当前版本、目标版本、记录数。已有库执行完整性和外键检查。正式路径用 settings 默认值或明确同名绝对路径。未知版本禁止升级。
3. 对脱敏副本演练：`python scripts/admin_db.py apply --db /隔离副本/admin.db --save /隔离副本/pre-upgrade.sqlite --offline-confirm`。新库 0600；旧版本先备份，禁止覆盖备份；同版本幂等。版本与表结构处于同一事务。使用 verify 检查。可单独用 backup --save 新文件 --offline-confirm。失败保留现场，检查磁盘、权限、空库文件，不删除旧库。
4. 上线前重核验差异、服务属主和备份可恢复性。核验迁移前后规则/定时数量及目标 ID 集合、房间映射、内置场景目标和历史，旧 ID、调度器、协议文件不转换。先完成隔离回归，获批后才能停服、应用并只启动原 smarthome.service。检查健康、鉴权和业务 GET，不自动补发错过的任务。
5. 回滚需停写并单独批准：`python scripts/admin_db.py rollback --db /隔离副本/admin.db --save /隔离副本/post-upgrade.sqlite --restore /隔离副本/pre-upgrade.sqlite --offline-confirm`。新装退旧系统省略 --restore。--save 必须全新、同目录、支持硬链，保留完整后置库；只在回退版本代码配套时启用。不能自动将撤回后的新成员、授权或设备历史合入旧快照；人审差异，撤销有风险的会话，检查授权再恢复。禁止以回滚绕开设备保护。

## v11

admin_devices 用 device_id 作为不可改主键，仅覆盖名称、类别、房间、排序、启用、收藏、备注、隐藏及本地移除标记；admin_rooms 预留 household/residence/floor，逻辑删除后不重新生成历史归属；admin_categories 与类型解耦，admin_brand_aliases 只存别名。首次读取虚拟映射不写入，房间默认 UUID 由原房间名确定；修改时固化。未迁移时原管理入口继续工作，新页面提示不可用。

## v12

在 v11 之后添加 samples（设备+指标+UTC 秒唯一，时间索引）、rollups（小时/日及首末值）、analytics_config（电价默认未设、下游排除、保留天数）、retention_state（不可回填的封存线）。不扫描生产历史回填。旧库须升级，禁止手改 user_version。tests/test_pc_migrations.py 构造无身份的 v11 副本，保留房间、校验旧快照与配置默认值。

按 16 个设备、每台 6 个指标、每 5 分钟一次上限基线估算每日约 2.76 万行，90 天约 249 万行；变化和事件可能更多。按每行含索引约 200 B 粗估原始 0.50 GB，另预留聚合、备份、临时空间；应以实际 page_count × page_size、增量和可用空间修订保留策略。保留期不是自动删除授权。

清理独立执行，默认 python scripts/telemetry_retention.py preview；先停止写入、复核预览，授权后执行 apply --offline-confirm --confirm 预览确认值 --save 新备份路径。预览变化、汇总不完整、复用备份等拒绝。先核验备份再清理，恢复时用上述 rollback 并校验备份截止点以后新增数据的差异。

## v13

在 v12 后创建 admin_users、admin_roles、admin_sessions、legacy_identity、legacy_revocations、job_grants、job_editors、admin_audit 及相关索引。无明文会话、无默认成员、无自动扩权；legacy 来自原配置。job_grants（原授权人）、job_editors（后续修改人）指向现有业务任务 ID，不在定时库、规则库加列。验证旧数据行数、PRAGMA integrity_check、foreign_key_check 和代表性资源 ID、样本值、回退后版本，详见 tests/test_pc_migrations.py。验收为人工合成的脱敏副本，不含生产数据。

**撤回约束**：只能在全应用停写后操作。v13 新建规则、定时、检查点若直接配旧代码或丢失管理库会失去归属约束。须先按任务清单核对并隔离新计划、保留必要关断；原账户旧签名和回退后会话需复核，必要时单独授权轮换。完整保留升级后配置和所有库的加密快照，绝不能只删 admin.db。回退后以不带真实控制的健康/登录/读取复核，人工确认安全后恢复服务。
