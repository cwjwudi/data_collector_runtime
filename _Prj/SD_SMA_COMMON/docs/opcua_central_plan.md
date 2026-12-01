# OPC UA 集中管理改造与联调计划

> 分支：`opcua-central`  
> 基线提交：`b4b42a6`（已完成 `sd_sma_common.opcua_manager` 核心模块与三处服务后端迁移）

---

## 1. 联调环境与凭据约定（供 AI 执行时直接读取）

### 1.1 数据库环境（MySQL）
- **Host**：`127.0.0.1`
- **Port**：`3306`
- **Username**：`root`
- **Password**：`123456`（仅用于本机开发/联调测试；正式发布或提交脱敏模板时不得包含真实生产密码）
- **目标数据库名**：`wn_10`（联调前如不存在则自动 `CREATE DATABASE IF NOT EXISTS wn_10`）

### 1.2 B&R AS 仿真环境（由 AI 通过 `plc-cli` 自动编译与部署）
- **AS 工程目录**：`_AS/`（工程文件 `_AS/SD_SMA_SCADA_DEMO.apj`，已在 `.gitignore` 中忽略）
- **目标配置**：`cp1586`（已在 `_AS/br-auto-dev.json` 中配置，目标 `arsim`，工具链 `as4_default`）
- **测试范围**：**仅测试 OPC UA，不测试 mappView**
- **OPC UA Endpoint**：`opc.tcp://127.0.0.1:4840/`（Namespace `6`）
- **OPC UA 账号**：支持匿名访问（`Anonymous` / `Everyone`），亦预置管理员账号 `br` / `123`
- **关键 CLI 命令**（在 `_AS/` 目录执行）：
  - 编译并打 RUC 包：`plc-cli build -p . -t arsim --ruc --json`
  - 拉起隔离 ARsim：`plc-cli arsim provision -p . -t arsim --execute --json`
  - 在线检查/读写：`plc-cli runtime discover -p . -t arsim --json`、`plc-cli runtime read` / `runtime write`

### 1.3 各服务联调配置文件
- **SD SMA Collector (8091)**：`config/collector/AA_full_function_test.json`
- **SD SMA Query Web (8092)**：`config/query_web/default.json`
- **SD SMA DB Admin (8093)**：`config/db_admin/default.json`
- **SD SMA Report Copy (8094)**：`config/report_copy/default.json`
- **集中 OPC UA 配置文件**：`DATA_ROOT/config/opcua.json`（通过 Launcher 管理台维护）

### 1.4 Python 解释器规则
- 所有脚本、自检与依赖命令统一使用仓库根目录虚拟环境：`& .\.venv\Scripts\python.exe ...`

---

## 2. 本次已同步修正的配置偏差

1. **`config/collector/AA_full_function_test.json`**
   - `database.name` 由 `sma_data_collector_fulltest` 修正为 `wn_10`。
   - `database.data_groups` 补齐缺失的 `Data_Recipe`（与 `connections[0].data_groups` 的 6 个数据组一致：`Data_Recipe`、`Data_Product`、`Data_Alarm`、`Data_Audit`、`Data_Batch`、`Data_BatchInfo`）。
   - `database` 连接参数为 `127.0.0.1:3306` / `root` / `123456`。
   - 全部 104 个 OPC UA 点位已核对与 `_AS/Physical/cp1586/.../OpcUaMap.uad` 100% 匹配。
2. **`config/query_web/default.json`**
   - `app_settings.database` 对齐为 `127.0.0.1:3306` / `wn_10` / `root` / `123456`。
   - `opcua.endpoint_url` 由旧 IP `opc.tcp://192.168.50.233:4840/` 修正为 `opc.tcp://127.0.0.1:4840/`，并预置 `cp1586` 真实点位列表（`uiHeartBeat`、`diCursor`、`strStartTime`、`strSQLQuery`、`gDataSQLHeartBeat`）。
   - `query_view.views.table.per_group`、`group_baselines` 与 `plugins.modules.general` 由旧 demo 组（`sensor_group_1` / `sensor_group_2`）修正为与 `AA_full_function_test.json` 对应的真实表组（`data_product`、`data_alarm`、`data_audit`、`data_batch`、`data_batchinfo`、`data_recipe`）。

---

## 3. 多语言系统（i18n）强制规范

后续需要无痛切换多语言（新增 `<lang>.js` + 在 `i18n.js` 的 `LANGS` 注册，业务代码零改动），所有新增/改动前端代码必须严格遵守：

