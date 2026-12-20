@echo off
setlocal
title Send job applications from LinkedIn-Post HTML files (max 10 per cycle)
cd /d "%~dp0.."
echo.
echo === Script 2: Send applications from LinkedIn-Post*.html snippet emails ===
echo Project: %CD%
echo Max 10 emails per run. Already-processed HTML files are skipped.
echo Watchdog: if it hangs (nothing printed for 10 min) or crashes, it is restarted and carries on where it stopped.
echo CV: Profile Sandeep Dec.docx
echo From: jainsandeep729@gmail.com
echo.
python "%~dp0..\shared\watchdog.py" --name "Script 2" -- "%~dp0send_emails_from_linkedin_post_html.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" (
  echo Script 2 finished with error code %ERR%.
  pause
  exit /b %ERR%
)
echo Script 2 finished.
pause
endlocal
