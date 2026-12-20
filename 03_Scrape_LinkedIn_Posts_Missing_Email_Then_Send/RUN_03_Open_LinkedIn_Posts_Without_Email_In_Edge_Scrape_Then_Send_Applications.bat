@echo off
setlocal
title Scrape LinkedIn posts missing emails (Edge InPrivate) then send up to 10 apps
cd /d "%~dp0.."
echo.
echo === Script 3: Edge-scrape posts with no snippet email, then send applications ===
echo Project: %CD%
echo Uses Microsoft Edge InPrivate (no LinkedIn login).
echo If scrape already ran today, Edge is skipped and only pending emails are sent.
echo Max 10 emails per run. Day scrape file is under data\scraped_posts\
echo After Script 3 HTML work, processed LinkedIn-Post*.html files are moved to archive\LinkedIn-Post_HTML\
echo.
python "%~dp0scrape_linkedin_posts_missing_email_then_send.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" (
  echo Script 3 finished with error code %ERR%.
  pause
  exit /b %ERR%
)
echo Script 3 finished.
pause
endlocal
