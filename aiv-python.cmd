@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "wb=%USERPROFILE%\.workbuddy\binaries\python\versions"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" %*
    exit /b
)
if not exist "%wb%\current" goto system
set "ver="
set /p ver=<"%wb%\current"
if not exist "%wb%\%ver%\python.exe" goto system
"%wb%\%ver%\python.exe" %*
exit /b %errorlevel%
:system
python %*
exit /b %errorlevel%
