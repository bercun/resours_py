# 💻 Análisis Detallado del Código y Guía de Uso

Este documento describe la arquitectura del monitor de sistema del proyecto, cómo activar el entorno virtual y cómo funciona la lectura de temperatura de CPU y GPU junto al reloj de Windows.

---

## 📁 Estructura del Proyecto

* `2.py`: Monitor de sistema flotante en modo oscuro (`customtkinter`, `psutil`, `nvidia-ml-py`/`pynvml`, `HardwareMonitor`), con lector multi-fuente de temperatura CPU (`CpuTemperatureReader`), elevación UAC automática para `PawnIO`, **dos íconos independientes de temperatura (`CPU` y `GPU`) en la bandeja del sistema** (`pystray` + `Pillow`) y fijado automático en Windows 11 (`winreg`).
* `setup_env.ps1`: Script de PowerShell para crear el entorno virtual `.venv`, instalar todas las dependencias de `2.py` y comprobar el driver `PawnIO`.
* `README.md`: Descripción funcional de la lógica de promoción en el Registro de Windows.
* `.venv/`: Entorno virtual de Python listo para ejecutar `2.py`.

---

## 📄 `2.py` (Monitor de Sistema Flotante + Temperaturas en Bandeja)

Implementa un widget flotante minimalista en modo oscuro (`#121212`) sin barra de título (`overrideredirect(True)`), con barras de progreso dinámicas y dos íconos en vivo junto al reloj de Windows.

### Dependencias Opcionales
* **GPU NVIDIA (`HAS_NVML`)**: Importa `pynvml` (provisto por `nvidia-ml-py`). Si no está disponible, GPU/VRAM muestran `"N/A"`.
* **Bandeja del Sistema (`HAS_TRAY`)**: Importa `pystray` y `PIL` (`Image`, `ImageDraw`, `ImageFont`). Si faltan, el widget funciona normalmente sin íconos junto al reloj.
* **Sensores CPU (`HAS_HWMON_PKG` / `HAS_WIN32COM`)**: Usa `HardwareMonitor` (`LibreHardwareMonitorLib` + `PawnIO`) de forma independiente cuando corre como Administrador, y también soporta `AIDA64` Shared Memory y `LibreHardwareMonitor`/`OpenHardwareMonitor` vía WMI (`win32com.client`).

### Clase `CpuTemperatureReader` (Lector Multi-Fuente de Temperatura CPU)
Windows no expone la temperatura real de procesadores modernos (como AMD Ryzen) mediante `psutil`, y las zonas ACPI genéricas en placas de escritorio suelen devolver valores constantes falsos. Por eso `2.py` consulta automáticamente tres fuentes reales en orden de prioridad:

1. **`HardwareMonitor` integrado (`LibreHardwareMonitorLib` + `PawnIO`)**: Lee directamente el sensor real del procesador (por ejemplo, `Core (Tctl/Tdie)` en AMD Ryzen o `CPU Package` en Intel) **sin necesidad de abrir ninguna aplicación externa**. Requiere privilegios de Administrador para comunicarse con el driver `PawnIO`.
2. **AIDA64 Shared Memory (`AIDA64_SensorValues`)**: Lee el bloque XML en memoria compartida mediante Win32 `OpenFileMappingW` / `MapViewOfFile` (sin permisos de Administrador).
3. **LibreHardwareMonitor / OpenHardwareMonitor (WMI)**: Se conecta a `root\LibreHardwareMonitor` o `root\OpenHardwareMonitor` (cacheando la conexión y reintentando solo cada 5 segundos si no está abierto, sin permisos de Administrador en Python).

Si ninguna fuente está activa, devuelve `None` (mostrando `--` en gris) sin bloquear la interfaz ni mostrar lecturas falsas.

### Elevación UAC Automática (`_relaunch_elevated_if_needed`)
* Al ejecutar `python 2.py` desde una terminal normal, si `HardwareMonitor` está instalado y no hay permisos de Administrador (ni AIDA64 activo), el script solicita elevación UAC automáticamente mediante `ShellExecuteW(..., "runas", ...)` y relanza la aplicación con `pythonw.exe` (sin dejar una consola extra abierta).
* Parámetros opcionales de línea de comandos:
  * `--no-elevate`: Omite la solicitud UAC (útil si usas AIDA64/LibreHardwareMonitor o solo quieres métricas de GPU/CPU%/RAM).
  * `--console`: Mantiene visible la consola de `python.exe` al elevar para ver los logs.

### Clase `SystemMonitorApp(ctk.CTk)`
* **Ventana y Controles**:
  * Ventana flotante fija de `450x360+50+50` sin bordes.
  * `_start_drag` y `_do_drag`: Arrastre con clic izquierdo sostenido (`<ButtonPress-1>` y `<B1-Motion>`).
  * `<Button-3>`: Cierra la aplicación con clic derecho llamando a `_on_closing()`.
* **Interfaz (`_setup_ui`)**:
  * Muestra 4 bloques compactos con barra de progreso (`CTkProgressBar`):
    * **CPU**: uso `%` + temperatura (`°C`), con conteo de núcleos físicos en el título.
    * **Memoria RAM**: GB usados / totales.
    * **GPU**: uso `%` + temperatura (`°C`), con el modelo de GPU en el título.
    * **VRAM**: MB usados / totales.
