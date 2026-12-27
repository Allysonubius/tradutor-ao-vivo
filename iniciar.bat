@echo off
cd /d "%~dp0"
if exist ".venv\pronto" goto abrir
echo Preparando o tradutor pela primeira vez...
py -3.12 -m venv .venv || goto erro
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro
echo ok> ".venv\pronto"
:abrir
start "" ".venv\Scripts\pythonw.exe" tradutor.py
exit /b 0
:erro
echo Falha na instalacao. Verifique a internet e o Python 3.12.
pause
exit /b 1
