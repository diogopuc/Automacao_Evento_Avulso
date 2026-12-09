@echo off
setlocal
pushd "%~dp0desenvolvimento" || exit /b 1
set "WEB_PYTHON=%~dp0desenvolvimento\.venv\Scripts\python.exe"
if exist "%WEB_PYTHON%" goto local_python
set "WEB_PYTHON=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if exist "%WEB_PYTHON%" goto local_python
where py >nul 2>&1
if not errorlevel 1 (
    py -m app.web --open %*
    goto finish
)
where python >nul 2>&1
if not errorlevel 1 (
    python -m app.web --open %*
    goto finish
)
echo Python 3.11 ou superior precisa estar instalado. Consulte documentacao\README.md.
popd
pause
exit /b 1

:local_python
"%WEB_PYTHON%" -m app.web --open %*

:finish
set "WEB_EXIT=%ERRORLEVEL%"
popd
if not "%WEB_EXIT%"=="0" pause
exit /b %WEB_EXIT%
