# 贝加莱标准化功能块代码骨架模板

> 配合 `../SKILL.md` 使用。所有占位符 `<PkgName>`、`<pkgName>`、`<PKG>`、`<TaskName>`（≤ 10 字符）按实际业务替换；行首保持 Tab 缩进，文件末尾保留换行。

## 1. `Global<PkgName>.typ`

```iecst
(********************************************************************
 * COPYRIGHT -- B&R Standard FB
 ********************************************************************
 * Package: <PkgName>
 * File: Global<PkgName>.typ
 * Author: <Author>
 * Created: <Date>
 * Version: V1.00
 ********************************************************************
 * Data types of package <PkgName>
 ********************************************************************)

TYPE
	<pkgName>Cmd_typ : 	STRUCT 
		enable : BOOL; (* [Mode 1: Level] Enable module, reset by caller *)
		start : BOOL; (* [Mode 2: Pulse] Start process, immediate reset *)
		stop : BOOL; (* [Mode 2: Pulse] Stop process, immediate reset *)
		errorAck : BOOL; (* [Mode 2: Pulse] Acknowledge error, immediate reset *)
	END_STRUCT;
	<pkgName>Para_typ : 	STRUCT 
		timeoutMs : UDINT; (* [ms] Operation timeout *)
	END_STRUCT;
	<pkgName>Monitor_typ : 	STRUCT 
		initOK : BOOL; (* 1: Init succeeded *)
		busy : BOOL; (* 1: Executing *)
		done : BOOL; (* 1: Last command done *)
		step : UINT; (* Current state machine step *)
		errorStep : UINT; (* Step where error occurred *)
		status : UINT; (* Last FUB status *)
		value : ARRAY[0..<PKG>_MAX_ITEM_MINUS_ONE] OF REAL; (* Member array at tail *)
	END_STRUCT;
	<pkgName>Alarm_typ : 	STRUCT 
		error : BOOL; (* 1: Active alarm *)
		errorNr : UINT; (* Underlying library/hardware error code *)
		errorInfo : UINT; (* Functional error ID *)
	END_STRUCT;
	<pkgName>Ctrl_typ : 	STRUCT 
		cmd : <pkgName>Cmd_typ; (* Command interface *)
		para : <pkgName>Para_typ; (* Runtime parameters *)
		monitor : <pkgName>Monitor_typ; (* Read-only status feedback *)
		alarm : <pkgName>Alarm_typ; (* Alarm diagnostics *)
	END_STRUCT;
END_TYPE
```

## 2. `Global<PkgName>.var`

```iecst
(********************************************************************
 * COPYRIGHT -- B&R Standard FB
 ********************************************************************
 * Package: <PkgName>
 * File: Global<PkgName>.var
 * Author: <Author>
 * Created: <Date>
 * Version: V1.00
 ********************************************************************
 * Variables of package <PkgName>
 ********************************************************************)
(* Config Constants (Modify before use) *)
VAR CONSTANT
	<PKG>_MAX_ITEM : UINT := 10; (* Max item count for C loops *)
	<PKG>_MAX_ITEM_MINUS_ONE : UINT := <PKG>_MAX_ITEM - 1; (* Array bound & ST loops *)
	<PKG>_DEFAULT_TIMEOUT : UDINT := 5000; (* [ms] Default timeout *)
END_VAR
(* Single Global Control Interface *)
VAR
	g<PkgName>Ctrl : <pkgName>Ctrl_typ := (0); (* Unified global interface *)
END_VAR
```

## 3. ANSI C 任务骨架（`<TaskName>.c`）

