@echo off
rem Double-click to open Valuation Studio, with its assistant, on a ready demonstration. Nothing is installed for the
rem whole computer: uv keeps Python and AVK in your own user folder.
setlocal
title Actuary Valuation Kit
set "SOURCE=https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip"
set "UV=uv"
where uv >nul 2>nul && goto start
set "UV=%USERPROFILE%\.local\bin\uv.exe"
if exist "%UV%" goto start
set "UV=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"
if exist "%UV%" goto start

echo AVK needs uv, a small free program that fetches Python and AVK for you.
where winget >nul 2>nul || goto byhand
choice /c YN /m "Install uv now with Windows' own installer (winget)"
if errorlevel 2 goto byhand
winget install --id astral-sh.uv --exact --source winget
if exist "%UV%" goto start
echo.
echo uv was not found after the installation. Close this window and open this file again.
goto failed

:byhand
echo Install uv from https://docs.astral.sh/uv/getting-started/installation/
echo and then open this file again.
goto failed

:start
echo The first start downloads AVK and takes a few minutes. Later starts take seconds.
echo.
"%UV%" tool run --from "actuary-valuation-kit[ui] @ %SOURCE%" --with "avk-agents @ %SOURCE%#subdirectory=agentic" avk start %*
if not errorlevel 1 exit /b 0
echo.
echo AVK did not start. The reason is above. If it says that a download failed, check your
echo internet connection or ask whether your office network blocks github.com or pypi.org.

:failed
pause
exit /b 1
