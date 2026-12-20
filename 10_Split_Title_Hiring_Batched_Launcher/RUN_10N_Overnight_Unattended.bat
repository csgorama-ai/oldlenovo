@echo off
setlocal
title Script 10 - OVERNIGHT (unattended)
cd /d "%~dp0"
echo.
echo === Script 10N: split title AND hiring word, all cards, NOBODY AT THE PC ===
echo BEFORE YOU LEAVE - in the automation Edge window:
echo   right-click the SingleFile button ^> Auto-save ^> "Auto-save all tabs"
echo   (without it nothing is saved; the run stops itself after the first batch)
echo.
echo No beeps. Batches of 8 tabs, 2-4 minute rest between batches.
echo On a Google block: open tabs are saved, Edge is closed and started fresh, then it carries on.
echo 10-15 minute break
echo if Google blocks 3 queries in a row. The PC is kept awake while it runs.
echo At the end the days are marked covered by itself (not if it had to stop early).
echo Do not type in other windows while it runs (S / E / R / D / Q are read from the whole keyboard).
echo In the morning: run Script 2, then Script 3.
echo.
python "%~dp0run_split_title_hiring_batched.py" --overnight %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Script 10N finished with code %ERR%.
pause
endlocal
