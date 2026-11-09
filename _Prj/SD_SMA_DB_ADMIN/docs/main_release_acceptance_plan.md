# SD SMA 合并 main 与正式发布验收计划

日期：2026-11-06。状态：执行中；本机安装验收已获授权，尚未满足合并/正式发布条件。

本文用于持续记录发布 TODO 和验收结果，放在现有 DB Admin 文档目录，避免顶层散落文档。后续逐项记录通过、失败或阻塞及证据；未执行不得勾选。用户本次要求恢复完整发布验收，取代历史交接中的“最终虚拟机验收暂缓”和“标准版升级不支持”的旧范围。

## 1. 目标与最新范围

将当前 `variant/managed-mariadb` worktree 的完整内容经过修复、回归、真实安装及业务联调后合入 `main`，从 main 生成正式发布产物。

按用户最新纠正，旧标准版升级采用以下行为：

- 不再因发现标准版而拒绝安装；其他真实安装错误仍正常报告。
- 不验证、解密或自动迁移旧数据库连接配置与凭据，不要求旧数据库在线。
- 升级后的管理首页明确显示“请重新配置数据库”，提供现有数据库配置入口。
- 在用户完成新的数据库选择与应用前，不使用旧连接或静默切到内置空库，不自动开始采集。管理首页和配置入口必须可用。
- 重新配置可以选择继续连接原外部数据库；连接原库后应能查询原有兼容业务数据。选择内置库不自动搬迁历史数据。
- 其他业务配置继续保留并验证：OPC UA、采集点与触发、查询条件与回写设置、数据库运维输出目录、Report Copy 目录及复制选项。
- 已配置好的新版覆盖安装必须保留数据库选择和凭据；不能每次重装都要求重新配置。新装继续使用现有内置数据库初始化流程。
- “丢弃旧数据库配置验证”不等于删除历史数据库、备份、其他配置或原始文件。测试与升级保留可恢复副本，不清理客户数据。

## 2. 已确认基线与需要补充的事项

- 当前 worktree：`C:\Users\BR\codex_ws\data_collector_runtime_managed`；分支 `variant/managed-mariadb`；HEAD `2f4858a`。
- main 在 `C:\Users\BR\codex_ws\data_collector_runtime`，本次静态检查时干净；main 为 `dd602f0` / `v1.0.2`，当前分支领先 8 个提交。尚未刷新远端，正式合并前重新确认。
- 当前有 14 个已暂存文件，涉及启动、账号、PIN、数据库页面和 DB Admin；它们是待发布内容的一部分，不能遗漏、覆盖或视作已验收。
- 安装拦截源头：`_Launcher/installer/Manage-SD_SMA-Database.ps1` 的 Preflight；初始化脚本仅在 launcher 配置不存在时复制默认配置。仅删除拦截不足以实现升级后的重新配置流程。
- `selfcheck.py` 包含可跳过真实数据库测试的脚本；总计通过不代表真实数据库、安装生命周期或 OPC UA 已通过。报告必须单列 SKIP，实际补跑。
- 现有历史交接仍描述独立托管版发布和验收暂缓；本次发布需更新有效说明、版本及产品显示信息，保留历史记录本身。
- 本地项目解释器 `.venv\Scripts\python.exe` 存在；尚未验证其运行状态与依赖。

建议补充的发布必测项：旧标准版覆盖升级、新版覆盖安装、服务/手动模式互换、机器重启、卸载保留与重装恢复、真实备份恢复、失败后重试、最终 main 产物复验和发布回退。

## 3. 顺序与 TODO

### P0：冻结待验收版本和准备环境

- [x] 核对暂存与未暂存差异，确认所有待发布改动和 main 最新状态；记录起点提交及差异清单。
- [x] 验证本 worktree 的项目解释器、现有依赖、Inno Setup、编译工具、WinSW、数据库服务端及客户端构建依赖；只用现有项目流程。
- [x] 首轮运行统一自检，记录真实 `selfcheck: x/y passed`、失败项和 SKIP，建立基线。
- [x] 按用户指定改用本机，确认管理员执行与完整副本/目录还原方式；不宣称干净操作系统或另一机器已经验证。
- [x] 确认已配置 OPC UA Server 的端点、测试节点、数据类型、触发方式和预期值；不把凭据写入报告或提交。
- [x] 准备隔离的 DATA_ROOT、测试数据库、报表源和复制目标，以及 v1.0.2 标准版配置样本与安装包。较早版本按实际样本扩充，不无依据宣称全版本兼容。
- [x] 源码故障测试使用隔离数据与端口；本机产品安装按用户授权临时占用默认端口和旁路保留原 ProgramData，结束后还原。

完成条件：测试对象、依赖、数据与预期明确，后续结果可重复。

### P1：实现标准版可安装与首页重新配置

- [x] 检索安装、初始化、Launcher 启动、数据库选择、配置导入和所有共享配置调用方，确定一次升级所需的最小改动。
- [x] 移除“发现标准版即拒绝”的规则；保留其他安装错误处理。
- [x] 设计并实现最小的待配置状态，能够区别标准版升级、新装和已配置新版覆盖安装；重启及重复运行安装程序后语义一致。
- [x] 兼容旧 launcher 配置中缺失的新字段，同时保留服务端口及有效的原用户设置；不直接拿新默认文件覆盖整份旧文件。
- [x] 管理首页显示数据库待配置提示和入口，页面正常可打开；配置成功应用后取消提示，重启后保持结果。
- [x] 配置未完成时明确反馈业务不可用原因，阻止自动采集和数据库操作误用默认连接；Report Copy 等不依赖数据库的功能仍可正常使用。
- [x] 旧凭据内容无效或旧数据库离线时，仍可完成标准版升级并进入重新配置；不让旧连接测试成为安装前置条件。
- [x] 重新配置失败时保留待配置状态，可修改后重试；新版已有配置的安装失败不能清空其原选择和凭据。
- [x] 验证安装保留和手动导入两条路径下的非数据库业务配置，保存并重启后仍有效。
- [x] 更新对应 `*_check.py`，替换当前要求拒绝标准版的断言；新增状态流转及重复升级回归检查，测试调用真实实现。
- [x] 新文案进入公共 `zh.js`，沿用公共样式与现有配置 UI，更新静态资源版本；运行 i18n 检查。

