@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
where py >nul 2>nul && (py -3 -u national_vision_service.py %*) || (python -u national_vision_service.py %*)
pause
