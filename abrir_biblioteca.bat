@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Iniciando Mi Libroteca en http://127.0.0.1:8765 ...
python app\server.py
pause