1. **禁止硬编码用户可见中文**
   - HTML 静态文案统一使用 `data-i18n="key"`，占位符用 `data-i18n-placeholder="key"`，无障碍标签用 `data-i18n-aria="key"`。
   - JS 动态文案/按钮/弹窗/toast 统一使用 `SdI18n.t('key', { param })`（保持单引号写法以匹配 `web_i18n_check.py` 静态检查）。
   - 新 key 统一添加到 `_Prj/SD_SMA_COMMON/sd_sma_common/web/zh.js`，命名遵循 `页面.区块.元素`（如 `launcher.opcua.*`、`collector.opcua.*`、`query.config.opcua.*`，通用文案放 `common.*`）。
2. **缓存与加载顺序**
   - 页面先引入 `/common/zh.js?v=...`、`/common/i18n.js?v=...`，再引入页面业务 JS。
   - 改动 `zh.js` 或业务 CSS/JS 后必须递增 `?v=YYYYMMDD_NN`。
3. **样式底座**
   - 复用 `/common/base.css` 变量与公共样式，禁止复制公共类到各服务 CSS。
4. **自动化校验**
   - 扩展 `_Prj/SD_SMA_COMMON/sd_sma_common/web_i18n_check.py`，将 `_Prj/SD_SMA_DATA_COLLECTOR/web_config/static/*.html` 纳入 `data-i18n*` 扫描，杜绝漏 key、死 key。

---

## 4. 分阶段实施计划

### 阶段 1：Launcher 集中管理 API + 前端页面（端口 8090）

**改动文件**：
- `_Launcher/launcher_web.py`
- `_Launcher/sd_sma_launcher.py`
- `_Launcher/static/index.html`
- `_Launcher/static/app.js`
- `_Launcher/static/styles.css`
- `_Prj/SD_SMA_COMMON/sd_sma_common/web/zh.js`
- `_Launcher/launcher_opcua_check.py`（新增离线自检）

**核心工作**：
1. **后端 API（受 `require_admin` 保护）**：
   - `GET /api/launcher/opcua/endpoints`：返回 `default_endpoint` 与脱敏后的全部端点列表。
   - `POST /api/launcher/opcua/endpoints`：新增/更新端点（支持 `endpoint_url`、`username`、`password`、`clear_password`、`namespace`、`timeout_s`、`set_default`），写入 `DATA_ROOT/config/opcua.json` 后自动重启运行中的 `collector_web`、`query_web`。
   - `PUT /api/launcher/opcua/default`：切换默认端点并重启运行中的受影响服务。
   - `DELETE /api/launcher/opcua/endpoints/{name}`：删除端点并重启运行中的受影响服务。
   - `POST /api/launcher/opcua/endpoints/{name}/test`：通过 `default_connection_manager.check_connection` 测试连通性，返回服务器产品名、状态与命名空间数。
2. **Launcher 环境变量透传**：
   - `_Launcher/sd_sma_launcher.py` 启动子服务时确保透传 `SD_SMA_DATA_ROOT`、`SD_SMA_OPCUA_CONFIG`（若已配置），保证各服务定位同一份 `config/opcua.json`。
3. **Launcher 前端页面**：
   - 导航新增「OPC UA 配置」页签，提供端点卡片列表（默认标识、URL、用户名、密码配置状态、编辑/测试/设为默认/删除）与新增/编辑弹窗。
   - 全部新增文案走 `SdI18n`，不写死中文。
4. **验收**：
   - 运行 `& .\.venv\Scripts\python.exe selfcheck.py` 与 `& .\.venv\Scripts\python.exe -m sd_sma_common.web_i18n_check` 全部通过（除未装 Inno Setup 6 的 `installer_mode_check.py`）。

---

### 阶段 2：Collector（8091）& Query Web（8092）前后端打通 `endpoint_ref`

**改动文件**：
- `_Prj/SD_SMA_DATA_COLLECTOR_QUERY_WEB/app/models.py`
- `_Prj/SD_SMA_DATA_COLLECTOR_QUERY_WEB/app/main.py`
- `_Prj/SD_SMA_DATA_COLLECTOR_QUERY_WEB/app/static/config.html`
- `_Prj/SD_SMA_DATA_COLLECTOR_QUERY_WEB/app/static/config.js`
- `_Prj/SD_SMA_DATA_COLLECTOR/web_config/main.py`
- `_Prj/SD_SMA_DATA_COLLECTOR/web_config/static/config.html`
- `_Prj/SD_SMA_DATA_COLLECTOR/web_config/static/config.js`
- `_Prj/SD_SMA_COMMON/sd_sma_common/web/zh.js`
- `_Prj/SD_SMA_COMMON/sd_sma_common/web_i18n_check.py`
- `_Prj/SD_SMA_COMMON/sd_sma_common/opcua_manager_check.py`

