@echo off
setlocal
if not "%LAOZU_ENV_LOADED%"=="win32" if exist "%~dp0..\..\.local\environment\win32\*.yaml" "%~dp0..\with-env.bat" "%~f0" %*
call "%~dp0..\python-env.bat" || exit /b 1
node app\web-static\scripts\assemble.mjs --ensure-backpack --if-changed || exit /b 1
set "port=%~1"
if not defined port set "port=8782"
node app\web-static\scripts\serve.mjs "%port%"
