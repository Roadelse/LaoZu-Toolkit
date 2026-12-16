@echo off
setlocal
if not "%LAOZU_ENV_LOADED%"=="win32" if exist "%~dp0..\..\.local\environment\win32\*.yaml" "%~dp0..\with-env.bat" "%~f0" %*
call "%~dp0..\python-env.bat" || exit /b 1
if "%~1"=="--build" goto build
if "%~1"=="--build-only" goto build
goto preview
:build
"%LAOZU_PYTHON%" -X utf8 app\backpack-static\scripts\build.py || exit /b 1
if "%~1"=="--build-only" exit /b 0
shift /1
:preview
if not exist "app\backpack-static\dist\index.html" (
    echo Run app\backpack-static\start.bat --build first. 1>&2
    exit /b 1
)
set "port=%~1"
if not defined port set "port=8784"
"%LAOZU_PYTHON%" -u -m http.server "%port%" --bind 127.0.0.1 --directory app\backpack-static\dist
