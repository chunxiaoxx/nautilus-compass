@echo off
rem DOGFOOD_BRIDGE Plan A - cloud compass MCP tunnel keepalive (login autostart + hourly restart)
rem Auto retry on disconnect. Manual start: double-click this file.
rem NOTE: keep this file ASCII-only (cmd.exe multi-byte parsing is not reliable here).
:loop
ssh -N -L 9877:127.0.0.1:9877 -o ServerAliveInterval=30 -o ServerAliveCountMax=4 -o ExitOnForwardFailure=yes cloud
ping -n 11 127.0.0.1 >nul
goto loop
