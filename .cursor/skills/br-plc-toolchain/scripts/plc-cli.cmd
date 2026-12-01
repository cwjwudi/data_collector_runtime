@echo off
setlocal
if not defined BR_PLC_TOOLCHAIN_ROOT (
  echo [br-plc-toolchain] BR_PLC_TOOLCHAIN_ROOT is not set. Point it to the directory containing plc-cli.cmd. 1>&2
  exit /b 2
)
set "TOOLCHAIN_ROOT=%BR_PLC_TOOLCHAIN_ROOT%"
if not exist "%TOOLCHAIN_ROOT%\plc-cli.cmd" (
  echo [br-plc-toolchain] plc-cli.cmd not found under "%TOOLCHAIN_ROOT%". Check BR_PLC_TOOLCHAIN_ROOT. 1>&2
  exit /b 6
)
call "%TOOLCHAIN_ROOT%\plc-cli.cmd" %*
exit /b %ERRORLEVEL%
