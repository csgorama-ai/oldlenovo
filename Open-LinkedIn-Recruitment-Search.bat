@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Open-LinkedIn-Recruitment-Search.ps1"
if errorlevel 1 (
  echo.
  echo If Edge path is incorrect, edit the $EdgePath variable near the top of the PS1 file.
  pause
)
endlocal
