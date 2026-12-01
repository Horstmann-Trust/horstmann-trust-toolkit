@echo off
rem Build the shared Horstmann Trust Toolkit installer:
rem   1. three --onedir PyInstaller builds
rem   2. merge into dist_merged\HTToolkit (shared _internal payload)
rem   3. compile the Inno Setup installer -> installer_output\
setlocal
cd /d "%~dp0"

rem --noupx: UPX-packed binaries trigger antivirus false positives
python -m PyInstaller --noconfirm --clean --onedir --name StudbookQC ^
  --windowed --distpath dist_onedir ^
  --noupx --version-file ht_version.txt main.py || goto :fail
python -m PyInstaller --noconfirm --clean --onedir --name PedigreeGen ^
  --windowed --distpath dist_onedir ^
  --noupx --version-file ht_version.txt genetics_main.py || goto :fail
python -m PyInstaller --noconfirm --clean --onedir --name HTToolkit ^
  --windowed --distpath dist_onedir ^
  --noupx --version-file ht_version.txt toolkit_main.py || goto :fail

echo Merging into dist_merged\HTToolkit ...
if exist dist_merged rmdir /s /q dist_merged
mkdir dist_merged\HTToolkit
for %%A in (StudbookQC PedigreeGen HTToolkit) do (
  copy "dist_onedir\%%A\%%A.exe" dist_merged\HTToolkit\ >nul
  xcopy "dist_onedir\%%A\_internal" dist_merged\HTToolkit\_internal\ ^
    /E /I /Y /Q >nul
)

set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo Inno Setup not found - install via:
  echo   winget install --id JRSoftware.InnoSetup
  goto :fail
)
"%ISCC%" installer.iss || goto :fail

echo.
echo Done: installer_output\HTToolkit-*-setup.exe
pause
exit /b 0
:fail
echo BUILD FAILED
pause
exit /b 1
