@echo off
setlocal
cd /d "%~dp0.."

echo [1/3] Siapkan virtual environment dan dependensi CPU-only
if not exist ".venv-desktop" python -m venv .venv-desktop
call .venv-desktop\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements-desktop.txt
if errorlevel 1 goto :gagal

echo [2/3] PyInstaller onedir
python -m PyInstaller --noconfirm --clean desktop\RailwayCrossingAI.spec
if errorlevel 1 goto :gagal

echo [3/3] Inno Setup
if not exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" goto :tanpa_inno
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" desktop\setup.iss
if errorlevel 1 goto :gagal
echo Selesai: dist\installer\RailwayCrossingAI-Setup-v1.4.4.exe
exit /b 0

:tanpa_inno
echo Inno Setup belum terpasang. Hasil PyInstaller ada di dist\RailwayCrossingAI.
exit /b 1

:gagal
echo Build gagal.
exit /b 1
