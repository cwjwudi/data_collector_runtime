---
name: create-fb
description: 按贝加莱《标准化功能块 V4.15》规范设计并生成 B&R Automation Studio 功能块（控制包、全局接口结构体、C/ST 状态机与交互逻辑）。新建、改造或代码审查 B&R 功能块时必须使用。
---

# 贝加莱标准化功能块开发规范（AI 执行指令）

> 代码骨架见 [references/templates.md](references/templates.md)，生成代码前按需读取。

## 1. 编码前先定契约（Design First）

写 `.c` / `.st` 前，先确定并输出以下 5 项设计摘要：
1. **标识与依赖**：`<PkgName>`（Pascal，1~2 词，C/ST 一致）、`<TaskName>`（Pascal，**≤ 10 字符**）、语言（`ANSIC`/`ST`）、版本号、依赖官方库清单、建议 `Cyclic` 任务类。
2. **全局常量表**：全部带 `<PKG>_` 前缀；用于数组长度的常量必配 `<CONST>_MINUS_ONE`。
3. **单一全局接口 `g<PkgName>Ctrl`**：列出 `cmd`（每项标明复位模式 1/2/3）、`monitor`、`alarm` 及可选 `para` / `rcpPara` / `ctrlPara` / `fixPara`。
4. **状态机步表**：正常步 `0..899`（按 10/100 递增），错误步统一 `>= 900`（`STEP_ERROR_HANDLE = 900` 起）。
5. **IO 与外部依赖边界**：明确前段读入、后段写出的外部信号，不把物理 IO 写死在核心状态机里。

---

## 2. 目录结构与声明规范

```text
Logical/<PkgName>/
├─ Package.pkg               # Description: "V<ver> <功能> Need library: <libs>"
├─ Global<PkgName>.typ       # 全局接口结构体（无则删除此文件）
├─ Global<PkgName>.var       # 全局配置常量 + 唯一实例 g<PkgName>Ctrl（无则删除）
└─ <TaskName>/               # 任务名 <= 10 字符，任务 Description 复制控制包注释
   ├─ <TaskName>.c / .st
   ├─ <TaskName>.typ         # 仅限内部类型
   └─ <TaskName>.var         # 分区顺序：不变常量 -> 配置常量 -> FUB实例与局部变量
```

- **结构体约束**：类型名必带 `_typ` 后缀；**避免结构体数组**，采用“结构体内部成员数组（SoA）”并将数组成员放在结构体最末位置。
- **注释强制**：文件头含版权/包/任务/作者/日期/版本/功能/变更记录；**每一个变量声明处必须写注释**（含单位如 `[ms]` 与命令复位模式）。
- **数组双常量**：声明表用 `[0..CONST_MINUS_ONE]`；C 循环用 `i < CONST`；ST 循环用 `0 TO CONST_MINUS_ONE`；数组初始化元素个数必须与长度精确匹配。

---

## 3. 核心数据流与交互逻辑（必须严格遵守）

### 3.1 系统与任务数据流
- **系统级**：`In（输入 IO 映射）→ Program（业务任务）→ Out（输出 IO 映射）`；IO 映射建议预留 `gSimEnable` 仿真旁路。
- **任务内三段式**：前段处理外部输入映射 → 中段纯状态机与算法（不散落外部全局变量）→ 后段更新输出与 `monitor`。

### 3.2 `Enable` / `Cmd` 三种复位协议（`.typ` 注释必写）
| 模式 | 语义 | 命名建议 | 谁复位 | 规则 |
| :--- | :--- | :--- | :--- | :--- |
| **Mode 1**（推荐） | 电平/使能 | `*Enable`、`*Jog`、`OnOff` | 调用方 | 任务只读不改写，按电平持续执行 |
| **Mode 2**（默认首选） | 脉冲触发 | `start`、`stop`、`refresh`、`errorAck` | 任务立刻清零 | 受理当周期立即置 `0`，通过 `monitor` 反馈进度/结果 |
| **Mode 3**（慎用） | 过程保持 | `*Process`、`restart` | 任务完成后清零 | **所有错误/取消分支必须强制清零**，防状态卡死 |

