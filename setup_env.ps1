# ================================================================
# SCRIPT DE CONFIGURACIÓN PARA EL MONITOR DE SISTEMA (2.py)
# ================================================================

function Write-SetupHeader {
    param(
        [string]$Title,
        [string]$ColorCode
    )
    Write-Host "`n=============================================" -ForegroundColor $ColorCode
    Write-Host "  $($Title)" -ForegroundColor $ColorCode
    Write-Host "=============================================`n" -ForegroundColor $ColorCode
}

# ================================================================
# INICIO DE LA EJECUCIÓN DEL SETUP
# ================================================================

Write-SetupHeader -Title "🚀 CONFIGURACIÓN DEL ENTORNO PYTHON (.venv)" -ColorCode Cyan
Write-Host "Este script preparará el entorno virtual '.venv' e instalará las dependencias de 2.py." -ForegroundColor Yellow

# 1. CREAR EL ENTORNO VIRTUAL (.venv)
Write-SetupHeader -Title "[PASO 1/4] Creando el entorno virtual '.venv'..." -ColorCode Yellow

if (-not (Test-Path -Path ".venv\Scripts\python.exe")) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -Path ".venv\Scripts\pip.exe")) {
        Write-Error "🚨 ERROR al crear el entorno virtual '.venv'. Verifica que Python 3 esté instalado y en el PATH."
        exit 1
    }
    Write-Host "✅ Entorno virtual '.venv' creado correctamente." -ForegroundColor Green
} else {
    Write-Host "ℹ️ El entorno virtual '.venv' ya existe; se reutilizará." -ForegroundColor Cyan
}

# 2. INSTALAR DEPENDENCIAS DE 2.py
Write-SetupHeader -Title "[PASO 2/4] Instalando dependencias (customtkinter, psutil, nvidia-ml-py, pystray, pillow, HardwareMonitor)..." -ColorCode Yellow

& ".\.venv\Scripts\pip.exe" install customtkinter psutil nvidia-ml-py pystray pillow HardwareMonitor
if ($LASTEXITCODE -ne 0) {
    Write-Error "🚨 ERROR al instalar dependencias con pip. Revisa tu conexión a internet o los permisos."
    exit 1
}

Write-Host "✅ Dependencias instaladas correctamente." -ForegroundColor Green

# 3. VERIFICAR DRIVER PAWNIO (PARA TEMPERATURA CPU EN WINDOWS)
Write-SetupHeader -Title "[PASO 3/4] Verificando driver PawnIO para sensores de CPU..." -ColorCode Yellow

$pawnIoKey = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO"
if (Test-Path -Path $pawnIoKey) {
    Write-Host "✅ PawnIO ya está instalado." -ForegroundColor Green
} else {
    Write-Host "⚠️ PawnIO no detectado. Para leer temperatura real de CPU (ej. AMD Ryzen) sin apps externas, instálalo con:" -ForegroundColor Yellow
    Write-Host "   winget install PawnIO" -ForegroundColor Magenta
}

# 4. INSTRUCCIONES FINALES
Write-SetupHeader -Title "[PASO 4/4] FINALIZACIÓN Y USO" -ColorCode Green
Write-Host "✅ ¡SETUP COMPLETADO CON ÉXITO!" -ForegroundColor Green
Write-Host ""
Write-Host "📌 PRÓXIMOS PASOS:" -ForegroundColor Yellow
Write-Host "-----------------------------------------------------------" -ForegroundColor White
Write-Host "1. Activa el entorno virtual en PowerShell:" -ForegroundColor Cyan
Write-Host "   .\.venv\Scripts\Activate.ps1" -ForegroundColor Magenta
Write-Host ""
Write-Host "2. Ejecuta el monitor de sistema (solicitará UAC para leer temp. CPU vía PawnIO):" -ForegroundColor Cyan
Write-Host "   python 2.py" -ForegroundColor Magenta
