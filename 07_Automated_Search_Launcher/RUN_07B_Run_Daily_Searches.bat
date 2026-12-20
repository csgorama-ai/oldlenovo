@echo off
setlocal
title Script 7 - run the Google searches in Edge and save the pages with SingleFile
cd /d "%~dp0"
echo.
echo === Script 7B: automated searches ===
echo Opens each job-role search (pages 1-3 when available) in its own Edge tab. If Google shows the
echo "I'm not a robot" box, tick it and the run continues by itself.
echo When every tab is open it beeps: right-click the SingleFile button ^> "Save all tabs".
echo Keys: S = skip, R = reload, E = accept soft-block as empty, Q/Ctrl+C = stop, D = stop waiting for the save.
echo On stop it asks to mark the days covered (default Yes) so tomorrow does not search the same days.
echo If you closed the window already:  python run_search_and_save.py --mark-covered
echo The browser stays open when this finishes. Next: run Script 2, then Script 3.
echo.
python "%~dp0run_search_and_save.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Script 7B finished with code %ERR%.
pause
endlocal
