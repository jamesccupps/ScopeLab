@echo off
rem Installs ScopeLab: WSL 2, Docker Desktop and Ollama if missing, then the lab itself. Safe to run again.
rem Guide: docs\install-windows.md
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install\windows\install.ps1" %*
