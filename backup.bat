@echo off
REM ==== SolarPole - backup the database (keeps the last 30 copies) ====
REM Usage: backup.bat            -> copies to the "backups" folder
REM        backup.bat E:\SolarPole -> copies to a USB key / second disk
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python tools\backup.py %1
pause
