@echo off
rem Build all companion apps (single file, no console window)
rem --noupx: UPX-packed binaries trigger antivirus false positives
rem --version-file: version metadata improves AV reputation
python -m PyInstaller --noconfirm --clean ^
  --name StudbookQC ^
  --windowed ^
  --onefile ^
  --noupx --version-file ht_version.txt ^
  main.py
python -m PyInstaller --noconfirm --clean ^
  --name PedigreeGen ^
  --windowed ^
  --onefile ^
  --noupx --version-file ht_version.txt ^
  genetics_main.py
python -m PyInstaller --noconfirm --clean ^
  --name HTToolkit ^
  --windowed ^
  --onefile ^
  --noupx --version-file ht_version.txt ^
  toolkit_main.py
echo.
echo Done. Output: dist\StudbookQC.exe, dist\PedigreeGen.exe, dist\HTToolkit.exe
pause
