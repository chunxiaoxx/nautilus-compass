@echo off
rem GOAL_SSOT goal-mode heartbeat - hourly enforcement (recall probe + contract expiry scan)
rem NOTE: keep this file ASCII-only (cmd.exe multi-byte parsing is not reliable here).
:loop
start "" /min "C:\Users\chunx\Projects\nautilus-compass\.venv\Scripts\pythonw.exe" "C:\Users\chunx\Projects\nautilus-compass\tools\compass_goal_heartbeat.py"
ping -n 3601 127.0.0.1 >nul
goto loop
