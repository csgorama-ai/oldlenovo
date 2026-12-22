@echo off
setlocal
title Script 11 - overnight: Script 10, then Script 2, then Script 3 (unattended)
cd /d "%~dp0.."
echo.
echo === Script 11: the whole night in one go, NOBODY AT THE PC ===
echo   1. Script 10 overnight: searches + SingleFile saves (about 4.5-6 hours)
echo   2. Script 2: imports the new pages, SENDS up to 10 applications (1 per minute)
echo   3. Script 3: reads the posts without an email, SENDS up to 10 applications
echo Each has a watchdog (hang / crash: restarted, carries on where it stopped). The PC is kept awake.
echo.
echo BEFORE YOU LEAVE - in the automation Edge window:
echo   right-click the SingleFile button ^> Auto-save ^> "Auto-save all tabs"
echo Do not type in other windows while it runs (Script 10 reads S / E / R / D / Q from the whole keyboard).
echo Ctrl+C in this window stops the whole sequence.
echo Morning: the summary is at the bottom of this window and in 11_Overnight_Sequence\logs\.
echo.
python "%~dp0run_overnight_sequence.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" echo Script 11 finished with code %ERR% - see the summary above.
pause
endlocal
