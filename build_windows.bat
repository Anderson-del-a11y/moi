@echo off
pip install pygame pyinstaller
pyinstaller Echecs.spec
echo.
echo Termine : dist\Echecs.exe
pause
