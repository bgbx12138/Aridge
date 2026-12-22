@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "python=%~dp0runtime\python.exe"
set "launcher="
if exist "%python%" goto run
for %%I in (py.exe) do set "python=%%~$PATH:I"
if not defined python goto system
"%python%" -3 -E -s -B -c "import sys;sys.exit(sys.version_info < (3,9))" >nul 2>&1
if errorlevel 1 goto system
set "launcher=-3"
goto run

:system
for %%I in (python.exe) do set "python=%%~$PATH:I"
if not defined python goto missing
if /i "%python%"=="%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe" goto missing
"%python%" -E -s -B -c "import sys;sys.exit(sys.version_info < (3,9))" >nul 2>&1
if errorlevel 1 goto missing

:run
"%python%" %launcher% -E -s -B -X utf8 "%~dp0install.py" %*
set "result=%errorlevel%"
goto finish

:missing
for /f "tokens=2 delims=:" %%C in ('chcp') do set "oldcp=%%C"
chcp 65001 >nul
echo Extract the entire Windows x64 ZIP or install Python 3.9 or later.
echo 请完整解压带有 runtime 目录的安装包，或安装 Python 3.9 及以上版本。
if defined oldcp chcp %oldcp% >nul
set "result=1"

:finish
if "%~1"=="" pause
exit /b %result%
