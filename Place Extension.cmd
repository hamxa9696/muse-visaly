@echo off
rem Windows: double-click this file. It puts the Visaly extension folder
rem ready, copies its path, and opens Chrome at the right page.
rem You make 3 clicks.
cd /d "%~dp0"
py scripts\place_extension.py
if errorlevel 1 python scripts\place_extension.py
echo.
pause
