---
name: assemble-feature
description: 从 featlib 模板库把指定功能装配进目标 AS 工程（先演练再写盘）。
---

# 从模板加入功能

## 何时用

用户说「加入用户管理 / IMA / 温度控制 / CSV 采集」或「把 xxx 功能装进工程」时使用。

## 前提

功能库根目录默认为项目内 `featlib/`，可用环境变量 `FEATLIB_ROOT` 指定。找不到时询问用户库位置，不要自行创建。

## 步骤

1. 读 `featlib/features/index.md`，确认功能 `id`。
2. 只读该功能的 `CARD.md`（不要通读 `files/`）。
3. 演练：

```powershell
python featlib/tools/assemble.py <id> <目标工程根目录>
```

4. 用户确认后加 `--apply`。写盘前工具会备份到 `_featlib_backup\<时间戳>\`。
5. 装配后跑：

```powershell
python featlib/tools/check.py <id>
```

6. 提醒人工：在 AS 里确认 `Cpu.sw` 任务挂接、`.vis` 页面引用、官方库版本。

## 禁止

- 不要手改 `Package.pkg` / `Cpu.sw` XML（交给 `assemble.py` / `aslib.py`）。
- 不要把 `files/` 整目录当参考源码搜索；契约以 `feature.json` 为准。
