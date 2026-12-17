# Descripción del Proyecto

Este proyecto contiene scripts de utilidad para analizar y configurar recursos del sistema en un entorno Windows.

## 📜 Propósito
El objetivo principal del código dentro de `2.py` es detectar tipos específicos de aplicaciones —concretamente, aquellas relacionadas con entornos de desarrollo de Python o herramientas de monitoreo (como "CPU" o "System Monitor")— al consultar el Registro de Windows. Si se cumplen ciertos criterios para una clave de registro de la aplicación, el script promueve esa entrada estableciendo un valor DWORD específico en el registro.

## 🔍 Explicación Detallada del Código (de `2.py`)

El fragmento de código seleccionado es responsable de iterar sobre las claves del registro y aplicar la lógica de promoción:

1.  **Recuperación de Valores de Registro:**
    *   Intenta recuperar dos valores de una clave de registro dada (`key`):
        *   `ExecutablePath`: La ruta completa al archivo ejecutable de la aplicación.
        *   `InitialTooltip`: Una cadena que describe el tooltip o la función de la herramienta (ej., "CPU", "System Monitor").
    *   Maneja `FileNotFoundError`, lo que permite al script omitir las claves que no contienen los valores esperados.

2.  **Lógica de Promoción:**
    *   La lógica central verifica dos condiciones simultáneamente:
        a.  `os.path.basename(exe).lower().startswith("python")`: Verifica si la ruta ejecutable apunta a un archivo cuyo nombre comienza con "python" (sin distinguir entre mayúsculas y minúsculas), sugiriendo que es una herramienta o intérprete relacionado con Python.
        b.  `tip.startswith(("CPU", "GPU", "System Monitor"))`: Verifica si la cadena `InitialTooltip` comienza con `"CPU"`, `"GPU"` o `"System Monitor"` (fijando tanto el ícono de temperatura de CPU como el de GPU junto al reloj en Windows 11).

3.  **Acción:**
    *   Si **ambas** condiciones son verdaderas, el script ejecuta:
        ```python
        winreg.SetValueEx(key, "IsPromoted", 0, winreg.REG_DWORD, 1)
        ```
        Este comando establece un valor de registro llamado `"IsPromoted"` en `1` (un `REG_DWORD`). Establecer esta bandera indica que la aplicación encontrada en esta clave debe ser tratada como un recurso prioritario o promovido por otro componente del sistema.

## ⚙️ Resumen Funcional
En términos sencillos, esta función actúa como un **Promotor de Recursos**. Escanea entradas de registro buscando herramientas que sean a la vez relacionadas con Python *y* asociadas con funciones centrales de monitoreo (CPU/System Monitor). Cuando las encuentra, las marca en el Registro de Windows para señalar su importancia o estado preferido.

---
***Nota:*** *Esta funcionalidad depende en gran medida del módulo `winreg` y asume un conocimiento operativo del Registro de Windows.*
