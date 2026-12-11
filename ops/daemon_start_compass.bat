@echo off
rem compass daemon daemon.py + torch(C:/pylibs, WinError 206)
set PYTHONPATH=C:/pylibs
set PYTHONIOENCODING=utf-8
cd /d C:\Users\chunx\Projects\nautilus-compass
C:\Users\chunx\Projects\nautilus-compass\.venv\Scripts\pythonw.exe daemon.py
