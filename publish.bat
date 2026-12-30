@echo off
rem For the owner: double-click to send your work to GitHub, or to publish a new version. It asks first.
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -c "import cv2, numpy" >nul 2>nul || set "PY=python"
"%PY%" tools\publish.py
echo.
pause