完成条件：标准版安装成功；首页引导重新配置；配置前不误采，配置后四个模块按其依赖正常使用；新版覆盖安装不重置配置。

### P2：真实数据库与源码业务联调

- [ ] 用 `start.bat` 启动，确认 Launcher 8090 和四个服务 8091–8094 的实际页面、状态、启动/停止/重启与会话跳转。
- [x] 内置 MariaDB：初始化、三服务实际连接目标、账号权限、断开及恢复、配置重载。
- [x] 外部 MySQL/MariaDB：新配置、连接测试、正式应用、错误密码、库不存在和权限不足；测试成功不能被误显示为已应用。
- [x] 运行现有真实数据库检查：建表、补列、采集写入、历史查询、备份恢复及权限边界。
- [x] 内置/外部及两个外部库之间切换：暂停采集、处理待写数据、实际目标一致、恢复原运行状态；故障回退、原停止服务保持停止。
- [x] 验证已有队列/未完成任务阻止切换时提示准确，数据不被清空或写往错误目标；切换不迁移历史。
- [x] 新配置重新连接原外部库，查询已存在的旧业务表及历史记录。
- [x] 配置文件、页面/API 回填及错误输出不暴露密码；覆盖已暂存改动中的 PIN 和数据库入口行为。

完成条件：内置及产品支持的外部目标都用真实数据库通过；模拟和 SKIP 单独标注。

### P3：已配置 OPC UA Server 的端到端验收

- [x] 连接、节点浏览、选点、配置校验/保存/重载，覆盖实际使用的数据类型。
- [x] 时间间隔采集与实际配置使用的触发模式；比较服务端值、采集时间、入库记录和查询结果，核对数量、精度及时间范围。
- [x] 实际使用的批次、字典字段、并行采集及反馈配置分别验收；未部署的能力使用仓库现有离线检查并标明范围。
- [x] 停止/重新启动采集，断开/恢复 OPC UA Server；检查重连、错误反馈、积压处理及恢复后的数据。
- [x] 查询设置：保存、刷新和进程重启；查询条件、时间边界、批次筛选、分页、空结果和异常提示；页面无独立查询导出入口，SQL/CSV 导出按 DB Admin 验证。
- [x] 对查询回写及采集反馈，只在明确的测试节点上执行并读取验证；普通读取节点不当作写入节点。节点不可写则列为未覆盖项，不能记通过。
- [x] 稳定采集至少连续 60 分钟，记录应有/实有数量、重连与异常；按既定批量/触发语义解释差异，退出前确认待写数据处理结果。

完成条件：同一批测试数据能从 OPC UA 经采集入库，再从实际查询页面查到，必要的测试节点反馈可核对。

### P4：DB Admin 与 Report Copy 完整业务测试

- [x] DB Admin：配置输出目录、列库/表、整库及表备份、CSV 导出、任务进度与错误信息。
- [x] 将备份恢复到隔离测试库；比较表结构、记录数量和代表性值，再由查询服务读取。CSV 导入同样只在隔离库验证。
- [ ] 备份列表、下载、复制、导入文件选择、现有确认流程及取消功能按页面实际支持情况逐项检查；删除只针对本次测试文件。
- [x] Report Copy：旧目录/选项保留，源目录选择、PDF 筛选、子目录和文件选择、目标目录、复制进度及完成结果（本轮介质为白名单固定盘）。
- [x] 同名文件的默认跳过及主动覆盖分别测试；比较源/目标文件数量、大小和 SHA-256，不能只看任务显示成功。
- [ ] 源文件不存在、目录无权限、目标不可用、复制中目标断开等实际错误有明确结果，可重试且不留下看似成功的不完整目标文件。
- [ ] U 盘枚举及实际复制使用真实可移动介质验收；本地目录替代只能算该路径验证，不能算 U 盘通过。
- [x] 补充最小可运行自检覆盖本次修复和缺少回归检查的核心复制逻辑，不另建测试框架。

完成条件：备份确实可恢复，导出/复制文件内容一致，配置重启后保留。

### P5：候选产物与 Windows 安装生命周期

- [x] 将上述修复和原有暂存改动整理为可追踪提交，按一行中文 `<类型>: <摘要>` 提交；重新跑统一自检及受影响真实联调。
- [x] 确定正式版本号和显示名称，不沿用旧 `1.0.2` 冒充新版本；同步构建入口、安装器及相关有效发布说明。
- [x] 经 `build.bat source` 和 `build.bat installer` 构建，保留编译版 Launcher smoke 验证；记录退出码、文件清单、版本和 SHA-256。
- [ ] 检查随包依赖、数据库/客户端版本、许可证及已有源码交付材料；安装过程在断网状态验证。

安装矩阵中每一项均需实际安装，并在安装后的产物上执行采集→入库→查询、备份恢复与 Report Copy 核心闭环：

| 场景 | 验收重点 | 本轮真实进度 |
| --- | --- | --- |
| 本机空产品目录：服务模式 | 内置库、四服务及业务闭环；离线/开机恢复另列 | V1 已实际新装及闭环；V6 未重新覆盖空目录分支，不称干净系统 |
| 本机空产品目录：手动模式 | start.bat、所需提权、关闭后重启、数据库可用 | 准备脚本被自动审批拒绝，未执行；现有数据的手动模式见互换项 |
| v1.0.2 标准版覆盖升级 | 旧库离线也可安装、首页重新配置、其他配置与历史保留 | V4 完整闭环通过；V6 在还原原数据后实际升级/待配置及哈希核对通过 |
| 新版覆盖安装：内置库 | 原库、账号、配置、历史和报表保留 | V5 覆盖及完整闭环通过；两种凭据与配置哈希一致 |
| 新版覆盖安装：外部库 | 原选择保留，不依赖内置库启动 | V4 覆盖及闭环通过；V5 外部启动和切内置缺陷复验通过 |
| 服务与手动模式互换 | 旧服务移除，无重复端口，配置保留 | V5 服务→手动、两次 start/stop 和闭环通过；V6 保留数据重装服务及闭环通过 |
| 系统重启 | 启动顺序、自动采集、配置与数据持久化 | 未执行，等待可中断本机的窗口；进程重启不替代此项 |
| 安装失败和重试 | 端口占用/初始化错误定位、原数据保留、重试 | V2 真实 3307 占用返回 7、保留配置、重试 0；初始化中断仅在真实数据库自检验证 |
| 默认卸载后重装 | 服务移除，数据保留，重装恢复 | V5 卸载→V6 重装服务通过；配置/凭据哈希一致，12 条旧样本逐行相同，19 行完整闭环通过 |
| 恢复备份 | 新配置、真实恢复并可查询，不复制机器绑定凭据冒充迁移 | 本机隔离库 SQL/CSV 恢复及查询通过；用户指定本机，未测试另一操作系统 |

