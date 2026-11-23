@echo off
REM ==== SolarPole - first installation (run once, needs internet) ====
cd /d "%~dp0"
where python >nul 2>nul || (echo Python 3.12+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
if not exist .venv python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo Package installation failed. & pause & exit /b 1)
python manage.py migrate
python manage.py init_app
echo.
echo Create the administrator account (owner / manager):
python manage.py createsuperuser
echo.
echo Installation complete. Double-click start.bat to open SolarPole.
pause
