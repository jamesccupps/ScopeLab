@echo off
rem Starts llama.cpp's own server for ScopeLab ("Local (llama.cpp)"), with the models in models.ini.
rem Put this file and models.ini in the folder where you unpacked llama.cpp (llama-server.exe), then double-click it.
rem It listens on this computer only (127.0.0.1:8080). Close this window to stop it.
title llama.cpp server - 127.0.0.1:8080 - close this window to stop it
cd /d "%~dp0"
if not exist models.ini (echo models.ini is missing: copy models.example.ini to models.ini and edit it. & pause & exit /b 1)
llama-server.exe --models-preset models.ini --models-max 1 --host 127.0.0.1 --port 8080
pause
