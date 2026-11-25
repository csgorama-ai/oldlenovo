@echo off
setlocal
title Generate LinkedIn recruitment status report (HTML tables)
cd /d "%~dp0.."
echo.
echo === Script 4: Generate HTML status report from the recruitment database ===
echo Project: %CD%
echo Writes data\reports\status_report_TIMESTAMP.html
echo Also updates data\reports\status_report_latest.html
echo Opens the report in Microsoft Edge.
echo.
python "%~dp0generate_status_report.py" %*
set ERR=%ERRORLEVEL%
echo.
if not "%ERR%"=="0" (
  echo Script 4 finished with error code %ERR%.
  pause
  exit /b %ERR%
)
echo Script 4 finished.
pause
endlocal
