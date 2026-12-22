@echo off
setlocal
title Crash Analyzer
rem Runs crash_analyzer.ps1 (in the same folder) with administrator rights and the interactive menu.
rem For a single-file copy to give to other people, use: python build_standalone.py  (creates dist\CrashAnalyzer.bat)
set "CRASHBAT=%~f0"
set "CRASHARGS=%*"
set "CRASHPS=%~dp0crash_analyzer.ps1"

%SystemRoot%\System32\fltmc.exe >nul 2>&1
if errorlevel 1 (
  echo Servono i permessi di amministratore: accetta la richiesta di Windows...
  echo Administrator rights are required: please accept the Windows prompt...
  %SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -Command "$q=[string][char]34; Start-Process -FilePath ([Environment]::SystemDirectory+'\cmd.exe') -Verb RunAs -ArgumentList ('/c '+$q+$q+$env:CRASHBAT+$q+' '+$env:CRASHARGS+$q)"
  exit /b
)

%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%CRASHPS%" %*
echo.
pause
