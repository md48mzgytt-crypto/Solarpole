@echo off
REM ==== SolarPole - demonstration with fictitious data (separate database) ====
cd /d "%~dp0"
call .venv\Scripts\activate.bat
set SOLARPOLE_DATA=%~dp0data-demo
set SOLARPOLE_PORT=8001
python manage.py migrate
python manage.py seed_demo
python tools\serve.py
pause
