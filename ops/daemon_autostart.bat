@echo off
REM nautilus-compass daemon Windows autostart
REM
REM ():
REM 1. Win+R "shell:startup" ( Startup )
REM 2. .bat ( "")
REM 3. : python -c "import socket;s=socket.socket();s.settimeout(2);s.connect(('127.0.0.1',9876));print('ok')"
REM
REM Task Scheduler ( ):
REM schtasks /Create /TN "NautilusCompassDaemon" /TR "%~dp0daemon_autostart.bat" /SC ONLOGON /RL HIGHEST
REM
REM : startup schtasks /Delete /TN "NautilusCompassDaemon"

setlocal

REM 9876
netstat -ano | findstr ":9876" | findstr LISTENING > nul
if %errorlevel% == 0 (
 echo [compass-autostart] daemon already running
 exit /b 0
)

REM
set LOG=%TEMP%\compass_daemon.log
echo [compass-autostart] launching daemon @ %DATE% %TIME% >> "%LOG%"
start "" /B pythonw "%USERPROFILE%\.claude\plugins\nautilus-compass\daemon.py" >> "%LOG%" 2>&1

echo [compass-autostart] started log: %LOG%
endlocal
