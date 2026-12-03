@echo off
title FactMate AI
cd /d "%~dp0"
if not exist "app.py" goto notextracted
set "PY=runtime\python.exe"
if not exist "%PY%" set "PY=venv\Scripts\python.exe"
if not exist "%PY%" goto nopython
"%PY%" start.py
echo.
echo   FactMate AI has stopped.
pause
exit /b

:notextracted
echo.
echo   Please extract the zip first.
echo   Right-click the zip file, choose "Extract All", then open this file again.
echo.
pause
exit /b 1

:nopython
echo.
echo   Python was not found in this folder. Follow the setup steps in README.md.
echo.
pause
exit /b 1
