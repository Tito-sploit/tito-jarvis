@echo off
REM Build the Windows app folder and zip. Run from the repository root.
REM   build\build_windows.bat
setlocal
python -m pip install --quiet --upgrade pyinstaller
if errorlevel 1 goto :fail
python -m PyInstaller --noconfirm --clean build\pyinstaller.spec
if errorlevel 1 goto :fail
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\TitoJarvis\*' -DestinationPath 'dist\TitoJarvis-windows-x64.zip'"
if errorlevel 1 goto :fail
echo.
echo built dist\TitoJarvis\TitoJarvis.exe and dist\TitoJarvis-windows-x64.zip
goto :eof

:fail
echo build failed
exit /b 1
