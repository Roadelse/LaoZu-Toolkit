@echo off
setlocal
if not exist "%~dp0..\.local\environment\win32\*.yaml" goto direct
for %%P in ("%LAOZU_PYTHON%" "%~dp0..\.local\windows\venv\Scripts\python.exe" "%~dp0..\.local\windows\pack\Scripts\python.exe" "%LAOZU_PACK_PYTHON%") do if exist "%%~P" (
    set "bootstrap=%%~P"
    goto load
)
where.exe python.exe >nul 2>&1 && (
    set "bootstrap=python"
    goto load
)
where.exe uv.exe >nul 2>&1 || (
    echo Install Python with PyYAML or uv to load the machine YAML. 1>&2
    exit /b 1
)
uv run --no-project --with PyYAML python -I -X utf8 "%~dp0dev_env.py" %*
exit /b %errorlevel%
:load
"%bootstrap%" -I -X utf8 "%~dp0dev_env.py" %*
exit /b %errorlevel%
:direct
%*
exit /b %errorlevel%
