@echo off
chcp 65001 >nul
title Tunel QalyWork
cd /d "%~dp0"

call :buscar
if not defined CF (
  echo No se encontro cloudflared. Instalandolo con winget...
  echo Si te pide aceptar condiciones, escribe Y y presiona Enter.
  echo.
  winget install --id Cloudflare.cloudflared -e
  call :buscar
)
if not defined CF (
  echo.
  echo No se pudo instalar cloudflared. Descargalo desde:
  echo https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/
  pause
  exit /b 1
)

echo.
echo ============================================================
echo  Recuerda: la app debe estar corriendo (python app.py).
echo  Copia el enlace https://....trycloudflare.com que aparece
echo  abajo y pasaselo a tus companeros.
echo  Para cerrar el tunel: Ctrl + C o cierra esta ventana.
echo ============================================================
echo.
"%CF%" tunnel --url http://localhost:8080
pause
exit /b 0

:buscar
set "CF="
for /f "delims=" %%i in ('where cloudflared 2^>nul') do if not defined CF set "CF=%%i"
if not defined CF if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe" set "CF=%LOCALAPPDATA%\Microsoft\WinGet\Links\cloudflared.exe"
if not defined CF if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
if not defined CF if exist "%ProgramFiles%\cloudflared\cloudflared.exe" set "CF=%ProgramFiles%\cloudflared\cloudflared.exe"
if not defined CF for /f "delims=" %%i in ('dir /s /b "%LOCALAPPDATA%\Microsoft\WinGet\Packages\cloudflared.exe" 2^>nul') do if not defined CF set "CF=%%i"
exit /b 0
