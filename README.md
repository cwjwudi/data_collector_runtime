# SD SMA Runtime

独立运行时工程，仅包含统一 Launcher 及其管理的四个服务：

- SD SMA Collector
- SD SMA Query Web
- SD SMA DB Admin
- SD SMA Report Copy

另包含共享包 `SD_SMA_COMMON` 和 DB Admin 的完整数据库客户端工具源目录。

## v1.1.2（2026-12-04）

- 调整英语（`en`）全局日期时间格式为 `DD/MM/YYYY`，其余语言保持原地区格式（中/日/韩 `YYYY/MM/DD`，德/法/西/葡/俄/意 `DD/MM/YYYY`），并自动兼容旧运行态缓存文件。
- Query Web 筛选条件（Filter 下拉菜单）新增多语言支持：配置页「分组与列 → 查询条件」与「列显示名编辑」共享语言列并支持按绑定列自动预填，SpecializedQuery 与 Query 页随全局语言（手动 / OPC UA）实时切换。
- 修复升级安装时 Launcher `required_imports` 配置同步及控制台快捷编辑阻塞问题。
- 安装包继续采用分卷输出（单文件不超过 100 MB）：`SD_SMA_Setup_1.1.2.exe` 及配套 `SD_SMA_Setup_1.1.2-*.bin` 分卷文件（安装时保持在同一目录下运行 `.exe` 即可）。

## v1.1.1（2026-12-03）

- 新增集中化 OPC UA 配置与连接管理，Launcher 管理台统一维护连接端点并打通采集与查询服务引用。
- 新增多语言支持、全局日期格式、Launcher OPC UA 语言节点控制及 Query Web 多语言列配置联动。
- 全面迁移至 `asyncua` 并移除旧版 `opcua` 依赖，优化 Nuitka 打包参数。
- 统一管理中心配置与可迁移加密，支持按需整包导入。
- 安装包启用分卷输出（单文件不超过 100 MB）：`SD_SMA_Setup_1.1.1.exe` 及配套 `SD_SMA_Setup_1.1.1-*.bin` 分卷文件（安装时保持在同一目录下运行 `.exe` 即可）。

## v1.1.0（2026-11-09）

- 内置 MariaDB 与外部 MySQL/MariaDB 统一配置、测试和切换。
- 标准版覆盖升级允许安装；首页要求重新配置数据库，配置完成前不启动依赖数据库的服务。
- 升级不验证或迁移旧数据库凭据，其他业务配置和历史数据保留。可重新连接原外部库；选择内置库不会搬迁历史。
- 已配置新版覆盖安装保留数据库选择和凭据；卸载默认保留 ProgramData 数据。
- 安装时可选择注册为 Windows 服务或手动启动。
- 修复 Report Copy 选择文件夹时未遵守“包含子目录”选项，以及复制失败遗留临时文件的问题。
- 修复查询条件 API 保存到已停用 View 层后丢失的问题；该接口现在必须指定 group，按分组保存并在重启后保留。
- 首次应用数据库后恢复已保存的自动采集策略；正常停止采集保留存储状态与待写任务检查。
- Windows 安装将程序文件和运行数据分开。升级旧安装路径时迁移原有数据和配置。

Windows 安装包 `SD_SMA_Setup_1.1.0.exe` 随包提供 MariaDB，构建后位于 `_Build/SD_SMA_Installer_Package/`。逐项实测结果及未覆盖项见 `_Prj/SD_SMA_DB_ADMIN/docs/main_release_acceptance_plan.md`。

## 运行

开发机首次运行可直接执行：

```bat
start.bat
```

Launcher 管理中心使用 `http://127.0.0.1:8090/`，四个服务使用 8091–8094 端口。

## 构建

```bat
build.bat source
build.bat installer
```

构建结果写入 `_Build`。源码仓库中的配置均为脱敏模板，不包含现场密码、密钥、日志、备份或服务状态。
