@echo off
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (set "PY=python") else (set "PY=py")
%PY% --version
if errorlevel 1 (
 echo Instala Python 3.10 o superior y vuelve a ejecutar este archivo.
 pause
 exit /b 1
)
%PY% app.py setup
if errorlevel 1 (
 pause
 exit /b 1
)
echo Abre http://127.0.0.1:8080/ en tu navegador.
echo Para abrirla desde el celular, cierra esta ventana y ejecuta: %PY% app.py --red
%PY% app.py
pause
