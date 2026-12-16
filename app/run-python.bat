@echo off
setlocal
if not "%LAOZU_ENV_LOADED%"=="win32" if exist "%~dp0..\.local\environment\win32\*.yaml" "%~dp0with-env.bat" "%~f0" %*
call "%~dp0python-env.bat" || exit /b 1
call "%~dp0msvc-env.bat" || exit /b 1
"%LAOZU_PYTHON%" -E -s -X utf8 -m %*
exit /b %errorlevel%
