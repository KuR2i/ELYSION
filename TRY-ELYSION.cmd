@echo off
setlocal
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 goto python
py -3 "%~dp0try_elysion.py"
goto done
:python
where python >nul 2>&1
if errorlevel 1 goto missing
python "%~dp0try_elysion.py"
goto done
:missing
echo Python 3.10 or newer is required. See https://www.python.org/downloads/
pause
exit /b 2
:done
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
