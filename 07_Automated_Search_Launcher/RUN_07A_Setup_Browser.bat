@echo off
setlocal
title Script 7 - one-time setup of the automation browser
cd /d "%~dp0"
echo.
echo === Script 7A: one-time browser setup ===
echo Opens Edge with its own profile so you can sign in to Google and install SingleFile.
echo.
python "%~dp0run_search_and_save.py" --setup
echo.
pause
endlocal