- [ ] 有效配置 JSON 损坏等错误继续报告准确原因；“不再拦标准版”不能等同于忽略全部安装错误。
- [ ] 卸载清空数据的分支仅在一次性快照环境按界面确认验证，不能删除开发或客户数据。
- [ ] 记录各项操作系统、安装模式、数据库模式、产物哈希、步骤、预期、实际及证据。

完成条件：实际发布包完成安装和业务闭环；干净机器、升级及恢复均无阻塞问题。

### P6：合并 main、正式出包与发布回退

- [ ] 汇总验收结果，逐项区分通过/失败/未执行；未通过的发布必测项修复后再进入合并。
- [ ] 刷新 main 与远端状态，确认 main 工作树和当前 worktree 内容，完成完整 diff 审阅；合入当前版本的全部预期改动。
- [ ] 发生冲突时按最终行为解决，并重跑受影响检查及统一自检；不以合并成功代替业务验收。
- [ ] 合并到 main，保留可追溯的原分支和发布前 main 提交。
- [ ] 从最终 main 提交重新构建正式产物并执行产物复验；若代码、依赖或构建输入改变，重跑受影响安装/业务验收。
- [ ] 最终版本绑定 main commit、tag、构建输入及每个发布文件 SHA-256；实际分发的文件必须是验收对应的产物。
- [ ] 整理发布说明：升级后需重新配置数据库、历史库不会自动迁移、安装和启动方式、已验证环境及未覆盖项。
- [ ] 准备回退路径：保存升级前程序、配置和业务备份；确认可恢复到旧版本，升级后的新数据不能简单靠回退代码恢复。
- [ ] 按仓库现有方式完成标签、推送及正式发布，不引入新的发布平台或流程；目标远端、版本和发布位置不明确时先列出具体候选。

完成条件：main、标签、正式产物和验收证据对应一致，升级及回退说明可执行。

## 4. 执行入口与结果记录

在当前 worktree 根目录使用显式项目解释器：

```powershell
& .\.venv\Scripts\python.exe selfcheck.py

$env:PYTHONPATH = (Resolve-Path .\_Prj\SD_SMA_COMMON).Path
& .\.venv\Scripts\python.exe -m sd_sma_common.web_i18n_check

# 下列目录替换为已准备的数据库发行包解压目录，不能省略实测参数。
& .\.venv\Scripts\python.exe _Launcher\managed_database_check.py --mariadb-home <MariaDB目录>
& .\.venv\Scripts\python.exe _Prj\SD_SMA_DB_ADMIN\managed_mariadb_check.py --mariadb-home <MariaDB目录>
& .\.venv\Scripts\python.exe _Prj\SD_SMA_DB_ADMIN\managed_mariadb_check.py --mysql-home <MySQL目录>
& .\.venv\Scripts\python.exe _Launcher\database_live_check.py --mariadb-home <MariaDB目录> --mysql-home <MySQL目录>

.\start.bat
.\build.bat source
.\build.bat installer
```

以上为执行入口模板，启动与构建分别执行；实际测试需绑定隔离环境和正确配置。每项记录：用例、代码提交/产物哈希、环境、步骤或命令、预期、实际、证据和遗留。Python 变更交付必须贴出实际 `selfcheck: x/y passed`，并另外列明真实数据库、OPC UA、UI 与安装验收结果；任一 SKIP 不当作该项通过。

## 5. 本轮交付与边界

- 初始计划阶段仅做静态检查；实际执行进度以第 6 节为准。尚未合并 main 或正式发布。
- 不实现旧数据库凭据兼容/解密或自动历史库搬迁；不据归档规划实现 Part 11，不加入同机多套安装或数据库内核升级能力。
- 待执行时确认测试虚拟机/测试机可用性、OPC UA 允许写入的测试节点及真实可移动介质；缺少条件必须记为未覆盖，不能以模拟结果代替。

## 6. 本轮执行记录（持续更新）

### 环境与基线

- 起点：variant/managed-mariadb / 2f4858a；main / dd602f0，main 工作树干净。14 个原有暂存文件完整保留，验收计划原为未跟踪文件；尚未刷新远端，未合并。
- 项目解释器：.venv/Scripts/python.exe，Python 3.12.13；Nuitka、zstandard、psutil、OPC UA 库和 pymysql 已安装。Inno Setup 6 位于用户 LocalAppData，WinSW、VC runtime 和 MariaDB 11.4.13 ZIP 存在。
- 普通 shell 管理员令牌 False；通过隐藏 RunAs 启动的 PowerShell 探针为 True，证据 _Build/release-acceptance/admin-token.txt。
- 用户已明确使用本机进行卸载/覆盖安装；不会将本机重装算作另一干净系统或新机器恢复验证。清空数据与机器重启尚未执行。
- 已配置 OPC UA 为本机端口 4840，进程来自相邻 Automation Studio 工程 Temp/Simulation 中的 ar000.exe；属于现有 B&R Runtime 仿真环境，不宣称真实物理 PLC。按用户指示使用现有配置和 PLC 自动更新逻辑，不直接写值/改变 PLC 程序。
- 首轮实际统一自检：selfcheck: 22/22 passed。无参数时 3 个脚本跳过真实数据库检查（managed_database_check、managed_mariadb_check、database_live_check），不计入业务实测通过。