**核心工作**：
1. **Query Web（8092）**：
   - `OpcUaSettingsRequest`、`OpcUaBrowseRequest` 增加 `endpoint_ref: str = ""`，保存时不再丢失集中端点引用。
   - 新增只读端点列表接口 `GET /api/config/opcua/central-endpoints`。
   - `/api/opcua/check`、`/api/config/opcua`（`test_only`）与 `/api/config/opcua/browse` 支持按 `endpoint_ref` 解析集中端点。
   - 保存 OPC UA 配置后调用 `opcua_client.close_pool()` 主动失效旧会话。
   - 配置页「OPCUA 设定 → 连接」增加「集中端点」下拉选择（自定义手填 / 集中端点列表），选集中端点时只读显示对应端点信息。
2. **Collector Web（8091）**：
   - 新增只读端点列表接口 `GET /api/opcua/central-endpoints`。
   - 左侧「OPC UA 浏览器」增加集中端点下拉框，一键传 `endpoint_ref` 连接并浏览节点。
   - 右侧「通信（communications）」表格支持选择集中端点 `endpoint_ref`（保留旧 `host`/`port` 与 `username`/`password` 兼容）。
3. **i18n 与离线自检**：
   - 所有新增 UI 文案全部走 `SdI18n`。
   - 扩展 `web_i18n_check.py` 扫描 Collector HTML。
   - 扩展 `opcua_manager_check.py` 覆盖 Query Web / Collector 新接口与 `endpoint_ref` 往返保存。

---

### 阶段 3：ARsim 部署、数据库准备与配置对齐（由 AI 自动执行）

1. **拉起 ARsim（`cp1586`）**：
   - 使用 `plc-cli arsim provision -p . -t arsim --execute --json` 启动隔离仿真实例（如已存在同名实例则评估复用或 `--replace-existing`）。
   - 使用 `plc-cli runtime discover -p . -t arsim --json` 与 `runtime read` 确认仿真处于 `RUN`，且 `127.0.0.1:4840` OPC UA 端口开放。
2. **准备 MySQL 数据库 `wn_10`**：
   - 使用 `127.0.0.1:3306` / `root` / `123456` 执行 `CREATE DATABASE IF NOT EXISTS wn_10 CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`。
3. **启动 Runtime 服务并创建集中端点**：
   - 启动 Launcher 及 4 个业务服务，确认健康检查全部就绪。
   - 通过 Launcher API 创建集中端点（如 `arsim_cp1586` → `opc.tcp://127.0.0.1:4840/`，设为默认）并完成「测试连接」。

---

### 阶段 4：端到端全链路联调验收（仅 OPC UA，不测 mappView）

1. **Launcher（8090）验收**
   - 集中 OPC UA 端点 CRUD、设为默认、连接测试均正常返回 `ok: true` 及服务器信息。
   - 修改集中端点配置后，确认运行中的 `collector_web` / `query_web` 自动重启并生效。
2. **Collector（8091）验收（`AA_full_function_test.json`）**
   - 使用集中端点浏览 `cp1586` 节点树并获取节点元数据。
   - 将 `PLC_TPS` 关联到集中端点（或验证默认回退），启动采集任务。
   - 校验心跳写入 `ns=6;s=::AsGlobalPV:gDataSQLHeartBeat`。
   - 通过 `plc-cli runtime write` 触发 `gDataSQLOperate.*CollectEnable` 及插入触发位，验证 MySQL `wn_10` 成功建表并写入 `data_recipe` / `data_product` / `data_alarm` / `data_audit` / `data_batch` / `data_batchinfo` 数据。
3. **Query Web（8092）验收（`default.json`）**
   - 配置页选择同一集中端点，完成连通测试与点位浏览。
   - 验证心跳周期写入 `ns=6;s=::DataRev:uiHeartBeat`。
   - 验证查询 `wn_10` 中 Collector 写入的历史数据、分页、精确/模糊条件查询，以及 OPC UA 写回（`ns=6;s=::DataRev:diCursor`、`strStartTime`、`ns=6;s=::DataSQLAla:strSQLQuery`）。
4. **收尾与交付检查**
   - 清理临时测试数据（如需要）或确认 `git status` 仅包含预期代码与配置变更。
   - 运行 `& .\.venv\Scripts\python.exe selfcheck.py` 与 `& .\.venv\Scripts\python.exe -m sd_sma_common.web_i18n_check`，输出完整验证结果。
