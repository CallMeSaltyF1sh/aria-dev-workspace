@echo off
rem Double-click launcher for Windows. Development mode: backend 8000, Vite 5173.
rem Close this window or press Ctrl+C to stop both services.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\dev_workspace.ps1" -OpenBrowser
if errorlevel 1 pause
