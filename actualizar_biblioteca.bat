@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Actualizando biblioteca (Goodreads + Kobo + Google Play Libros + Calibre)...
python pipeline\run_all.py
echo.
echo Actualizacion completada.
pause
