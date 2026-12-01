---
name: extract-feature
description: 把参考 AS 项目收成 featlib 功能包（CARD + feature.json + files 闭包）。
---

# 把参考项目收进模板库

## 何时用

用户说「把这个例程收进 featlib」「从 CHM/参考工程提取功能」时使用。

## 前提

功能库根目录默认为项目内 `featlib/`，可用环境变量 `FEATLIB_ROOT` 指定。找不到时询问用户库位置，不要自行创建。

## 步骤

1. 明确功能 `id`（小写英文，如 `userstd`）、场景一句话、语言（ST/C）。
2. 若参考资料为 B&R CHM 帮助文件，且库中存在 CHM 引导脚本，优先使用：

```powershell
python featlib/tools/bootstrap_from_chm.py
```

3. 若从任意 AS 工程提取，调用扫描桩并补全闭包：

```powershell
python featlib/tools/scan.py <参考工程> --id <id>
```

4. 手写/生成 `CARD.md` + `feature.json`；`files/` 只留功能相关 Logical 包与必要 Visu，**排除**标准库与 Physical。
5. `python featlib/tools/check.py <id>` 通过后再更新 `features/index.md`。

## 闭包原则

- 自包含：原工程删了也能装配。
- 不进闭包：`AsIecCon` / `brsystem` / `astime` / `DataObj` / `OPERATOR` / `RUNTIME` 等官方库。
- Visu 只留功能专属 page / icon，不整包拷贝模板画面资源。