### 3.3 单周期 5 步执行骨架
1. **初始化门禁**：`if (!initOK) return;`（依赖配方时同时检查 `gRcpXxxCtrl.monitor.initOK`）。
2. **常驻监控层**：每周期无条件刷新状态读取/错误读取 FUB，采用 **`FUB.Enable = !FUB.Error`** 实现单周期自愈；同步刷新 `g<PkgName>Ctrl.monitor.*`。
3. **全局故障抢占**：底层硬件/轴报警时，用 `if (hasHwError && step < STEP_ERROR_HANDLE)` 切入 `STEP_ERROR_HANDLE (900)`，防止已在错误态时重复抢占。
4. **状态机决策（`switch` / `CASE`）**：
   - 空闲态（`STEP_WAIT_CMD` / `STEP_COMMAND`）主动清零无效的 `cmd.errorAck`，防残留误消将来报警。
   - **高优先级打断（两阶段交接）**：执行步中收到 `cmd.stop` / `cmd.ctrlOff` 时，**不清零该命令**，仅拉低当前 FUB 的 `Execute = 0` 并退回 `STEP_COMMAND`，由下周期空闲态按统一优先级分发执行。
   - 动作完成/被中断（`Done || CommandAborted`）：先置 `FUB.Execute = 0`，再切回空闲步。
   - 动作失败（`Error`）：记录 `alarm.errorNr` 与 `monitor.errorStep`，置 `FUB.Execute = 0`，切入 `STEP_ERROR_HANDLE (900)`。
5. **底部统一调用 FUB**：所有带 `Execute` 上升沿触发的 PLCopen/异步 FUB **必须放在 `switch`/`CASE` 外部底部每周期无条件调用**，保证 `Execute = 0` 在切步后被 FUB 真正执行复位。
   - 传统异步 FUB（`DataObj`/`FileIO` 等）轮询三态：`status == 0` 完成、`status == 65535` 保持等待、其余非零进错误处理。

### 3.4 错误清场与恢复闭环
- 必须封装统一清场函数 **`ResetAllCmdAndFb()`**：清零全部 `cmd` + 拉低所有底层 FUB 的 `Enable/Execute`，在初始化与进入 `STEP_ERROR_HANDLE` 时调用。
- 分级判错：优先处理底层硬件/轴错误，再处理上层 FUB 错误；确认复位（`errorAck`）后若底层处于 `ErrorStop` 先执行 Reset，**最终回到初始化就绪检查步**而非直接跳回空闲接客步。
- 计时与对齐：`_INIT` 中用 `RTInfo` 获取 `cycTimeMs := cycle_time / 1000` 驱动全部超时计时，禁止写死周期数；`DatObj` 校验长度按 4 字节对齐 `(dataObjSize < struSize) || ((dataObjSize - struSize) >= 4)`。

---

## 4. C / ST 零警告与避坑红线

- **库替换**：禁用 `AsString` / `AsMath` → 用 `AsBrStr` / `AsBrMath`；C 含 `<string.h>` 时禁用变量名 `index`。
- **强转规范**：FUB 地址入参强制 `(UDINT)&var`；`UDINT` 传 `memcpy` 强转 `(void*)`；`USINT[]` 传 `strcpy` 强转 `(char*)`。
- **类型安全**：整数转浮点除法显式 `(REAL)x / 2.0f`；禁止有符号与无符号直接比较；**禁止对 `REAL` 用 `abs()`**（改用 `ABS(x)` 宏或 `if (x < 0) x = -x;`）。
- **语法与格式**：`switch` 每分支必写 `break` + `default:`；行首统一 Tab（4 字符宽），运算符前后加空格；文件末尾必有空行；零全角中文标点；优先使用 `LoopConR` / `MT*` 等官方标准算法库。

---

## 5. 交付前强制自检清单

- [ ] 控制包名 Pascal 且 C/ST 一致；任务名 ≤ 10 字符；包与任务注释含 `V<ver> <功能> Need library: <libs>`
- [ ] 对外仅一个 `g<PkgName>Ctrl`；无调试变量；无结构体数组；数组位于成员末尾且配对 `_MINUS_ONE`
- [ ] 每个变量均有注释；每个 `cmd` 注明 Mode 1/2/3；存在 `ResetAllCmdAndFb()` 并在错误步清场
- [ ] 带 `Execute` 的 FUB 全部在 `switch`/`CASE` 底部无条件调用；监控 FUB 采用 `Enable = !Error`
- [ ] 步号分段（正常 `< 900`，错误 `>= 900`）；空闲态清残留 `errorAck`；计时基于 `RTInfo`
- [ ] 无 `AsString`/`AsMath`；C 零警告（强转、无 `index`、无 `abs(REAL)`、无漏 `break`、末尾换行、纯 Tab、无全角符）
- [ ] 提示工程师在 AS 中核对 `Cpu.sw` 的 `In → Program → Out` 挂载顺序与官方库版本
