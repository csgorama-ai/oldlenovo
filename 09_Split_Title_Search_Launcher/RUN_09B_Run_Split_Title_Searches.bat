@echo off
setlocal
title Script 9 - one Google search per job title
cd /d "%~dp0"
echo.
echo === Script 9B: split-title searches (all cards) ===
echo Same as Script 7, but every job title is its own Google search
echo (shorter queries, more tabs). Hiring and CV words are unchanged.
echo When every tab is open it beeps: right-click the SingleFile button ^> "Save all tabs".
echo Keys: S = skip, R = reload, E = accept soft-block as empty, Q = stop, D = stop waiting for the save.
echo Next: run Script 2, then Script 3.
echo.
python "%~dp0run_split_title_search.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Script 9B finished with code %ERR%.
pause
endlocal
