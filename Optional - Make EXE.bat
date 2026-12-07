@echo off
title Build S4 Mod Toolkit.exe
cd /d "%~dp0"
echo This makes a single S4ModToolkit.exe you can run without the .bat (optional).
py -3 -m pip install --upgrade pyinstaller
py -3 -m PyInstaller --onefile --name S4ModToolkit --add-data "ui.html;." S4ModToolkit.py
echo.
echo Done! Your program is in the "dist" folder.
pause
