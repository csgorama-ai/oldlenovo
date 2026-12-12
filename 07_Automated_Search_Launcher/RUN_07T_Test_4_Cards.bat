@echo off
setlocal
title Script 7 - TEST run (4 cards)
cd /d "%~dp0"
echo.
echo === Script 7 TEST: Program, Project, Delivery + Tamer Omar (pages 1-3) ===
echo The days are NOT recorded as covered, so the full run (RUN_07B) still covers them.
echo When every tab is open it beeps: right-click the SingleFile button ^> "Save all tabs".
echo Keys: S = skip, R = reload, E = accept soft-block as empty, Q = stop, D = stop waiting for the save.
echo.
python "%~dp0run_search_and_save.py" --test %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Test finished with code %ERR%.
pause
endlocal
