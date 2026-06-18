@echo off
setlocal

cd /d "%~dp0\.."

set "APP_NAME=ComputeLayerRuntime"
set "LLAMACPP_SOURCE=%~1"

if "%LLAMACPP_SOURCE%"=="" (
  set "LLAMACPP_SOURCE=%USERPROFILE%\Desktop\llamacpp_local_model_run"
)

if not exist "%LLAMACPP_SOURCE%\Windows\llama-server.exe" (
  echo llama-server.exe not found.
  echo Expected: "%LLAMACPP_SOURCE%\Windows\llama-server.exe"
  echo Usage: scripts\build_windows.bat C:\path\to\llamacpp_local_model_run
  exit /b 1
)

python -m pip show pyinstaller >nul 2>nul
if errorlevel 1 (
  python -m pip install pyinstaller
  if errorlevel 1 exit /b 1
)

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist "%APP_NAME%.spec" del "%APP_NAME%.spec"

python -m PyInstaller ^
  --name "%APP_NAME%" ^
  --onedir ^
  --clean ^
  --noconfirm ^
  --console ^
  --add-data "web;web" ^
  --add-data "%LLAMACPP_SOURCE%;llamacpp" ^
  server.py

if errorlevel 1 exit /b 1

if not exist "dist\%APP_NAME%\data" mkdir "dist\%APP_NAME%\data"

echo.
echo Built: dist\%APP_NAME%\%APP_NAME%.exe
echo Copy the whole dist\%APP_NAME% folder to the Windows test machine.
echo Run %APP_NAME%.exe and open http://127.0.0.1:8716

endlocal
