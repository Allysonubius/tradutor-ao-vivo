@echo off
setlocal
cd /d "%~dp0"
set "SAIDA=%TEMP%\tradutor-build"
rem PATH limpo: outros programas trazem uma msvcp140.dll antiga que derruba o .exe.
set "PATH=%SystemRoot%\System32;%SystemRoot%"
".venv\Scripts\python.exe" -m pip install -q pyinstaller || exit /b 1
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --windowed --name TradutorAoVivo --collect-data faster_whisper --collect-data customtkinter --collect-data onnx_asr --copy-metadata onnx-asr --collect-data py3langid --hidden-import py3langid --distpath "%SAIDA%\dist" --workpath "%SAIDA%" --specpath "%SAIDA%" tradutor.py || exit /b 1
if not exist .dist mkdir .dist
move /y "%SAIDA%\dist\TradutorAoVivo.exe" .dist\ || (echo Feche o Tradutor ao vivo e rode de novo. & exit /b 2)
