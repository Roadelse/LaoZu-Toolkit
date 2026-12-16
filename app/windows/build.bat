@echo off
setlocal
if not "%LAOZU_ENV_LOADED%"=="win32" if exist "%~dp0..\..\.local\environment\win32\*.yaml" "%~dp0..\with-env.bat" "%~f0" %*
if not defined LAOZU_PACK_PYTHON set "LAOZU_PACK_PYTHON=%~dp0..\..\.local\windows\pack\Scripts\python.exe"
call "%~dp0..\msvc-env.bat" || exit /b 1
"%LAOZU_PACK_PYTHON%" -I -X utf8 "%~dp0build.py" %*
exit /b %errorlevel%
