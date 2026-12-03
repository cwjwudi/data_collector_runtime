# AGENTS.md — AI 协作入口

## 通用规则

- 不要为猜测出来、几乎不会发生的竞态或安全边界情况加复杂度。真觉得要加，先说清楚具体会怎么出错、概率多大、要多写多少代码，我同意了再做。不要悄悄扩大改动范围。
- 外部传进来的数据，只在入口那一层校验一次。往里传已经确定类型的值，内部不要反复做防御性检查。
- 不要提前抽只用一次的函数。只有会复用、包住了确实复杂的逻辑，或者它代表一个能起清楚名字的概念时才抽。
- 主函数只写正常流程，校验和细节放到它下面的小函数里。
- 注释只写不明显的约束和反直觉的行为，不给显而易见的代码写注释。
- 自动生成的文件不要手改，改源头后重新生成。
- 测试测真实实现，不要把业务逻辑抄一份进测试。尽量少用 mock。
- 按仓库现有的流程走，不要引入仓库没在用的工具或流程。
- Python 命令优先使用仓库根目录的 `.venv\Scripts\python.exe`，显式指定解释器路径，不依赖终端是否激活虚拟环境，也不要直接使用 PATH 中的 `python` / `py`。运行脚本、自检和安装依赖均遵守此规则；PowerShell 示例：`& .\.venv\Scripts\python.exe selfcheck.py`、`& .\.venv\Scripts\python.exe -m pip install ...`。本文中的 `python ...` 示例均指项目虚拟环境解释器。启动项目仍走 `start.bat`；虚拟环境缺失或不可用时先说明问题，不自动回退到系统 Python。

## 整体程序结构（双端联动）

本工作区包含**一套 B&R Automation Studio PLC 工程**与**一套多功能上位机运行时套件（SD SMA Runtime）**，两者通过 **OPC UA**（ARsim 默认 `127.0.0.1:4840`）联动：

```text
opcua-central/
├─ _AS/                        # B&R Automation Studio 4.12 工程（SD_SMA_SCADA_DEMO.apj）
│  ├─ br-auto-dev.json         # br-plc-toolchain 工程目标与 PVI 策略配置（唯一来源）
│  ├─ Logical/                 # PLC 逻辑：SMA（核心 DataSQL 采集/查询）、Archive（演示/压测）、mappView、Libraries
│  └─ Physical/                # 硬件/CPU/OPC UA 映射配置（默认 cp1586 / 5APC3100_KBU2_000）
├─ _Launcher/                  # 上位机统一启动器、Web 管理台（8090）、打包与 Windows 服务脚本
├─ _Prj/                       # 上位机多服务源码
│  ├─ SD_SMA_COMMON/           # 跨服务共享模块与前端公共底座
│  ├─ SD_SMA_DATA_COLLECTOR/   # 8091 数据采集服务 + CLI
│  ├─ SD_SMA_DATA_COLLECTOR_QUERY_WEB/ # 8092 历史查询与写回服务
│  ├─ SD_SMA_DB_ADMIN/         # 8093 数据库备份与运维服务
│  └─ SD_SMA_REPORT_COPY/      # 8094 报表归档复制服务
├─ config/                     # 各服务脱敏配置模板（DATA_ROOT 下）
├─ selfcheck.py                # 上位机统一自检入口（自动运行 *_check.py）
└─ .gemini/skills/             # AI Skills（同步于 .cursor / .agents / .codex）
```

---

## 一、B&R Automation Studio 工程（`_AS/`）与 AI Skills

### 1.1 AS 工程概览

- **工程入口**：`_AS/SD_SMA_SCADA_DEMO.apj`（Automation Studio 4.12 + mappView 5.24.1）。
- **工具链配置**：`_AS/br-auto-dev.json` — 默认配置 `cp1586`（`5APC3100_KBU2_000`）、工具链 `as4_default`、仿真目标 `arsim`（`127.0.0.1`）、PVI `write_policy: "whitelist"`。**禁止猜测目标 IP/配置/工具链，先读此文件**。
- **核心逻辑包（`_AS/Logical/`）**：
  - `SMA/`：与上位机 `sma_data_collect` 对接的核心任务（`DataSQLAla` 报警缓冲、`DataSQLAud` 审计缓冲、`DataSQLRec` 配方+查询、`DataSQLPro` 产品+查询、`DataSQLBat` 批次/批次信息、`LoadControl` 闭环 CPU 负载控制，以及 `GlobalDataSQL.typ/.var`）。
  - `Archive/`：基础测试与历史演示任务（`TimeSt`、`DataGen`、`DataRev`、`AlarmQuerry`、`AuditQuerry`、`Trend`、`ParallelTest`）。
  - `mappView/`：HMI 页面与布局资源；`Libraries/`：官方库及 `LxVar`、`BrRand` 等库。
