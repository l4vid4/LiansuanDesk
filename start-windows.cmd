@echo off
setlocal
pushd "%~dp0" || exit /b 1
python -c "import sys,ssl; assert sys.version_info[:2]==(3,13) and sys.maxsize>2**32 and getattr(ssl,'HAS_PSK',False)" >nul 2>&1
if errorlevel 1 (
  echo Install 64-bit CPython 3.13 with pip and add python to PATH.
  goto failed
)
if not exist "build\deps\embed.zip" goto prepare
if not exist "llama\ggml-cuda.dll" goto prepare
if not exist "build\deps\wheels\pyside6_addons-*.whl" goto prepare
goto build
:prepare
python -X utf8 prepare.py windows
if errorlevel 1 goto failed
:build
python -X utf8 build.py
if errorlevel 1 goto failed
python -X utf8 -c "import os; os.startfile('\u5e94\u7528\\\u8054\u7b97\u53f0.exe')"
if errorlevel 1 goto failed
popd
exit /b 0
:failed
echo Setup failed. Read the error above and see README.md.
popd
pause
exit /b 1
