# 💻 Análisis Detallado del Código: Lógica Línea por Línea
## 📄 resourse.py (Monitor de Sistema Avanzado)

Este script implementa un monitor de sistema en tiempo real utilizando Tkinter, psutil y wmi para recopilar información detallada sobre el hardware.

**Funciones Globales:**

*   `get_cpu_usage()`:
    *   Línea 13: `return psutil.cpu_percent(interval=0.1)`: Llama a `psutil.cpu_percent()` con un intervalo de 0.1 segundos para calcular el porcentaje de uso de CPU durante ese lapso, asegurando una medición precisa.
*   `get_memory_usage()`:
    *   Líneas 18-21: Obtiene los datos de memoria virtual (`psutil.virtual_memory()`). Calcula el total y el usado en Gigabytes (dividiendo por $1024^3$) para una mejor legibilidad, e informa tanto el porcentaje como la cantidad consumida.
*   `get_gpu_info()`:
    *   Línea 28: `c = wmi.WMI()`: Inicializa la conexión con Windows Management Instrumentation (WMI) de Windows.
    *   Línea 31: `video_controllers = c.Win32_VideoController()`: Consulta WMI para obtener todos los objetos que representan controladores de video instalados en el sistema.
    *   Líneas 35-36: Toma la información del primer controlador encontrado (`video_controllers[0]`) y extrae su nombre (`first_gpu.Name`) y la versión de su *driver*.

**Clase `SystemMonitorApp`:**

*   `__init__(self, master)`: Configura la GUI principal usando `ttk`. Define tres etiquetas (`cpu_label`, `ram_label`, `gpu_label`) para mostrar los datos en las posiciones (row, column) 0, 1, y 2 respectivamente.
*   `update_monitor(self)`: Es el *callback* recursivo del monitor. Llama a las tres funciones de medición (`get_cpu_usage()`, `get_memory_usage()`, `get_gpu_info()`). Luego actualiza el texto de las etiquetas correspondientes con los nuevos valores obtenidos, asegurando que la actualización se repita cada 1000 milisegundos utilizando `self.master.after(1000, self.update_monitor)`.

## 📜 Lógica del Promotor de Recursos (Basada en la descripción previa y el módulo winreg)

Esta lógica opera sobre las claves del Registro de Windows (`winreg`) para detectar y marcar recursos prioritarios:

*   **Propósito:** Detectar herramientas críticas que son simultáneamente ejecutables de Python y relacionadas con la monitorización del sistema.
*   **Flujo Principal (Pseudocódigo):**
    1.  Intentar recuperar dos valores específicos (`ExecutablePath` e `InitialTooltip`) de una clave de registro dada. Si falla, se ignora la clave.
    2.  Verificar dos condiciones lógicas simultáneas:
        a.  **Condición Python:** La ruta del ejecutable debe empezar con "python" (ignorando mayúsculas/minúsculas). Esto implica que es un script o herramienta de entorno Python.
        b.  **Condición Monitorización:** El valor `InitialTooltip` debe comenzar por "CPU" o "System Monitor". Esto lo relaciona con la monitorización del sistema.
    3.  Si ambas condiciones son verdaderas, se ejecuta el comando:
        ```python
        winreg.SetValueEx(key, "IsPromoted", 0, winreg.REG_DWORD, 1)
        ```
    4.  **Acción Final:** Este comando establece un valor DWORD llamado `"IsPromoted"` con el valor `1` en la clave de registro. Esto actúa como una *bandera* o señal que indica a otros componentes del sistema que este recurso es crucial y debe ser tratado con prioridad.

---
***Conclusión:*** El proyecto combina el monitoreo físico (GUI) con la gestión lógica del sistema operativo (Registro), creando un conjunto potente para diagnósticos avanzados.