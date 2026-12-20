@echo off
setlocal
title Script 9 - TEST: AI / GenAI titles only
cd /d "%~dp0"
echo.
echo === Script 9 TEST: AI / GenAI Program Leadership, one search per title ===
echo The days are NOT recorded as covered, so the full run still covers them.
echo When every tab is open it beeps: right-click the SingleFile button ^> "Save all tabs".
echo Keys: S = skip, R = reload, E = accept soft-block as empty, Q = stop, D = stop waiting for the save.
echo.
python "%~dp0run_split_title_search.py" --only "AI / GenAI" --no-record %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Test finished with code %ERR%.
pause
endlocal
