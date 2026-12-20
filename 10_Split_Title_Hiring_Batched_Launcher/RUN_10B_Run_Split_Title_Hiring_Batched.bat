@echo off
setlocal
title Script 10 - one search per title + hiring word, batches of 8 tabs
cd /d "%~dp0"
echo.
echo === Script 10B: split title AND hiring word (all cards), 8 tabs at a time ===
echo Every query = one job title + one of: hiring / "looking for" / opening. CV words unchanged.
echo After every 8 result tabs it beeps: right-click the SingleFile button ^> "Save all tabs".
echo The saved tabs are then closed; after a random 2-4 minute rest the next 8 are opened.
echo On a Google block: open tabs are saved first, then Edge is closed and started fresh.
echo During the rest, type in THIS window: G = go now, Q = quit.
echo Keys: S = skip, R = reload, E = accept soft-block as empty, Q = stop, D = stop waiting for the save.
echo Next: run Script 2, then Script 3.
echo.
python "%~dp0run_split_title_hiring_batched.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Script 10B finished with code %ERR%.
pause
endlocal
