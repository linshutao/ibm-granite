@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONDONTWRITEBYTECODE=1"
set "ERRORLEVEL="
set "ROOT_DIR=%~dp0"
set "PYTHON_EXE=%ROOT_DIR%.venv\Scripts\python.exe"
set "PARAM_FILE=%ROOT_DIR%manual_forecast.py"
set "EXIT_CODE=1"
set "NO_PAUSE="
set "INVALID_ARGUMENT="

:parse_args
if "%~1"=="" goto check_args
if /i "%~1"=="--no-pause" goto no_pause
set "INVALID_ARGUMENT=1"
shift
goto parse_args

:no_pause
set "NO_PAUSE=1"
shift
goto parse_args

:check_args
if defined INVALID_ARGUMENT goto invalid_argument
if not exist "%PYTHON_EXE%" goto missing_python
if not exist "%PARAM_FILE%" goto missing_params
pushd "%ROOT_DIR%" >nul
if errorlevel 1 goto invalid_root
"%PYTHON_EXE%" "%PARAM_FILE%"
set "EXIT_CODE=%ERRORLEVEL%"
popd
goto finish

:invalid_argument
>&2 echo ERROR: Unsupported argument. Only --no-pause is supported.
goto finish

:missing_python
>&2 echo ERROR: Project virtual environment Python was not found:
>&2 echo "%PYTHON_EXE%"
>&2 echo ERROR: Use the existing project environment; global Python is not used.
goto finish

:missing_params
>&2 echo ERROR: Required parameter file was not found:
>&2 echo "%PARAM_FILE%"
goto finish

:invalid_root
>&2 echo ERROR: Cannot access the project directory:
>&2 echo "%ROOT_DIR%"
goto finish

:finish
if not defined NO_PAUSE pause
endlocal & exit /b %EXIT_CODE%
