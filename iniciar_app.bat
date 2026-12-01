@echo off
chcp 65001 > nul
title App Abogado Ecuador - Lanzador Local

echo ============================================================
echo   APP ABOGADO ECUADOR - INICIANDO ENTORNO LEGALTECH
echo ============================================================
echo.

REM 1. Verificar entorno virtual Python en backend
if not exist "backend\.venv\Scripts\python.exe" (
    echo [1/4] Creando entorno virtual Python en backend\.venv...
    python -m venv backend\.venv
    if errorlevel 1 (
        echo ERROR: No se pudo crear el entorno virtual. Verifica que Python 3.11+ este instalado.
        pause
        exit /b 1
    )
)

echo [1/4] Verificando dependencias del backend...
call backend\.venv\Scripts\activate.bat
pip install -q -r backend\requirements.txt
if errorlevel 1 (
    echo ERROR: Fallo la instalacion de dependencias de Python.
    pause
    exit /b 1
)

REM 2. Copiar .env si no existe
if not exist "backend\.env" (
    if exist "backend\.env.example" (
        copy "backend\.env.example" "backend\.env" > nul
        echo AVISO: Se creo backend\.env desde .env.example. Configura GEMINI_API_KEY y TAVILY_API_KEY para modo en vivo.
    )
)

REM 3. Asegurar creacion de tablas en la base de datos
echo [2/4] Inicializando base de datos y tablas...
pushd backend
..\backend\.venv\Scripts\python.exe -m app.db.init_db
if errorlevel 1 (
    echo ERROR: No se pudo inicializar la base de datos.
    popd
    pause
    exit /b 1
)
popd

REM 4. Verificar dependencias del frontend
echo [3/4] Verificando dependencias del frontend...
if not exist "frontend\.env.local" (
    if exist "frontend\.env.local.example" (
        copy "frontend\.env.local.example" "frontend\.env.local" > nul
    )
)
if not exist "frontend\node_modules" (
    echo Instalando paquetes npm en frontend...
    pushd frontend
    call npm install
    popd
)

REM 5. Iniciar backend (8000) y frontend (3000) en consolas persistentes
echo [4/4] Iniciando servidores (Backend :8000 y Frontend :3000)...
start "Backend FastAPI - App Abogado Ecuador" cmd /k "cd /d %~dp0backend && .venv\Scripts\activate.bat && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000"
start "Frontend Next.js - App Abogado Ecuador" cmd /k "cd /d %~dp0frontend && npm run dev"

timeout /t 4 /nobreak > nul
start http://localhost:3000

echo.
echo Servidores iniciados. Abriendo http://localhost:3000 en tu navegador...
echo.
