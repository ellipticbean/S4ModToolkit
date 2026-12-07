@echo off
title S4 Mod Toolkit
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 S4ModToolkit.py
  if errorlevel 1 pause
  goto :eof
)
where python >nul 2>nul
if %errorlevel%==0 (
  python S4ModToolkit.py
  if errorlevel 1 pause
  goto :eof
)
echo.
echo  Python is not installed yet. It is free.
echo  Opening the download page now. When installing, tick "Add python.exe to PATH".
echo  Then double-click "Start Mod Toolkit" again.
echo.
start https://www.python.org/downloads/
pause
