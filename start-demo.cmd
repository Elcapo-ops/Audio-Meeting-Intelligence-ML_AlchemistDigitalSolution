@echo off
rem Double-click launcher for the supervisor demo.
rem Everything is prepared and started by scripts\start-demo.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-demo.ps1" %*
if errorlevel 1 pause