- **OPC UA 对外接口**：`_AS/Physical/<Config>/<CPU>/Connectivity/OpcUA/OpcUaMap.uad`（开放 `gDataSQLHeartBeat`、`gDataSQLCommFault`、`gDataSQLRecipe`、`gDataSQLProduct`、`gDataSQLBatch`、`gDataSQLBatchInfo`、`gDataSQLOperate`、`guiDBHeartBeat`、`guiDQHeartBeat` 及任务变量）。
- **版本控制注意**：`_AS/` 当前在 `.gitignore` 中作为本地联调工程存在；其 `Temp/`、`Binaries/`、`Diagnosis/`、`*.isopen`、`*.set` 均为编译/IDE 产物，切勿当作源码依据。

### 1.2 可用 Skills（涉及 B&R PLC 任务时先读对应 `SKILL.md`）

AI **具备通过 Skill 自主开发、编译、仿真部署与在线验证 B&R PLC 程序的能力**，遇到以下任务必须先读取对应 Skill 说明再执行：

| Skill | 何时使用 | 核心能力 |
|---|---|---|
| `br-plc-toolchain` | 编译、打包、ARsim 仿真、下载、变量读写、Logger 诊断、Trace、闭环测试 | 调用 `plc-cli.cmd`（经 `BR_PLC_TOOLCHAIN_ROOT` 或 `PATH`）与 `PviClient` SDK 自主完成完整工程闭环 |
| `create-fb` | 新建、改造或代码审查 B&R 功能块（C/ST） | 按贝加莱《标准化功能块 V4.15》规范先定 5 项设计契约再写代码，确保单一 `g<PkgName>Ctrl` 接口、Mode 1/2/3、5 步骨架与零警告 |
| `assemble-feature` | 从 `featlib` 模板库往 `_AS` 装配标准功能 | 先演练再 `--apply` 写盘备份，再 `check.py` 校验；不手改 `Package.pkg`/`Cpu.sw` XML |
| `extract-feature` | 把参考 AS 工程或 CHM 例程收进 `featlib` | 提取自包含功能包（`CARD.md` + `feature.json` + `files/` 闭包） |

### 1.3 使用 `br-plc-toolchain` 自主编译与验证标准流程

所有 `plc-cli` 命令统一带 `--json`，以 `<skill_dir>\scripts\plc-cli.cmd`（或 `PATH` 中的 `plc-cli`）调用，工程路径指向 `_AS`：

1. **静态检查与环境体检**（改完 `.pkg` / `.prg` / `Cpu.sw` 后必跑）：
   - `plc-cli inspect -p _AS --json`
   - `plc-cli validate -p _AS -t arsim --json` / `plc-cli doctor -p _AS -t arsim --json`
2. **自主编译与 RUC 打包**：
   - `plc-cli build -p _AS -t arsim --ruc --json`
3. **ARsim 仿真部署或增量下载**：
   - 先查占用：`plc-cli arsim occupancy --json`（严禁抢占或停掉其他工程占用的 IP）
   - 首次拉起：`plc-cli arsim provision -p _AS -t arsim --execute --json`（生命周期管理用 `arsim list|stop|restart|clean`）
   - 更新已运行目标：`plc-cli download check -p _AS -t <target> --json` → 核对无误后 `plc-cli download run -p _AS -t <target> --request-id <id> --execute --json`
4. **在线验证、诊断与 Trace**：
   - 确认进入 RUN 并检查异常日志：`runtime discover`、`runtime read` / `runtime read-batch`、`logger read --mode aggregate --min-severity warning`
   - 若 ARsim/授权测试 PLC 进入 `SERVICE` 态：`runtime control -p _AS -t <target> --action warmstart --execute --json`
   - 短期高速采样（最低 20 ms）：`trace start` → `trace status` → `trace stop` / `trace read`
   - 复杂多步闭环回归：用工具链 Python 环境编写独立脚本调用公开 `from br_plc_toolchain import PviClient`
