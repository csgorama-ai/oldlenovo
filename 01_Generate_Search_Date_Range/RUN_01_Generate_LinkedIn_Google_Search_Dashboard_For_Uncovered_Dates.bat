@echo off
setlocal
title Generate LinkedIn Google Search Dashboard (uncovered dates, max 5 days)
cd /d "%~dp0.."
echo.
echo === Script 1: Generate LinkedIn Google-search PS1/BAT for uncovered dates ===
echo Project: %CD%
echo.
python "%~dp0generate_search_date_range.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" (
  echo Script 1 finished with error code %ERR%.
  pause
  exit /b %ERR%
)
echo Script 1 finished.
pause
endlocal
