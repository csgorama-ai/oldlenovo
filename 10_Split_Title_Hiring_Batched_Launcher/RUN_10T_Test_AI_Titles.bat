@echo off
setlocal
title Script 10 - TEST: AI / GenAI titles only
cd /d "%~dp0"
echo.
echo === Script 10 TEST: AI / GenAI Program Leadership, one search per title + hiring word ===
echo The days are NOT recorded as covered, so the full run still covers them.
echo After every 8 result tabs it beeps: right-click the SingleFile button ^> "Save all tabs".
echo Between batches it rests 2-4 minutes. During the rest, type in THIS window: G = go now, Q = quit.
echo Keys: S = skip, R = reload, E = accept soft-block as empty, Q = stop, D = stop waiting for the save.
echo.
python "%~dp0run_split_title_hiring_batched.py" --only "AI / GenAI" --no-record %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Test finished with code %ERR%.
pause
endlocal
