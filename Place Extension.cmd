@echo off
rem Windows: double-click this file. It puts the Visaly extension folder
rem ready, copies its path, and opens Chrome at the right page.
rem You make 3 clicks.
cd /d "%~dp0"
if errorlevel 1 (echo Visaly could not open its folder. & pause & exit /b 1)
rem Choose the interpreter once and run the script once: re-running a
rem failed script could open Chrome twice.
where py >nul 2>nul
if not errorlevel 1 (
  py scripts\place_extension.py
) else (
  python scripts\place_extension.py
)
set "code=%errorlevel%"
echo.
pause
exit /b %code%
