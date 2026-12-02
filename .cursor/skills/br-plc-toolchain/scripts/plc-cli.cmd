@echo off
setlocal
set "SELF_PATH=%~f0"
set "DEFAULT_ROOT=C:\Users\CNWECUI2\codex_ws\br_device_autodev"
set "TARGET_CLI="

if defined BR_PLC_TOOLCHAIN_ROOT (
  if exist "%BR_PLC_TOOLCHAIN_ROOT%\plc-cli.cmd" (
    set "TARGET_CLI=%BR_PLC_TOOLCHAIN_ROOT%\plc-cli.cmd"
  )
)

if not defined TARGET_CLI (
  if exist "%DEFAULT_ROOT%\plc-cli.cmd" (
    set "TARGET_CLI=%DEFAULT_ROOT%\plc-cli.cmd"
  )
)

if not defined TARGET_CLI (
  for /f "usebackq delims=" %%I in (`where plc-cli.cmd 2^>nul`) do (
    if not defined TARGET_CLI (
      if /I not "%%~fI"=="%SELF_PATH%" (
        set "TARGET_CLI=%%~fI"
      )
    )
  )
)

if not defined TARGET_CLI (
  if defined LOCALAPPDATA (
    if exist "%LOCALAPPDATA%\br-plc-toolchain\bin\plc-cli.cmd" (
      if /I not "%LOCALAPPDATA%\br-plc-toolchain\bin\plc-cli.cmd"=="%SELF_PATH%" (
        set "TARGET_CLI=%LOCALAPPDATA%\br-plc-toolchain\bin\plc-cli.cmd"
      )
    )
  )
)

if not defined TARGET_CLI (
  echo [br-plc-toolchain] Could not locate plc-cli.cmd. Checked: 1>&2
  echo   1. %%BR_PLC_TOOLCHAIN_ROOT%%\plc-cli.cmd ^(%BR_PLC_TOOLCHAIN_ROOT%^) 1>&2
  echo   2. %DEFAULT_ROOT%\plc-cli.cmd 1>&2
  echo   3. PATH ^(where plc-cli.cmd^) 1>&2
  echo   4. %%LOCALAPPDATA%%\br-plc-toolchain\bin\plc-cli.cmd 1>&2
  echo Set BR_PLC_TOOLCHAIN_ROOT or re-run 'plc-cli install-skill --force'. 1>&2
  endlocal & exit /b 2
)

call "%TARGET_CLI%" %*
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
