@echo off
setlocal
REM Rebuild 64-bit bin\meshoptimizer.dll from https://github.com/zeux/meshoptimizer
set "ROOT=%~dp0.."
set "TMPDIR=%TEMP%\meshopt_build_%RANDOM%"

for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSDIR=%%i"
if not defined VSDIR (
    echo [ERROR] Visual Studio C++ Build Tools not found.
    exit /b 1
)

call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
git clone --depth 1 https://github.com/zeux/meshoptimizer.git "%TMPDIR%" || exit /b 1
pushd "%TMPDIR%"
cl /nologo /O2 /EHsc /LD /DMESHOPTIMIZER_API=__declspec(dllexport) src\*.cpp /Fe:meshoptimizer.dll || (popd & exit /b 1)
copy /Y meshoptimizer.dll "%ROOT%\bin\meshoptimizer.dll" >nul
popd
rmdir /S /Q "%TMPDIR%"
echo [OK] Rebuilt %ROOT%\bin\meshoptimizer.dll