5. **PLC 安全红线（不可妥协）**：
   - 严格遵守 `_AS/br-auto-dev.json` 的 `role` / `write_policy` / `write_whitelist`；写操作与下载必须显式传 `-t <target>` 和 `--execute`。
   - 绝不由 ARsim 权限推断实机 PLC 权限；`production` 目标永久禁止写、下载与运行控制；严禁操作 Safety 对象/日志与未授权物理 IO；严禁 import 或反射工具链私有内部实现（`tools.mcp_server.toolchain`）。
   - 修改 `_AS` 且需端到端验证时，可拉起 ARsim（OPC UA `127.0.0.1:4840`）后配合上位机 `SD SMA Runtime` 完成联合验证。

---

## 二、多功能上位机套件（SD SMA Runtime）

SD SMA Runtime 为独立运行时工程：统一 Launcher 管理 4 个 FastAPI 服务，从 B&R PLC 经 OPC UA 采集数据写入 MySQL/SQLite，并提供历史查询与写回、数据库运维、报表归档。

### 2.1 入口与端口

| 用途 | 入口 |
|---|---|
| 启动（开发机） | `start.bat` → `_Launcher/sd_sma_launcher.py` |
| 停止 | `stop.bat` |
| Launcher 配置 | `_Launcher/launcher_config.json`（服务/端口/健康检查/环境变量的唯一来源） |
| 构建 | `build.bat source`（便携包）/ `build.bat installer`（安装包）→ 输出 `_Build/` |

| 端口 | 进程 | ASGI 入口（cwd 相对仓库根） | 职责 |
|---|---|---|---|
| 8090 | Launcher 管理台 | `_Launcher/launcher_web.py` | 进程启停、健康检查、资源监控、安装/服务管理 |
| 8091 | SD SMA Collector | `_Prj/SD_SMA_DATA_COLLECTOR/web_config/main.py` → `web_config.main:app` | OPC UA/HTTP 采集、持久化队列、写库、心跳/反馈写回、Web 配置与点位浏览 |
| 8092 | SD SMA Query Web | `_Prj/SD_SMA_DATA_COLLECTOR_QUERY_WEB/app/main.py` → `app.main:app` | 历史查询、分表路由、模糊查询、SQL/OPC UA 写回与监控 |
| 8093 | SD SMA DB Admin | `_Prj/SD_SMA_DB_ADMIN/app/main.py` → `app.main:app` | 数据库备份、恢复与运维管理 |
| 8094 | SD SMA Report Copy | `_Prj/SD_SMA_REPORT_COPY/app/main.py` → `app.main:app` | 报表归档与复制 |

采集器另有 CLI 入口：`_Prj/SD_SMA_DATA_COLLECTOR/main.py --config <json>`（不经 Web，直接跑采集）。

### 2.2 共享代码

跨服务代码只放 `_Prj/SD_SMA_COMMON/sd_sma_common/`：
- `opcua_manager.py`：集中化 OPC UA 配置与连接管理
- `password_store.py`：Fernet 密钥与加密密码存储
- `session_bridge.py`：PLC 会话单点登录桥接
- `filesystem_browser.py`：白名单文件浏览
- `web/`：前端公共底座（`base.css`、`i18n.js`、`zh.js`）

各服务用 `sys.path` 注入 `COMMON_ROOT` 引用，**不要复制粘贴副本**。

### 2.3 前端规范（页面/样式/文案）

公共底座在 `_Prj/SD_SMA_COMMON/sd_sma_common/web/`（`base.css`、`i18n.js`、`zh.js`），各服务 `app.mount("/common", StaticFiles(...))` 后经 `/common/...` 引用。示范页：`SD_SMA_DATA_COLLECTOR_QUERY_WEB/app/static/query.html`。

- **样式**：新页面先引 `/common/base.css` 再引页面自己的 css；页面 css 只写页面专属规则。公共类（`page-nav`/`panel`/`row`/按钮/表单）只在 `base.css` 维护，**禁止复制副本**到服务 css；颜色/字号/圆角用 `--sd-*` 变量。
- **文案（语言系统）**：用户可见文案不写死。HTML 用 `data-i18n="key"`（属性用 `data-i18n-placeholder` / `data-i18n-aria`），JS 用 `SdI18n.t('key', {参数})`；新 key 加到 `/common/zh.js`，命名 `页面.区块.元素`（跨页复用放 `nav.*` / `common.*`）。当前单语言（中文）；加新语言 = 加一份 `<lang>.js` + 在 `i18n.js` 的 `LANGS` 注册，业务代码零改动。
- **静态资源缓存**：css/js 引用统一带 `?v=YYYYMMDD_NN`，改动后递增。
- **迁移**：老页面仍持有自己的公共样式副本与硬编码中文；动到哪页迁哪页，不一次性全量重写。
- 改动文案/底座后跑 `& .\.venv\Scripts\python.exe -m sd_sma_common.web_i18n_check`。