* **Umbrales de Color**:
  * **Uso (`_determine_color`)**: Verde (`#4CAF50`) si `< 50%`, Ámbar (`#FFC107`) si `< 85%`, Rojo (`#EF5350`) si `>= 85%`.
  * **Temperatura (`_determine_temp_color`)**: Gris (`#9E9E9E`) si no hay lectura, Verde (`#4CAF50`) si `< 60 °C`, Ámbar (`#FFC107`) si `< 80 °C`, Rojo (`#EF5350`) si `>= 80 °C`.
* **Limpieza (`_on_closing`)**:
  * Detiene ambos íconos de bandeja, cierra `CpuTemperatureReader` (`HardwareMonitor` / COM), libera NVML (`nvmlShutdown`) y destruye la ventana.

### 📜 Dos Íconos en Bandeja y Promotor en Windows 11 (`winreg`)
* `_init_tray_icons()` y `_render_temp_tray_image()`: Crean **dos íconos separados** de 64×64 px con fondo oscuro redondeado:
  * **Ícono CPU**: etiqueta superior `CPU` en celeste (`#4FC3F7`) + temperatura en grande con color térmico.
  * **Ícono GPU**: etiqueta superior `GPU` en lila (`#C084FC`) + temperatura en grande con color térmico.
* **Caché de redibujado**: `_update_tray()` guarda la última temperatura y tooltip por ícono para evitar regenerar archivos `.ico` si el valor no cambió.
* `_promote_tray_icons()`: Se ejecuta a los 3 s y 7 s del arranque. Recorre `HKEY_CURRENT_USER\Control Panel\NotifyIconSettings` y fija (`IsPromoted = 1`) los íconos de `python` / `pythonw` cuyo `InitialTooltip` comience por `"CPU"`, `"GPU"` o `"System Monitor"`, dejándolos visibles junto al reloj de Windows 11 fuera del menú oculto (`^`).

---

## 🛠️ `setup_env.ps1` (Script de Configuración)

Script de PowerShell para automatizar la preparación del entorno virtual `.venv`:
1. Crea `.venv` con `python -m venv .venv` (o lo reutiliza si ya existe).
2. Instala `customtkinter`, `psutil`, `nvidia-ml-py`, `pystray`, `pillow` y `HardwareMonitor` dentro de `.venv`.
3. Verifica si el driver `PawnIO` está instalado e indica el comando `winget install PawnIO` si falta.
4. Muestra los comandos para activar el entorno y ejecutar `2.py`.

---

## 📖 Guía de Uso

### 1. Requisitos Previos
* **Sistema operativo**: Windows 10 / Windows 11.
* **Python 3.x** instalado y disponible en el `PATH`.
* **Driver `PawnIO`** instalado (`winget install PawnIO`) para leer la temperatura real del CPU de forma independiente.
* **GPU NVIDIA**: drivers actualizados para leer temperatura, carga y VRAM con `nvidia-ml-py`.

### 2. Cómo Activar el Entorno Virtual (`.venv`)

Abre una terminal en la carpeta raíz del proyecto (`resours_python`) y ejecuta el comando según tu terminal:

#### En PowerShell (Windows)
```powershell
.\.venv\Scripts\Activate.ps1
```

> **Si PowerShell bloquea la ejecución de scripts** por política de ejecución (*ExecutionPolicy*), ejecuta primero:
> ```powershell
> Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
> ```
> Luego vuelve a ejecutar `.\.venv\Scripts\Activate.ps1`.

#### En Símbolo del sistema (CMD)
```cmd
.venv\Scripts\activate.bat
```

#### En Git Bash
```bash
source .venv/Scripts/activate
```

Sabrás que el entorno está activo cuando aparezca `(.venv)` al inicio de la línea de comandos. Para desactivarlo en cualquier momento:
```powershell
deactivate
```

### 3. Recrear el Entorno desde Cero (Opcional)

```powershell
.\setup_env.ps1
winget install PawnIO
```

### 4. Ejecutar el Monitor

Con `.venv` activado:
```powershell
python 2.py
```

* Al iniciar desde una terminal normal, Windows te pedirá confirmación de administrador (**UAC**) una sola vez para leer el sensor del procesador vía `PawnIO`; al aceptar, el monitor se abrirá directamente sin consola extra y mostrará las temperaturas reales de **CPU** y **GPU**.
* Opciones avanzadas:
  * `python 2.py --console` (mantiene la consola abierta para ver logs).
  * `python 2.py --no-elevate` (inicia sin pedir UAC; usa AIDA64 Shared Memory o LibreHardwareMonitor WMI si están abiertos).

#### Controles e Interacción
* **Ver temperaturas junto al reloj**: Aparecerán dos íconos fijos (`CPU` en celeste y `GPU` en lila) mostrando sus temperaturas en `°C`.
* **Ver resumen completo**: Pasa el cursor sobre cualquiera de los dos íconos para ver `CPU °C (%) | GPU °C (%) | RAM % | VRAM %`.
* **Mostrar / Ocultar el widget flotante**: Haz clic en cualquiera de los íconos de la bandeja (o clic derecho -> *Mostrar/Ocultar ventana*).
* **Mover el widget**: Clic izquierdo sostenido sobre la ventana y arrastrar.
* **Cerrar**: Clic derecho sobre el widget flotante o clic derecho en cualquier ícono de la bandeja -> *Salir*.