### 当前修复与实测

- 已实现标准版升级配置合并和升级前 launcher/security 副本；原服务端口和非数据库设置保留。新增待配置启动阻断、首页提示/入口，失败重试和成功应用后恢复原启动意图的回归检查。
- 真实 MariaDB 独立临时实例：managed_database_check --mariadb-home 通过，涵盖初始化重试、原实例复用、DPAPI、账号和权限；管理员 ACL 被现有检查替换，安装服务/生产 ACL 仍待安装实测。
- 真实 MariaDB 与真实 MySQL 8.0 独立临时实例：managed_mariadb_check 两种参数运行均通过，涵盖实际建表/补列/索引、写入、更新、字典、查询、权限拒绝、错误凭据/缺库/不可达、备份 SHA-256 和恢复逐行核对。MariaDB 认证插件与 MySQL TLS 限制诊断也通过。
- 原始证据保留于 _Build/release-acceptance/{managed-provision,mariadb-live,mysql-live}.log；它们是本机真实数据库进程的结果，不含客户数据库迁移验证。
- 跨库切换 database_live_check 显式传入两套数据库路径后通过：四个真实服务、外部 root/专用账号、测试不应用、实际启动失败回退、采集中排空旧库再切换、停用 Query 保持停止、内外模式和两个外部库切换、进程重启保留选择、旧历史未迁移。脚本自建 OPC UA Server 仅作切换回归，不计为用户端点验收。证据 database-switch-live.log。
- 未完成：最终自检、已配置 OPC UA 连续 60 分钟与页面验收、Report Copy、安装矩阵、最终版本/产物、合并 main 与正式发布。

### 15:35 进度

- 当前统一自检实际结果 `selfcheck: 24/24 passed`，新增 standard_upgrade_check 与 report_copy_check；另执行 `-m sd_sma_common.web_i18n_check` 为 OK（330 个 key/引用）。无参数真实检查的 SKIP 仍单列，已显式补跑数据库检查不改变其性质。
- 本机原程序与 ProgramData 已在停止 SD_SMA_DB 后做完整副本，数据库随后恢复运行。副本位于 `_Build/release-acceptance/machine-before/{program,data}`，配置哈希与原服务配置一同保留；证据 machine-backup-result.txt。没有删除原数据。
- 候选版本号 1.1.0、名称 SD SMA Runtime；README 已标明候选而非正式发布。`build.bat source -OutputDir _Build/release-acceptance/source-candidate` 退出码 0；安装包正在构建，保留默认编译 smoke。
- 已配置端点使用现有 AA_full_function_test.json，仅将测试副本队列路径改为隔离绝对路径、通过 Launcher 注入测试数据库。15:25:42 开始持续采集，未修改 PLC 程序或手工写节点。产品配置中的 Recipe 组未被连接选用，且 enable 为关闭，不能算 Recipe 采集通过；Product 动态间隔点返回 0 时应用按既有规则回退 1 秒，单列记录而非隐去告警。
- 源码实际启动验证：首页和 Report Copy 可用、待配置时三个数据库服务无进程、错误密码应用失败保留待配置状态、改正确凭据后应用启动三个服务，实际目标一致。首次搭建隔离副本遗漏 runtime 代码导致服务启动失败，补齐验收副本后重跑通过；这不是安装产物实测。
- 真实查询页面已查到 data_product 值、批次和时间，分页到第 2 页；“昨天”为空结果。截图 source-query.jpg。管理页显示三服务实际相同测试库，外部密码未回填。
- DB Admin 实际服务 API：整库/单表 SQL、CSV 导出、校验 SHA-256 后恢复到隔离 configured_restore，8 张表结构一致，5 个不可变历史/字典表逐行一致；CSV 导出并导入到另一个隔离库 456 行，逐行比较相同。证据 db-admin-api.log / db-admin-api-evidence.json。后续仍需恢复库的实际查询页面及安装产物闭环。
- Report Copy 新增真实本地文件/API 自检覆盖中文路径、大于 1MB 文件、SHA-256、去重、扩展名过滤、递归开关、跳过/覆盖、目标发布失败保留原目标并清理临时文件。修复选择文件夹无视递归选项的问题。本机仅固定 C:，真实可移动介质尚缺，已通知用户；本地复制不算 U 盘通过。

### 15:55 进度

- 真实查询源值比对：对现有 B&R 端点只读批量读取 100 组时间、状态和 6 个 Float，100 组均在实际历史 API 中找到精确相同向量。证据 opcua-value-comparison.json / .log；不对节点手工写值。
- 真实分组条件 API 发现保存成功但写入已停用 View 层，条件随规整丢失。已在共享 ConfigManager 根因处改为 group 级读写，API 强制 group；新增真实 UnifiedConfigStore 落盘、重开、清空和分组隔离检查。现有页面使用整份配置 API，无需复制前端逻辑。
- 修复后真实 Query 服务重启保留分组页大小、批次绑定和查询条件；批次筛选、start=end 包含边界通过。使用现有 general_2 配置正常查询，应用写回的 SQL 含本次唯一截止时间，随后从原 B&R SQL 节点只读读回核对通过。证据 query-settings.log / query-settings-evidence.json。页面刷新后批次条件可回填并实际筛选，截图 source-query-batch.jpg。
- DB Admin 页面按钮实际创建单表备份，任务日志完成，输出到隔离目录。证据 source-admin-ui.txt。
- 第一个安装候选：SD_SMA_Setup_1.1.0.exe，132940322 字节，SHA-256 55D91ADBBBB0EED67081E10CCD50FF23BEE0F5F3B449C1C396FDAA6D97B2ED23，编译 smoke 为 [smoke] ok，安装返回 0。此包早于后续入口 JSON 与查询条件修复，不作为最终产物。
- 原安装默认卸载返回 0，两个产品服务移除，ProgramData 仍在；原数据整体旁路保存在 C:/ProgramData/SmartData/SD SMA.pre-release-20261106，另有停库副本。随后空产品数据目录的本机服务模式安装通过（不是干净操作系统），SD_SMA/SD_SMA_DB 都为 Auto/Running；secrets ACL 仅 SYSTEM/Administrators，证据 install-fresh-service-result.json。
- 第一个安装候选的真实业务闭环：通过 Launcher 实际导入现有 time_interval_test.json 并重启 Collector；现有端点 F1 元数据为 Float、可读写，应用按原 10 秒配置采集并入库 2 行，无错误/积压。停止采集后，查询有数据→整库备份→清空本次专用测试表→实际恢复→查询逐行等于原结果。Report Copy 实际 API 做目录/扩展名过滤、跳过/覆盖与 SHA-256 一致；只覆盖固定 C:。证据 fresh-installed.log、installed-business.log、installed-business-evidence.json。
- JSON 非对象入口检查最初被测试机上的外来服务错误掩盖；卸载后统一自检曾为 23/24。已用 []/42/null 实际复现并修正为原文顶层对象校验；最终本轮统一自检恢复 `selfcheck: 24/24 passed`。未把失败轮计为通过。
- 从 main/dd602f0 使用其正常 build.bat installer 重建标准版基线。第一轮 smoke 因本机刚安装的 8090 服务占用而失败；停止该服务后正常重建通过（保留 smoke）。基线包 62390598 字节，SHA-256 6D90CBA61D866108A8CE4670E94D9FF8C6F027E3306A5B16C031C8FDB605401D，证据 build-baseline-standard-retry.log。只产生 _Build 文件，未改 main 源码。
- 第二个候选正在从修复后的源码完整重建；其安装及升级矩阵仍待执行。连续采集仍在运行，未满 60 分钟不勾选。

