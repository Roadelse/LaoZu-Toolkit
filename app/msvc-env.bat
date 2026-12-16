@echo off
if defined LAOZU_VCVARS (
    call "%LAOZU_VCVARS%" || exit /b 1
    goto run
)
if defined CXX goto run
if /i "%VSCMD_ARG_TGT_ARCH%"=="x64" goto run
set "finder=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "vs="
if exist "%finder%" for /f "usebackq delims=" %%V in (`"%finder%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "vs=%%V"
if not defined vs (
    echo Install Visual Studio C++ Build Tools for x64 or set LAOZU_VCVARS or CXX. 1>&2
    echo Run python new_machine.py at repo root and set vcvars in the reported YAML file. 1>&2
    exit /b 1
)
call "%vs%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
:run
exit /b 0
