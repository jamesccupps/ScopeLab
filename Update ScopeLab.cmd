@echo off
rem Update ScopeLab (install\windows\lab.ps1).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install\windows\lab.ps1" update
