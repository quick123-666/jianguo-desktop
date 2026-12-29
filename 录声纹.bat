@echo off
rem 双击 = 录声纹：先把常驻的那个停掉（不然两边抢麦克风，谁都录不到），
rem 录完自动把常驻服务重新拉起来。
cd /d "%~dp0"
echo 正在停掉当前运行的贾建国...
powershell -NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process -Filter \"Name like '%%pythonw%%'\" | Where-Object { $_.CommandLine -like '*jd.main*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul
echo.
echo 请连着说几句话（十几秒），说完会自动处理，不用按键。
echo.
"%LOCALAPPDATA%\Jarvis\venv\Scripts\python.exe" -m jd.main --enroll
echo.
echo 录完了，正在把贾建国重新启动...
timeout /t 2 /nobreak >nul
start "" "%LOCALAPPDATA%\Jarvis\venv\Scripts\pythonw.exe" -m jd.main
timeout /t 3 /nobreak >nul