```c
/********************************************************************
 * COPYRIGHT -- B&R Standard FB
 ********************************************************************
 * Program: <TaskName>
 * File: <TaskName>.c
 * Author: <Author>
 * Created: <Date>
 * Description: V1.00 <功能简述> Need library: runtime, AsBrStr
 ********************************************************************/

#include <bur/plctypes.h>
#include <string.h>

#ifdef _DEFAULT_INCLUDES
	#include <AsDefault.h>
#endif

#define MIN(a, b)          ( (a) < (b) ? (a) : (b) )
#define MAX(a, b)          ( (a) > (b) ? (a) : (b) )
#define LIMIT(a, b, c)     ( MAX(a, MIN(b, c)) )
#define ABS(x)             ( (x) < (0) ? (-(x)) : (x) )

#define STEP_INIT_CHECK    10
#define STEP_COMMAND       50
#define STEP_EXECUTE       100
#define STEP_STOP          150
#define STEP_ERROR_HANDLE  900
#define STEP_ERROR_WAIT    910

#define ERR_NONE           0
#define ERR_TIMEOUT        1

static void ResetAllCmdAndFb(void);

void _INIT <TaskName>Init(void)
{
	fRTInfo.enable = 1;
	RTInfo(&fRTInfo);
	cycTimeMs = fRTInfo.cycle_time / 1000;
	if (cycTimeMs == 0)
	{
		cycTimeMs = 10;
	}

	if (g<PkgName>Ctrl.para.timeoutMs == 0)
	{
		g<PkgName>Ctrl.para.timeoutMs = <PKG>_DEFAULT_TIMEOUT;
	}

	ResetAllCmdAndFb();
	step = STEP_INIT_CHECK;
	timerMs = 0;
	g<PkgName>Ctrl.monitor.initOK = 1;
}

void _CYCLIC <TaskName>Cyclic(void)
{
	/* 1. Init Guard & Input Mapping */
	if (g<PkgName>Ctrl.monitor.initOK == 0)
	{
		return;
	}

	/* 2. Always-on Monitor FUBs (Enable = !Error) */
	/* monFb.Enable = !monFb.Error; */

	/* 3. Global Hardware Fault Preemption */
	/* if ((hwFault != 0) && (step < STEP_ERROR_HANDLE)) { step = STEP_ERROR_HANDLE; } */

	/* 4. Core State Machine */
	switch (step)
	{
		case STEP_INIT_CHECK:
			ResetAllCmdAndFb();
			step = STEP_COMMAND;
			break;

		case STEP_COMMAND:
			g<PkgName>Ctrl.cmd.errorAck = 0;	/* Discard stale ack in idle */
			timerMs = 0;
			if (g<PkgName>Ctrl.cmd.stop != 0)
			{
				g<PkgName>Ctrl.cmd.stop = 0;
				step = STEP_STOP;
			}
			else if ((g<PkgName>Ctrl.cmd.enable != 0) && (g<PkgName>Ctrl.cmd.start != 0))
			{
				g<PkgName>Ctrl.cmd.start = 0;
				g<PkgName>Ctrl.monitor.done = 0;
				g<PkgName>Ctrl.monitor.busy = 1;
				step = STEP_EXECUTE;
			}
			break;

		case STEP_EXECUTE:
			/* Two-stage interrupt: do NOT consume cmd.stop here */
			if ((g<PkgName>Ctrl.cmd.stop != 0) || (g<PkgName>Ctrl.cmd.enable == 0))
			{
				/* execFb.Execute = 0; */
				step = STEP_COMMAND;
				break;
			}
			timerMs = timerMs + cycTimeMs;
			if (timerMs >= g<PkgName>Ctrl.para.timeoutMs)
			{
				g<PkgName>Ctrl.alarm.errorInfo = ERR_TIMEOUT;
				g<PkgName>Ctrl.monitor.errorStep = STEP_EXECUTE;
				step = STEP_ERROR_HANDLE;
				break;
			}
			/* On Done: execFb.Execute = 0; busy = 0; done = 1; step = STEP_COMMAND; */
			break;

		case STEP_STOP:
			g<PkgName>Ctrl.monitor.busy = 0;
			step = STEP_COMMAND;
			break;

		case STEP_ERROR_HANDLE:
			ResetAllCmdAndFb();
			g<PkgName>Ctrl.alarm.error = 1;
			g<PkgName>Ctrl.monitor.busy = 0;
			step = STEP_ERROR_WAIT;
			break;

		case STEP_ERROR_WAIT:
			if (g<PkgName>Ctrl.cmd.errorAck != 0)
			{
				g<PkgName>Ctrl.cmd.errorAck = 0;
				g<PkgName>Ctrl.alarm.error = 0;
				g<PkgName>Ctrl.alarm.errorNr = 0;
				g<PkgName>Ctrl.alarm.errorInfo = ERR_NONE;
				g<PkgName>Ctrl.monitor.errorStep = 0;
				step = STEP_INIT_CHECK;
			}
			break;

		default:
			step = STEP_INIT_CHECK;
			break;
	}

	/* 5. Unconditional Bottom FUB Calls & Output Mapping */
	/* ExecFb(&execFb); */
	g<PkgName>Ctrl.monitor.step = step;
}

void _EXIT <TaskName>Exit(void)
{
}

static void ResetAllCmdAndFb(void)
{
	/* Preserve Mode 1 enable if required, or clear all commands on fault */
	memset(&g<PkgName>Ctrl.cmd, 0, sizeof(g<PkgName>Ctrl.cmd));
	/* execFb.Execute = 0; */
}
```

## 4. ST 任务骨架（`<TaskName>.st`）

