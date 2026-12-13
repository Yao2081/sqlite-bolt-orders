@echo off
setlocal
pushd "%~dp0"
wsl.exe --distribution Ubuntu-24.04 --exec python3 scripts/local.py %*
set "code=%ERRORLEVEL%"
popd
exit /b %code%
