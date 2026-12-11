@echo off
rem nautilus-compass daemon watchdog wrapper (2026-09-08 / 2026-09-15 v2)
rem v1: git-bash daemon_start.sh - nohup still holds a console object on Windows,
rem     closing the session tree kills the daemon (9/15 root-cause conclusion).
rem v2: use detached_daemon_start.ps1 - pythonw (no console) + Start-Process (separate
rem     process object) so the console killer cannot reach it.
rem Fast path: exit if daemon answers ping; otherwise precise cleanup then relaunch.
rem Log: .cache\detached_wd.log
rem NOTE: keep this file ASCII-only (cmd.exe multi-byte parsing is not reliable here).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\chunx\Projects\nautilus-compass\ops\detached_daemon_start.ps1"
