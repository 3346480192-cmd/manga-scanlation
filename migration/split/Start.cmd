@echo off
setlocal
chcp 65001 >nul
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0Assemble.ps1" -Menu
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Setup incomplete. Check README.txt for offline instructions.
pause
exit /b %rc%
