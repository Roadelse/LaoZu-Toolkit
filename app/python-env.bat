@echo off
if not defined LAOZU_PYTHON set "LAOZU_PYTHON=%~dp0..\.local\windows\venv\Scripts\python.exe"
if not exist "%LAOZU_PYTHON%" (
    echo Set up Python 3.13 as described in README.md or set LAOZU_PYTHON. 1>&2
    echo Run python new_machine.py at repo root and set python in the reported YAML file. 1>&2
    exit /b 1
)
for %%P in ("%LAOZU_PYTHON%") do set "LAOZU_PYTHON=%%~fP"
cd /d "%~dp0.." || exit /b 1
exit /b 0
