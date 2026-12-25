@echo off
rem Double-click to see how many ElevenLabs credits you have left.
title ElevenLabs credits
cd /d "%~dp0"
set "PY="
for %%P in (py python) do if not defined PY %%P --version >nul 2>nul && set "PY=%%P"
if not defined PY (
  echo Python is not installed. Get it from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)

:loop
cls
%PY% eleven.py credits
echo.
echo   Press any key to refresh, or close this window.
pause >nul
goto loop
