@echo off
rem Starts ImageTwins on Windows (double-click this file).
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  echo Python 3 is not installed. Get it from https://www.python.org/downloads/
  echo ^(tick "Add python.exe to PATH" during setup^), then double-click this file again.
  pause
  exit /b 1
)
%PY% -c "import PIL, numpy" >nul 2>nul
if errorlevel 1 (
  echo Installing the two required packages ^(Pillow, numpy^) ...
  %PY% -m pip install --user pillow numpy
)
rem pythonw/pyw runs without a console window
where pyw >nul 2>nul && (start "" pyw imagetwins.py & exit /b 0)
start "" %PY% imagetwins.py