### 16:55 进度与当前恢复点

- 用户已指定本机测试：本轮用清理产品目录后的本机新装、覆盖、卸载重装；不把它称作干净操作系统或跨机器验证。
- 实际标准版 1.0.2（main/dd602f0 构建）通过 start.bat 手动启动四服务，真实查询原外部历史，实际导入四服务现有配置，现有 OPC UA 时间间隔采集写入 2 行。随后启用原有自动采集策略，设置非默认 DB Admin 输出和 Report Copy 选项，备份原外部业务库，再把测试旧凭据改成不可达地址和无效保护内容。
- 第 2 个候选标准升级：占用 3307 后返回 7、原配置保留；释放端口重试安装返回 0，首页实际提示重新配置、三数据库服务无进程、Report Copy 运行。保留的普通 PIN 可解锁，数据库配置入口可用，旧凭据不回填；错误密码应用失败仍待配置，显式新配置连接原外部库后旧历史逐行相同。截图 upgrade-pending-home.jpg，证据 install-standard-upgrade-result.json / upgrade-api.log。
- 上轮首次应用后 auto_start_enabled=true 却停在 idle，已实际复现。改为首次配置沿用启动策略并等待统一验证放行；常规切换仍恢复原采集运行态。扩充 database_live_check，真实数据库/四服务路径通过首次待配置→应用→自动采集，并继续通过原外部/内置切换、故障回退等全部实测。证据 database-switch-live-v3.log。其 OPC UA 是检查脚本自己的 Server，仅计该回归。
- 正常停止时丢掉 storage_processor 引用，导致停止后的指标和残留内存任务检查不可用。已将引用保留移到共同 finally，新增真实 CollectorHost/Storage 保留失败 SQLite 内存行的检查（仅替换运行时/OPC 边界）；不计作 PLC 实测。最终本轮统一自检仍为 `selfcheck: 24/24 passed`。
- 现有 B&R 端点 AA_full_function_test 连续运行观测 3606.3 秒；各运行采样 OPC UA/数据库均连通，无写入失败、死信或观测到的重连。停止后直接只读查询真实 outbox SQLite：4866 条全部 completed，其他状态为 0。原停止后指标接口因旧引用问题不能提供计数，首个收尾脚本失败未算通过，改由实际持久队列与 SQL 复核。
- 最终 SQL 备份已实际恢复到持久隔离 MariaDB（本轮自建，端口 65388，非客户服务），所有表数量与最终源码采集结果一致。队列按组与真实业务行核对：Product 3670、Alarm 514、Audit 355、BatchInfo 253；Batch 74 次提交 = 38 次插入 + 36 次结批更新。合计应写 4866、实际插入/更新 4866，字典表 2/12 行另计。证据 sixty-minute-evidence.json、sixty-minute-count-accounting.json、sixty-minute-direct-queue.log、persistent-final-restore.log。Recipe 未连接选用，不能记为其采集通过；未主动断开 Server 的重连测试当时未覆盖。
- 源码 Report Copy 实际服务：真实 Windows 拒绝 Program Files 写入，失败后改合法目录重试成功；关闭递归只复制选中文件夹直接文件；源路径不存在返回 exists=false 并供页面提示；设置经进程重启保持。证据 report-errors-evidence.json，不是 U 盘/容量/拔盘实测。
- 第 4 个候选已完整构建并通过编译 smoke：SD_SMA_Setup_1.1.0.exe，SHA-256 `6E33BBA127088EF6AE3E7A932DC827B57AEC631B678E32496406F79DF4451BCF`。对应当前源码（69f24cf 之后的自动启动/正常停止修复，待整理第二个提交）。source-candidate-v4.zip 已走正常 source -Zip 构建。
- 第 4 个候选已实际从 1.0.2.0 升至 1.1.0.0，安装退出 0。待配置、无旧连接回退、普通 PIN、错误密码重试、显式历史库连接及原历史行核对通过；自动策略实际运行并写 >=2 行，然后正常停止。证据 install-upgrade-v4-result.json / upgrade-api-v4.log。
- 非数据库配置保留：除 launcher_config.json 的新增字段外，实际其他配置文件哈希全同；PIN salt/hash 保留。证据 upgrade-config-preservation.json。
- 受控关闭本轮自建外部 MariaDB 后，实际出现待写内存行；切到内置库被 quiesce 拒绝，旧 binding 未变。旧库仍离线时恢复失败导致 Collector 保持暂停并停 Query/Admin（实际 rollback.ok=false，如实记录）；重启原服务实例、重新应用原档案、手动启动已停服务后恢复，队列排空，查询有故障期间采集的 8 行。证据 database-outage-before-recovery.json / database-outage-recovered.json。未把离线期间恢复失败记通过。
- 自动审批拒绝读取安装环境的内部 web.token 以查询停止后内部指标，原因仅返回 blocked by policy。未绕过；安装后停止指标的这一直接核验未覆盖，使用公开 API/真实数据及对应自检继续验证。配置/凭据内容未写入提交。
- 当前原数据仍在 C:/ProgramData/SmartData/SD SMA.pre-release-20261106，另有 machine-before 停库副本；首次新装测试数据在 SD SMA.acceptance-fresh-20261106。当前 ProgramData 是本轮专用标准升级样本，不是原数据。发布前需还原原数据目录并验证最终安装；不要删除这些副本。
- 当前工作：第 4 个候选服务模式运行，连接本轮持久隔离外部 MariaDB，Collector 采用现有 time_interval_test；原 60 分钟源码进程及临时数据库已退出，自建持久外部数据库用于后续安装矩阵。后续仍需新版外部/内置覆盖、模式互换、卸载重装、实际 Report Copy 容量/中断、OPC UA 停服重连，以及用户配合的 U 盘、断网/机器重启等未覆盖项。
- origin 已 fetch，origin/main 为 6a79cea，本地 main/dd602f0 领先其 4 个提交，main 仍未修改/合并。没有标签、推送或正式发布。

