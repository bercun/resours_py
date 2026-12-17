# ================================================================
# SCRIPT DE CONFIGURACIÓN PARA EL MONITOR DE SISTEMA (VERSION ROBUSTA)
# IMPORTANTE: Debe ejecutarse desde PowerShell como Administrador.
# ================================================================

function Write-SetupHeader {
    param(
        [string]$Title, 
        [string]$ColorCode
    )
    Write-Host "`n`n=============================================" -ForegroundColor $ColorCode
    Write-Host "  $($Title)" -ForegroundColor $ColorCode
    Write-Host "=============================================`n" -ForegroundColor $ColorCode
}

function CheckScriptStatus {
    param(
        [string]$StepName, 
        [switch]$Passed
    )
    if (-not $Passed) {
        Write-Error ("❌ FALTA CRÍTICA: El paso '$StepName' falló. Por favor, revisa el error anterior antes de continuar.")
        exit 1 # Sale del script inmediatamente si falla un paso crítico
    } else {
        Write-Host "✅ ÉXITO en el paso '$StepName'." -ForegroundColor Green
    }
}

# ================================================================
# INICIO DE LA EJECUCIÓN DEL SETUP
# ================================================================

Write-SetupHeader -Title "🚀 SISTEMA DE CONFIGURACIÓN PYTHON" -ColorCode Cyan
Write-Host "-----------------------------------------------------------" -ForegroundColor White
Write-Host "Este script preparará tu entorno virtual y las librerías." -ForegroundColor Yellow


# 1. CREAR EL ENTORNO VIRTUAL (venv)
Write-SetupHeader -Title "[PASO 1/3] Creando el entorno virtual 'venv'..." -ColorCode Yellow
try {
    python -m venv venv | Out-Null # Capturamos la salida para que no ensucie la consola
}
catch {
    Write-Error "🚨 ERROR al crear el entorno virtual. ¿Tienes Python instalado? Asegúrate de que 'python' esté en tu PATH."
    # Si falla, salimos inmediatamente.
    exit 1 
}

# Verificar si se creó la carpeta venv antes de seguir
if (-not (Test-Path -Path "venv\Scripts")) {
    Write-Error "❌ ERROR FATAL: La carpeta 'venv\Scripts' no fue encontrada después de intentar crearlo. Deteniendo el setup."
    exit 1
}


# 2. INSTALAR DEPENDENCIAS DE LIBRERÍAS (psutil y wmi)
Write-SetupHeader -Title "[PASO 2/3] Instalando librerías necesarias (psutil, wmi)..." -ColorCode Yellow

try {
    # Usamos & para llamar al ejecutable de pip dentro del venv
    & "venv\Scripts\pip.exe" install psutil wmi | Out-Null
}
catch {
    Write-Error "🚨 ERROR al instalar dependencias (PIP). Revisa permisos de Administrador o la conexión a internet."
    # Si falla, salimos inmediatamente.
    exit 1 
}

# --- Manejo de Activación y Ejecución ---
Write-SetupHeader -Title "[PASO 3/3] FINALIZACIÓN Y ACTIVACIÓN MANUAL" -ColorCode Green
Write-Host "-----------------------------------------------------------" -ForegroundColor White
Write-Host "✅ ¡SETUP COMPLETADO CON ÉXITO!" -ForegroundColor Green
Write-Host ""

# NOTA IMPORTANTE: La modificación automática del PATH es extremadamente compleja y poco confiable en PowerShell scripts.
# Por seguridad, eliminaremos la lógica de PATH e instruiremos al usuario para que active manualmente.

Write-Host "=============================================" -ForegroundColor Cyan
Write-Host "✅ ¡SETUP TERMINADO CORRECTAMENTE!" -ForegroundColor Green
Write-Host "=============================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "🚨 PRÓXIMOS PASOS (Manejo Manual del Entorno):" -ForegroundColor Yellow
Write-Host "-----------------------------------------------------------" -ForegroundColor White
# Instrucción de activación explícita y segura:
Write-Host "1. Activa el entorno en la terminal:" -ForegroundColor Cyan
Write-Host "   & 'venv\Scripts\Activate.ps1'" -ForegroundColor Magenta 
Write-Host ""
Write-Host "2. Ejecuta el monitor con el siguiente comando:" -ForegroundColor Cyan
Write-Host "   python system_monitor.py" -ForegroundColor Magenta
