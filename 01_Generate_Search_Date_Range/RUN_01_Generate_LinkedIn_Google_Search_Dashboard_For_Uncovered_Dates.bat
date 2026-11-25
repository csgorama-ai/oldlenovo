@echo off
setlocal
title Generate LinkedIn Google Search Dashboard (uncovered dates, max 5 days)
cd /d "%~dp0.."
echo.
echo === Script 1: Generate LinkedIn Google-search PS1/BAT for uncovered dates ===
echo Project: %CD%
echo Always overwrites Open-LinkedIn-Recruitment-Search.ps1 and .bat
echo   - in 01_Generate_Search_Date_Range\
echo   - and mirrored to the project root
echo Then builds linkedin_recruitment_searches.html and opens it in Edge.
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
