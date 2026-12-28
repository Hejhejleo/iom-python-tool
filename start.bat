@echo off
rem Double-click to start the bot. The first time it also installs what the bot needs, in .venv here.
rem Words after it go to the bot, such as: .\start.bat check
cd /d "%~dp0"
set "VENV=.venv\Scripts\python.exe"

if exist "%VENV%" goto packages
echo Setting up, this happens only once...
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "PY=python"
if not defined PY (
    echo.
    echo Python 3.10 or newer is needed. Get it at https://www.python.org/downloads/
    echo Then start this again.
    goto failed
)
%PY% -m venv .venv || goto failed

:packages
"%VENV%" -c "import cv2, numpy" >nul 2>nul && goto start
echo Installing what it needs, this takes a minute...
"%VENV%" -m pip install --disable-pip-version-check -r requirements.txt || goto failed

:start
"%VENV%" main.py %* || goto failed
exit /b 0

:failed
echo.
echo It did not work. See the message above.
pause
exit /b 1