### 17:25 故障注入与恢复

- 代码已整理为 69f24cf、f377ef8 两个中文提交；V4 的运行时代码与 f377ef8 一致，尚未合并 main。
- 首轮 OPC UA 强停后错误地直接运行 AR000.exe，端点短暂提供空时间戳，导致本轮专用测试库 datetime 写入失败、队列反复重试。该轮自动恢复失败，不记通过。随后通过原有 ARsim Startup 管理器恢复至 Run；只读核对 TimeSt 时间与 DataGen 数值已连续变化，没有修改 PLC 程序。
- 为保留本轮错误启动样本，只在端口 65388 的专用测试表临时将 ts 改为 VARCHAR 排空队列，将 27 条 ts='' 样本完整复制到 acceptance_invalid_runtime_start_samples 后从原表移出，并恢复原表 DATETIME。全部样本保留；此人工恢复不能称为产品自动恢复通过。证据 runtime-start-sample-preservation.json。
- 重新使用原有 ARsim Startup 的 Shut Down → Restart 正常入口实测：Collector 实际观测到断开，自动重连并新增两条数据库提交，没有新增写入失败，队列/重试/死信/在途均为 0。该轮才计正常重启恢复通过；证据 opcua-supported-{before,disconnected,recovery}.json / opcua-supported-recovery.log。原 B&R Runtime 已恢复运行，原工程源码未改。
- Report Copy 容量首次测试夹具误用 Python truncate，在 Windows 写入了约 35GB 零数据；尚未触发产品复制即被终止，专用文件已删除且空间恢复，不计通过。改用 NTFS sparse + SetFilePointerEx/SetEndOfFile 后，真实文件逻辑大小 287200698368、实际分配 65536 字节，超过 C: 实际可用空间 286126956544；产品任务明确失败“U盘剩余空间不足”，目标未建立，夹具已清理、原配置已恢复。证据 report-capacity-evidence.json / report-capacity.log；这不是 U 盘实测。
- 当前继续执行 V4 安装产物每轮业务闭环和新版覆盖/模式切换/卸载重装矩阵。原客户目录及停库副本保持原样，结束前仍需还原原目录并安装复验。

### 17:30 安装覆盖与追加检查

- V4 标准升级后的安装产物完整闭环通过：现有 OPC UA 新增至少 2 行；Query 查询→整库 SQL 备份→只清空本轮专用采集表→恢复→Query 的 116 行数量及返回值完全相同；Report Copy 中文文件夹、PDF 筛选、递归、跳过/覆盖及 SHA-256 通过。证据 v4-upgrade-business.{log,json}，介质仍为固定 C:。
- V4 外部模式再次覆盖安装返回 0，安装前后全部配置文件及 launcher_security.json 哈希相同；内置 SD_SMA_DB 为 Stopped，外部库正常，不要求重新配置。随后同样完整业务闭环通过，恢复前后 119 行相同。证据 install-external-overlay-result.json、external-overlay-{before,after}-config-hashes.json、v4-external-overlay-business.{log,json}。
- DB Admin 实际取消 128MiB 专用表的备份任务，状态 cancelled，未产生完整 manifest；另一个小表 SQL 备份可在列表看到，实际下载 SHA-256 与 manifest 相同，确认流程仅删除本轮 SQL+manifest。向固定 C: 复制被可移动根白名单拒绝，重跑记录为正确拒绝；实际 USB 备份复制没有条件，不算通过。证据 admin-extra-evidence.json / admin-extra-retry.log。
- Report Copy 实际复制 8GiB NTFS 稀疏源，在观察到 2MiB 临时写入后通过 Launcher 停止该服务；原完整目标内容保留，进程退出留下 44MiB、明确以 .tmp 结尾的文件。重新启动服务并重试同一源文件成功，完整 SHA-256 相同；试验后清理了专用大文件及临时文件并恢复原配置。该轮验证进程中断，不代表拔 U 盘；突然进程退出留下临时文件是已知边界。证据 report-interrupt-evidence.json / report-interrupt.log。
- 新发现：外部模式覆盖安装将 SD_SMA_DB 停止后，再切内置模式被预检 unavailable/2003 拒绝；尚未应用、原 external binding 保留。根因是预检先于原有 managed_start 的服务启动。已在共享 DatabaseController._preflight 中复用现有 start_installed_service/wait_ready，测试或应用内置配置时先启动已安装服务，不初始化或改 binding；增加顺序与不应用绑定的自检。
- V5 统一自检已为 `selfcheck: 24/24 passed`；第一次运行输出环境 GBK 还掩盖了新增夹具漏 engine 的错误，补齐真实凭据字段、使用 PYTHONIOENCODING=utf-8 后完整重跑通过。真实 MariaDB/MySQL database_live_check 也已全通过（database-switch-live-v5.log）；V5 正在经正常 build.bat installer 构建，仍需安装实测此修复，不以离线检查代替。
- V5 安装包正常构建退出 0，编译 smoke 为 `[smoke] ok`；132942592 字节，SHA-256 `82C3BD2E6646FAC6E699FEDC5D26636F4C613909CA025F4DFAF99BF8E4CA2EE1`。它包含停库切回内置修复，尚未包含随后补充的 opcua 许可证材料。
- 随包依赖检查：Python 运行时自带 LICENSE.txt，MariaDB 有 COPYING/CREDITS/THIRDPARTY，WinSW 构建源和安装随包均有 WinSW-LICENSE.txt；31 个 Python 分发中 30 个自带许可证/notice。opcua 0.98.13 的 wheel 未带 COPYING，已从对应上游 tag 原样取回 LGPL 文本，并附 SPDX 的 GPL v3 正文、来源 README.txt；portable builder 统一复制 `_Launcher/licenses/`，安装器复用此源头。具体版本和既有 license 路径记录 candidate-v5-dependencies.json；这只是分发材料清点，不宣称独立法律审计。
- V5 已实际安装到外部模式（安装退出 0，内置服务确为 Stopped）；随后通过产品测试接口选择 managed，内置服务实际自动启动、测试成功、原 external binding 不变；正式应用后三个不同账号都连接真实 3307。采集/查询/备份清空恢复/Report Copy 完整闭环通过，恢复前后 3 行相同。证据 v5-managed-switch.{log,json}、v5-managed-switch-business.{log,json}。停服切换缺陷现已由安装产物实测确认修复。

