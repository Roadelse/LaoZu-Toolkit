@echo off
setlocal
if not "%LAOZU_ENV_LOADED%"=="win32" if exist "%~dp0..\..\.local\environment\win32\*.yaml" "%~dp0..\with-env.bat" "%~f0" %*
call "%~dp0..\python-env.bat" || exit /b 1
node app\acoppo-static\vendor-build\prepare.mjs || exit /b 1
"%LAOZU_PYTHON%" -E -s -X utf8 -m app.acoppo_assets --output app\acoppo-static || exit /b 1
set "port=%~1"
if not defined port set "port=8783"
"%LAOZU_PYTHON%" -u -m http.server "%port%" --bind 127.0.0.1 --directory app\acoppo-static
