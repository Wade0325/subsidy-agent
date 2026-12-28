@echo off
rem Keep this file ASCII-only: cmd misreads the line after one that has multi-byte characters and runs the rest as
rem commands
setlocal
echo Looking for Python 3.12 to 3.14 (Windows may download Python 3.14 now if no Python is installed)...
for %%v in (3.14 3.13 3.12) do (
  py -%%v -c "" >nul 2>nul
  if not errorlevel 1 (
    py -%%v -X utf8 "%~dp0start.py" %*
    exit /b
  )
)
python -c "" >nul 2>nul
if not errorlevel 1 (
  python -X utf8 "%~dp0start.py" %*
  exit /b
)
echo Python was not found. Install Python 3.14 from https://www.python.org/downloads/latest/python3.14/
echo and run this file again.
pause
exit /b 1