```iecst
(********************************************************************
 * COPYRIGHT -- B&R Standard FB
 ********************************************************************
 * Program: <TaskName>
 * File: <TaskName>.st
 * Author: <Author>
 * Created: <Date>
 * Description: V1.00 <功能简述> Need library: runtime, AsBrStr
 ********************************************************************)

PROGRAM _INIT
	fRTInfo.enable := TRUE;
	fRTInfo();
	CycTimeMs := fRTInfo.cycle_time / 1000;
	IF CycTimeMs = 0 THEN
		CycTimeMs := 10;
	END_IF

	IF g<PkgName>Ctrl.para.timeoutMs = 0 THEN
		g<PkgName>Ctrl.para.timeoutMs := <PKG>_DEFAULT_TIMEOUT;
	END_IF

	brsmemset(ADR(g<PkgName>Ctrl.cmd), 0, SIZEOF(g<PkgName>Ctrl.cmd));
	Step := STEP_INIT_CHECK;
	TimerMs := 0;
	g<PkgName>Ctrl.monitor.initOK := TRUE;
END_PROGRAM

PROGRAM _CYCLIC
	(* 1. Init Guard & Input Mapping *)
	IF NOT g<PkgName>Ctrl.monitor.initOK THEN
		RETURN;
	END_IF

	(* 2. Always-on Monitor FUBs: Enable := NOT Error *)
	(* 3. Global Hardware Fault Preemption: IF HwFault AND (Step < STEP_ERROR_HANDLE) *)

	(* 4. Core State Machine *)
	CASE Step OF
		STEP_INIT_CHECK:
			brsmemset(ADR(g<PkgName>Ctrl.cmd), 0, SIZEOF(g<PkgName>Ctrl.cmd));
			Step := STEP_COMMAND;

		STEP_COMMAND:
			g<PkgName>Ctrl.cmd.errorAck := FALSE;	(* Discard stale ack in idle *)
			TimerMs := 0;
			IF g<PkgName>Ctrl.cmd.stop THEN
				g<PkgName>Ctrl.cmd.stop := FALSE;
				Step := STEP_STOP;
			ELSIF g<PkgName>Ctrl.cmd.enable AND g<PkgName>Ctrl.cmd.start THEN
				g<PkgName>Ctrl.cmd.start := FALSE;
				g<PkgName>Ctrl.monitor.done := FALSE;
				g<PkgName>Ctrl.monitor.busy := TRUE;
				Step := STEP_EXECUTE;
			END_IF

		STEP_EXECUTE:
			(* Two-stage interrupt: do NOT consume cmd.stop here *)
			IF g<PkgName>Ctrl.cmd.stop OR (NOT g<PkgName>Ctrl.cmd.enable) THEN
				(* ExecFb.Execute := FALSE; *)
				Step := STEP_COMMAND;
			ELSE
				TimerMs := TimerMs + CycTimeMs;
				IF TimerMs >= g<PkgName>Ctrl.para.timeoutMs THEN
					g<PkgName>Ctrl.alarm.errorInfo := ERR_TIMEOUT;
					g<PkgName>Ctrl.monitor.errorStep := STEP_EXECUTE;
					Step := STEP_ERROR_HANDLE;
				END_IF
			END_IF

		STEP_STOP:
			g<PkgName>Ctrl.monitor.busy := FALSE;
			Step := STEP_COMMAND;

		STEP_ERROR_HANDLE:
			brsmemset(ADR(g<PkgName>Ctrl.cmd), 0, SIZEOF(g<PkgName>Ctrl.cmd));
			(* ExecFb.Execute := FALSE; *)
			g<PkgName>Ctrl.alarm.error := TRUE;
			g<PkgName>Ctrl.monitor.busy := FALSE;
			Step := STEP_ERROR_WAIT;

		STEP_ERROR_WAIT:
			IF g<PkgName>Ctrl.cmd.errorAck THEN
				g<PkgName>Ctrl.cmd.errorAck := FALSE;
				g<PkgName>Ctrl.alarm.error := FALSE;
				g<PkgName>Ctrl.alarm.errorNr := 0;
				g<PkgName>Ctrl.alarm.errorInfo := ERR_NONE;
				g<PkgName>Ctrl.monitor.errorStep := 0;
				Step := STEP_INIT_CHECK;
			END_IF

		ELSE
			Step := STEP_INIT_CHECK;
	END_CASE

	(* 5. Unconditional Bottom FUB Calls & Output Mapping *)
	(* ExecFb(); *)
	g<PkgName>Ctrl.monitor.step := Step;
END_PROGRAM

PROGRAM _EXIT
END_PROGRAM
```