### 2.4 数据根目录 DATA_ROOT

默认 = 仓库根，可用环境变量 `SD_SMA_DATA_ROOT` 覆盖（Windows 服务安装时指向 ProgramData）。
`config/`、`logs/`、`backups/`、`secrets/`、`ImportBox/` 都在 `DATA_ROOT` 下。

---

## 目录红线与冻结区

- `logs/`、`secrets/`、`backups/`、`ImportBox/`、`state/` 是运行时产物：**不提交、不作为代码依据**。
- 仓库内配置必须脱敏；fernet key 已被 `.gitignore` 覆盖，真实密钥永不入库。
- `__pycache__/`、`_Build/`、`.venv/`、`wheelhouse/` 为再生产物，不提交；`_AS/` 当前已被 `.gitignore` 忽略，本地维护，不把 `_AS/Temp/`、`Binaries/`、`Diagnosis/` 当作源码。
- **冻结区（只读，暂缓）`_Archive/`**：原 `_Docs/` 全部文档已归档至 `_Archive/_Docs/`，只读封存，不再更新；仅在用户明确要求时阅读引用。其中 `FDA21Cfr11/` 与 Part 11 计划类文档仅为规划存档，**不要据此实现任何 Part 11 功能**（审计上传、电子签名、身份传递等），相关开发与测试整体暂缓。

## 代码约定

- 修 bug 先 grep 所有调用方，在共享函数修根因，不在单个调用处贴补丁。
- 非平凡 Python 逻辑留一个可运行自检（assert 式脚本，无框架，命名 `*_check.py`）。范例：`_Prj/SD_SMA_COMMON/sd_sma_common/session_bridge_check.py`（离线 FakePlc 自检；`--live` 连真实 PLC）。
- 详细上位机架构与数据流见（已归档）`_Archive/_Docs/SD_SMA_Runtime 架构与数据流.md`。

## AI 交付要求（DoD）

每次改动的交付必须满足，缺一不算完成：

1. **验证跑过并贴结果**：
   - **涉及 Python 代码**：交付前运行 `& .\.venv\Scripts\python.exe -u selfcheck.py`（自动发现并运行所有 `*_check.py`），汇报中附上最后的 `x/y passed` 行；新增逻辑必须新增/更新对应 `*_check.py`。
     - **Windows 沙箱阻塞注意**：在禁止回环网络的终端沙箱中，任何创建 `asyncio` 事件循环或使用 FastAPI `TestClient` 的自检脚本（如 `database_binding_check.py`、`web_i18n_check.py`）都会卡死在 CPython `socket._fallback_socketpair()` 的 `127.0.0.1` `accept()` 上直至 180s 超时。这属于沙箱网络隔离限制而非代码 bug，**不要为此修改业务或测试的事件循环**；运行 `selfcheck.py` 时加 `-u` 关闭缓冲，一旦发现卡在首个 `asyncio`/`TestClient` 脚本应立即中止，改在沙箱外（经用户批准）或提示用户在本机终端执行。
   - **涉及 B&R AS/PLC 代码（`_AS/`）**：通过 `br-plc-toolchain` 执行 `inspect` + `build`（按需 ARsim 部署与在线验证/Logger 检查），**分别汇报**编译、部署、PVI/Runtime 与应用验证结果及日志/局限。
2. **文档不散落**：不新建顶层 `.md`/`.html`；说明写进 commit message 或代码 docstring。确需成文，放 `_Prj/<服务>/docs/` 下并在汇报中说明理由。
3. **汇报三要素**：改了哪些文件、怎么验证的（自检/编译/仿真输出与命令）、遗留什么（未覆盖项、已知边界）。没有验证项时写"仅静态检查"。
4. **提交规范**：commit message 一行中文，`<类型>: <摘要>`，类型取 `feat / fix / refactor / docs / chore`；不动 `logs/`、`secrets/`、`backups/`、`state/`。

