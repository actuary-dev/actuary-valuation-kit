@echo off
setlocal
title AVK Valuation Studio setup
if not exist "%~dp0install.ps1" (
  echo Extract the whole zip file to a folder first, then open Install.cmd in that folder.
  pause
  exit /b 1
)
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "code=%errorlevel%"
if not "%code%"=="0" (
  echo.
  echo The installation did not finish. The reason is above. README.txt says what to send.
)
pause
exit /b %code%