### 17:47 安装生命周期进度

- V5 内置模式覆盖安装退出 0，SD_SMA 与 SD_SMA_DB 都为 Auto/Running；全部配置、launcher_security.json 与 managed_database.dpapi 哈希相同。随后安装产物完整业务闭环通过，恢复前后 6 行相同。证据 install-managed-overlay-v5-result.json、managed-overlay-{before,after}-config-hashes.json、v5-managed-overlay-business.{log,json}。
- V5 服务→手动模式安装退出 0，SD_SMA 服务被移除，数据库服务仍正常；配置与两种凭据文件哈希相同。通过安装目录 start.bat 实际启动，8090–8094 每端口只有一个监听；完整业务闭环通过（9 行恢复一致）。经官方 stop.bat 关闭并证实五端口全部释放，再次通过 start.bat 启动，第二轮完整闭环也通过（12 行恢复一致）。证据 install-manual-convert-v5-result.json、manual-convert-{before,after}-config-hashes.json、manual-v5-{ports,first-stop-result,second-stop-result}.json、v5-manual-{first,second}-business.{log,json}。
- 默认卸载 V5 退出 0，产品两服务及 Launcher 程序被移除；数据库目录仍在、全部配置与两种凭据哈希相同。重装恢复仍待 V6 完成构建后验证；卸载本身通过不算整个重装场景通过。证据 default-reinstall-uninstall-result.json 及对应前后哈希；卸载前实际 Query 的 12 条原历史样本已保存。
- V6 source 已通过正常 build.bat source -Zip 构建，含新增许可证材料，ZIP SHA-256 `F9D8160BCF6536DD1DB8F446B3AC3711036B707D7C50E44CC0922C82F2CD02E3`。源码提交 58c2cef；Installer V6 仍在正常构建，保留编译 smoke。
- 最新统一自检再次为 `selfcheck: 24/24 passed`，证据 selfcheck-final-candidate.log。真实检查无参的 SKIP 仍不作为实测；真实 MariaDB/MySQL 与已配置 B&R 结果分别在先前显式实测证据中。
- 真实 USB、系统重启/断网窗口已向用户再次说明所需本机条件，当前仍只有固定 C:；没有将固定盘复制、进程重启或在线安装当作这些实测通过。尚未合并 main、打 tag 或正式发布。

### 18:08 V6 复验与原数据还原

- V6 正常 installer 构建退出 0，编译 smoke 为 `[smoke] ok`，132954835 字节，SHA-256 `44A8E3D0DA3D0D9CD989C51398750FE4336A61963575BAB99C01250DCB30DD59`；包含 58c2cef 的代码与许可证材料，是当前候选，尚非 main 正式包。
- 默认保留数据后重装 V6 服务模式退出 0，两服务 Auto/Running；全部配置、launcher_security.json 与 managed_database.dpapi 哈希等于卸载前，12 条原历史 ID/值逐行相同。新增采集后 19 行完成 SQL 备份→清空本轮专用表→恢复→Query 比较，Report Copy 核心闭环通过。证据 install-default-reinstall-v6-result.json、default-reinstall-v6-config-hashes.json、default-reinstall-history-retained.json、v6-default-reinstall-business.{log,json}。首次历史核对脚本因未显式 UTF-8 失败，修正测试脚本后重跑，未计失败轮为通过。
- 实际 V6 Query 页面在专用样本配置中选取真实 time_interval 分组和列、保存后查询今天的实际记录并翻到第 2 页；证据 installed-v6-query.jpg / installed-v6-query-page2.txt。Report Copy 页面实际选择本轮新建 PDF、确认复制到白名单固定 C:，界面 done/100%/成功 1，文件 SHA-256 相同；证据 installed-v6-report.jpg / installed-v6-report-ui-hash.json。UI 与 API 的固定盘结果均不计 USB。
- 自动审批拒绝“卸载并旁路保留当前验收数据以准备空目录手动安装”脚本的启动，仅返回 blocked by policy；该脚本未执行，不通过其他入口重试同一准备动作，空目录手动安装未覆盖。
- 另按明确源/目标、停服务和端口检查执行无删除的原数据还原：原目录已从 SD SMA.pre-release-20261106 移回 C:/ProgramData/SmartData/SD SMA，本轮最终测试数据完整保留为 SD SMA.acceptance-final-test-20261106；machine-before 停库副本也仍保留。V6 覆盖安装退出 0，除 launcher_config.json 新升级字段外，全部原配置及两种凭据哈希相同。
- 原数据还原后的真实首页已核对：显示“请重新配置数据库”，三个数据库服务 PID 为空并提示待配置，Report Copy running；没有代替用户选新数据库。证据 original-data-restored-v6.json、install-original-restored-v6-result.json。MySQL80 保持 Running。
- 仅关闭本轮自建外部 MariaDB 65388，数据目录与 SQL 证据保留，未改客户 MySQL80 或原 B&R Runtime。证据 owned-external-stopped.json。
- 当前补充测试在新的独立目录 configured-switch 中进行，使用现有 4840/AA_full_function_test 与真实独立 MariaDB/MySQL/托管库，只有队列路径改变；用于补足用户端点采集中切库和托管库重试，尚未结束不计通过。当前原安装不重新配置、不搬移。

