@echo off
rem 双击 = 重启：先把上一次的贾建国清干净，再起一个。
rem 不清的话，旧进程会一直抢着麦克风、用旧代码说话（2026-12-29 就是这么出了两个声音）。
cd /d "%~dp0"
powershell -NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process -Filter \"Name like '%%pythonw%%'\" | Where-Object { $_.CommandLine -like '*jd.main*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul
start "" "%LOCALAPPDATA%\Jarvis\venv\Scripts\pythonw.exe" -m jd.main
