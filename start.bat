@echo off
REM ==== SolarPole - start the application ====
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python tools\serve.py
pause