### 18:22 已配置端点切换、反馈与当前发布门槛

- 独立源码补测第一轮误将代码目录 runtime 一并排除，Collector 报 ModuleNotFoundError，首次应用回退且未采集；该轮是测试副本准备失败，不计通过。补齐代码并换到 configured-switch-v2 后重跑，未复用或清空失败副本。
- 使用原 4840 B&R Runtime、原 AA_full_function_test（仅队列路径隔离），实际采集中观察到待写记录后，从外部 MariaDB→外部 MySQL→托管 MariaDB 依次应用成功；每次旧库排空、三服务实际目标连通、Collector 保持 running 并在新目标产生可查询的 Product 数据。原两个外部库仍各有 7/6 条 Product 历史，没有搬迁。托管库受控 SQL SHUTDOWN 后真实出现写失败和积压，原库重启后自动重试恢复；正常停止后 254 条 outbox 全部 completed。证据 configured-switch-v2.log / configured-switch-evidence.json，使用真实数据库进程和既有 B&R 端点，不是 Python 自建 Server。
- 原 AA 配置实际启用并行组 Data_Alarm/Data_Audit；该轮真实已完成队列按组为 Alarm 107、Audit 103、Product 39、BatchInfo 4、Batch 1。结合先前 60 分钟的批次插入/结束更新和字典数据，计入这些已部署配置的验收；Recipe 未连接选用仍不计其通过。
- 采集反馈追加故障测试：只撤销独立托管库采集账号的 INSERT/UPDATE（未手工写 OPC UA），应用反馈 2 可从配置的 ProductInsertStatus 节点读到。恢复 GRANT 后既有连接仍报 1142，自动恢复到 0 的断言失败；按现有 max_attempts=5，48 条进入持久死信，全部保留。该自动恢复轮不算通过，权限变化后的旧会话恢复不能保证。
- 随后停止该独立源码进程、确认原权限已恢复，使用现有 PersistentQueueStore.replay_dead_letters 显式重放这 48 个 ID，再启动新的服务连接和采集。从同一原 OPC UA 节点实际读到 2→0；48 条原 payload 的 SHA-256 全同，全部完成，最终 outbox 333 条全 completed。证据 configured-feedback.log（失败）、configured-feedback-recovery.log / configured-feedback-recovery-evidence.json（人工恢复）；这是明确的人工重放路径，不冒充自动恢复。所有独立进程正常停止，原安装/数据/账号未动。
- UserBridge/跨服务会话：站内页面直接访问、Launcher 普通 PIN 及后台 PIN 行为已验证；现有 SessionBridge 的 FakePlc 自检属于离线检查，未登录/注销 PLC 用户执行 --live，不能算启用 UserBridge 的会话跳转实测，也不触碰 Part 11 暂缓功能。
- 尚未完成的计划验收：真实 USB 枚举/复制/拔盘和 DB Admin USB 复制；实际 Windows 重启及断网安装；V6 空数据目录服务/手动安装（早期 V1 新装及 V5 手动互换不能冒充最终包同场景）；卸载清空数据的界面分支；启用 UserBridge 的会话跳转。另有安装环境停止后内部指标的直接令牌核验被自动审批拒绝，已以公共 API、实际队列/数据库和自检提供替代证据，不新增“必须读取内部令牌”的放行要求。用户已指定本机，因此不将缺少另一机器作为隐含通过或伪造跨机器恢复。
- 当前 main 仍为 dd602f0，刷新后 origin/main 仍为 6a79cea；main 工作树干净。P6 尚未开始：不合并、不打标签、不推送正式发布，不把候选构建当作正式 main 产物。继续条件为补齐上述所需本机环境/维护窗口和被拒绝动作的可接受执行条件。

### 本轮改动定位与保留边界

- 安装升级与启动：`_Launcher/installer/Update-SD_SMA-LauncherConfig.ps1`、`Manage-SD_SMA-Database.ps1`、`Initialize-SD_SMA.ps1`、`SD_SMA.iss`；Launcher 的 `launcher_security.py`、`launcher_supervisor.py`、`launcher_database.py`、`sd_sma_launcher.py`、管理页面及公共 `zh.js`。既有 14 个暂存文件已随 69f24cf 完整纳入。
- 首次配置自动采集/正常停止：Collector 的 `web_config/collector_host.py`、`web_config/main.py`，对应 `database_switch_check.py`、`database_live_check.py`。
- 查询条件实际落盘：Query Web 的 `app/config_manager.py`、`app/main.py`、`app/models.py` 与 `query_conditions_check.py`；条件接口现在须带明确 group，页面原有整份配置调用继续工作。
- 报表复制：Report Copy 的 `app/main.py`、`report_copy_check.py`，修复选文件夹时递归设置及普通异常的临时文件清理。突然终止进程仍可能留明显的 `.tmp`；原完整目标不会被不完整文件取代，实测重试成功。
- 构建材料：`_Launcher/scripts/build_{portable,installer}_package.ps1`、`_Launcher/licenses/`、README；版本 1.1.0 是候选。所有试验脚本、日志、数据库、截图、哈希和副本均留在忽略的 `_Build/release-acceptance/`，不提交运行数据或密钥。
- 真实数据库权限变化后，旧连接未恢复的分支需重建连接并按既有接口重放死信；不承诺无限自动重试，也未增加自动清空/自动迁移逻辑。48 条故障样本已完整恢复，客户目录不受影响。
