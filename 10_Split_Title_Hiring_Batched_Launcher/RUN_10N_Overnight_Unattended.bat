@echo off
setlocal
title Script 10 - OVERNIGHT (unattended)
cd /d "%~dp0"
echo.
echo === Script 10N: split title AND hiring word, all cards, NOBODY AT THE PC ===
echo BEFORE YOU LEAVE - in the automation Edge window:
echo   right-click the SingleFile button ^> Auto-save ^> "Auto-save all tabs"
echo   (without it nothing is saved; the run stops itself after two batches with no file)
echo.
echo Slow overnight pacing: 20-45 s between queries, batches of 6 tabs, 4-7 min between batches,
echo a 10-20 min break after every 8 batches. Takes about 5.5-6.5 hours. By itself it handles:
echo   Google CAPTCHA: 4 beeps - tick "I'm not a robot" in the automation Edge within 2 min;
echo     not ticked by then: it is treated as a Google block (below) and the run carries on,
echo   "no results" / soft block pages (that query is not tried again; checks if Google is blocking),
echo   Google blocks (drops that query, saves open tabs, closes Edge, new session with the next query;
echo     longer and longer breaks; stops after 3 hours),
echo   internet drops (waits), Edge crashes or hangs (restarts Edge), the Google consent page,
echo   tabs that did not save (tried again at the end), and Script 7 / 9 still running (waits).
echo A watchdog restarts the run if it crashes or freezes (no log line for 15 min); it resumes where it stopped.
echo The PC is kept awake. At the end the days are marked covered by itself (not if it stopped early).
echo Do not type in other windows while it runs (S / E / R / D / Q are read from the whole keyboard).
echo In the morning: look at logs\run_YYYY-MM-DD.log, then run Script 2, then Script 3.
echo.
python "%~dp0watchdog_10.py" --overnight %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Script 10N finished with code %ERR%.
pause
endlocal
