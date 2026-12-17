import atexit
import ctypes
import importlib.util
import os
import subprocess
import sys
import time
import warnings
import xml.etree.ElementTree as ET

# Bajo pythonw.exe (sin consola), stdout/stderr pueden ser None; evitar fallos en librerías de logging
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import customtkinter as ctk
import psutil

# --- Gestión de Dependencias Opcionales ---
HAS_NVML = False
try:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        import pynvml
    HAS_NVML = True
except ImportError:
    print("ADVERTENCIA: nvidia-ml-py/pynvml no encontrado. El monitor GPU NVIDIA estará deshabilitado.")

HAS_TRAY = False
try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    HAS_TRAY = True
except ImportError:
    print("ADVERTENCIA: pystray/pillow no encontrados. Los íconos de la bandeja estarán deshabilitados.")

HAS_WIN32COM = False
try:
    import pythoncom
    import win32com.client
    HAS_WIN32COM = True
except ImportError:
    pass

HAS_HWMON_PKG = importlib.util.find_spec("HardwareMonitor") is not None


def _is_admin():
    """Devuelve True si el proceso actual tiene privilegios de Administrador en Windows."""
    if os.name != "nt":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _is_aida64_shm_active():
    """Comprueba rápidamente si AIDA64 Shared Memory ya está activo."""
    if os.name != "nt":
        return False
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k32.OpenFileMappingW.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int
        handle = k32.OpenFileMappingW(0x0004, 0, "AIDA64_SensorValues")
        if handle:
            k32.CloseHandle(handle)
            return True
    except Exception:
        pass
    return False


def _relaunch_elevated_if_needed():
    """
    Si HardwareMonitor está instalado y no hay permisos de Administrador (ni AIDA64 activo),
    solicita elevación UAC automáticamente para leer la temperatura del CPU vía PawnIO.
    Devuelve True si lanzó la instancia elevada y el proceso actual debe salir.
    """
    if os.name != "nt" or not HAS_HWMON_PKG or _is_admin():
        return False
    if "--no-elevate" in sys.argv or "--elevated" in sys.argv:
        return False
    if _is_aida64_shm_active():
        return False

    exe_dir = os.path.dirname(sys.executable)
    pythonw = os.path.join(exe_dir, "pythonw.exe")
    target_exe = sys.executable if ("--console" in sys.argv or not os.path.exists(pythonw)) else pythonw

    extra_args = [a for a in sys.argv[1:] if a != "--elevated"]
    params = subprocess.list2cmdline([os.path.abspath(__file__), "--elevated", *extra_args])
    cwd = os.path.dirname(os.path.abspath(__file__))

    try:
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", target_exe, params, cwd, 1)
        if ret > 32:
            return True
        print("Elevación UAC cancelada; ejecutando sin temperatura directa de CPU (PawnIO).")
    except Exception as e:
        print(f"No se pudo solicitar elevación UAC: {e}")
    return False


# ===============================================
# LECTOR MULTI-FUENTE DE TEMPERATURA CPU (WINDOWS)
# ===============================================

class CpuTemperatureReader:
    """
    Lee la temperatura real del CPU en Windows con soporte automático multi-fuente:
      1. Paquete HardwareMonitor (LibreHardwareMonitorLib + PawnIO) — independiente, requiere Admin.
      2. AIDA64 Shared Memory (AIDA64_SensorValues) — sin permisos de Admin.
      3. LibreHardwareMonitor / OpenHardwareMonitor vía WMI — sin permisos de Admin.

    Se evita leer zonas ACPI genéricas (como _TZ.TZ10) porque en placas de escritorio
    suelen reportar constantes fijas falsas (ej. 16.8 °C).
    """

    FILE_MAP_READ = 0x0004
    WMI_NAMESPACES = (
        ("LibreHardwareMonitor", r"winmgmts:\\.\root\LibreHardwareMonitor"),
        ("OpenHardwareMonitor", r"winmgmts:\\.\root\OpenHardwareMonitor"),
    )

    def __init__(self):
        self.source_name = None
        self._last_logged_source = None

        # Configuración segura de Win32 API (64-bit safe) para AIDA64 Shared Memory
        self._kernel32 = None
        if os.name == "nt":
            k32 = ctypes.windll.kernel32
            k32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
            k32.OpenFileMappingW.restype = ctypes.c_void_p
            k32.MapViewOfFile.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_size_t,
            ]
            k32.MapViewOfFile.restype = ctypes.c_void_p
            k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
            k32.UnmapViewOfFile.restype = ctypes.c_int
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.restype = ctypes.c_int
            self._kernel32 = k32

        # Caché de conexión WMI (LibreHardwareMonitor / OpenHardwareMonitor)
        self._com_initialized = False
        self._wmi_service = None
        self._wmi_source_label = None
        self._last_wmi_probe = 0.0
        self._wmi_retry_interval = 5.0

        # Instancia persistente de HardwareMonitor (solo se carga si somos Admin para usar PawnIO)
        self._hwmon_computer = None
        self._hwmon_hw_type = None
        self._hwmon_sensor_type = None
        self._hwmon_failed = False
        if HAS_HWMON_PKG and _is_admin():
            self._init_hwmon()

    def _init_hwmon(self):
        try:
            from HardwareMonitor.Hardware import Computer as HWComputer
            from HardwareMonitor.Hardware import HardwareType as HWHardwareType
            from HardwareMonitor.Hardware import SensorType as HWSensorType

            comp = HWComputer()
            comp.IsCpuEnabled = True
            comp.Open()
            self._hwmon_computer = comp
            self._hwmon_hw_type = HWHardwareType
            self._hwmon_sensor_type = HWSensorType
        except Exception as e:
            print(f"Advertencia al inicializar HardwareMonitor: {e}")
            self._hwmon_failed = True
            self._hwmon_computer = None

    @staticmethod
    def _is_valid_temp(value):
        return value is not None and 5.0 <= value <= 125.0

    @staticmethod
    def _parse_float(raw):
        try:
            return float(str(raw).strip().replace(",", "."))
        except (TypeError, ValueError):
            return None

    def _log_source(self, source):
        self.source_name = source
        if source != self._last_logged_source:
            if source:
                print(f"Sensor de temperatura CPU activo: {source}")
            self._last_logged_source = source

    def _read_aida64(self):
        """Lee temperatura del CPU desde la memoria compartida de AIDA64 sin crearla si no existe."""
        if self._kernel32 is None:
            return None
        handle = self._kernel32.OpenFileMappingW(self.FILE_MAP_READ, 0, "AIDA64_SensorValues")
        if not handle:
            return None

        view = None
        try:
            view = self._kernel32.MapViewOfFile(handle, self.FILE_MAP_READ, 0, 0, 0)
            if not view:
                return None
            raw_bytes = ctypes.c_char_p(view).value
            if not raw_bytes:
                return None
            try:
                xml_text = raw_bytes.decode("utf-8").strip()
            except UnicodeDecodeError:
                xml_text = raw_bytes.decode("cp1252", errors="ignore").strip()
            if not xml_text:
                return None
        finally:
            if view:
                self._kernel32.UnmapViewOfFile(view)
            self._kernel32.CloseHandle(handle)

        return self._parse_aida64_xml(xml_text)

    def _parse_aida64_xml(self, xml_text):
        """Extrae la mejor temperatura de CPU desde el fragmento XML de AIDA64."""
        try:
            root = ET.fromstring(f"<aida64>{xml_text}</aida64>")
        except ET.ParseError:
            return None

        best_tier = 99
        best_val = None
        excluded = ("vrm", "mos", "fan", "pump", "power", "volt", "clock", "gpu")
        tier1_ids = {"TCPUDIO", "TCPUPKG", "TCPUTCTL"}
        tier1_labels = ("tctl", "cpu diode", "diodo de cpu", "cpu package", "paquete de cpu")
        tier2_ids = {"TCPU", "TCPUCCD1", "TCPUCCDS"}

        for node in root.findall("temp"):
            sid = (node.findtext("id") or "").strip().upper()
            label = (node.findtext("label") or "").strip()
            label_low = label.lower()
            val = self._parse_float(node.findtext("value"))
            if not self._is_valid_temp(val):
                continue
            if any(word in label_low for word in excluded):
                continue

            tier = None
            if sid in tier1_ids or any(tok in label_low for tok in tier1_labels):
                tier = 1
            elif sid in tier2_ids or "tdie" in label_low or "ccd1" in label_low or label_low in ("cpu", "procesador"):
                tier = 2
            elif "cpu" in label_low or "procesador" in label_low or sid.startswith("TCC-"):
                tier = 3

            if tier is not None and tier < best_tier:
                best_tier = tier
                best_val = val
                if tier == 1:
                    break

        return best_val

    def _pick_lhm_temp(self, candidates):
        """Selecciona el mejor sensor de temperatura CPU de una lista (name, identifier, value)."""
        best_tier = 99
        best_val = None

        for name, identifier, value in candidates:
            val = self._parse_float(value)
            if not self._is_valid_temp(val):
                continue
            name_low = (name or "").lower()
            ident_low = (identifier or "").lower()

            if "distance to tjmax" in name_low or "/gpu" in ident_low or "gpu" in name_low:
                continue

            is_cpu_ident = (
                "/amdcpu/" in ident_low
                or "/intelcpu/" in ident_low
                or "cpu" in ident_low
                or "cpu" in name_low
                or "tctl" in name_low
                or "tdie" in name_low
                or "core" in name_low
                or "package" in name_low
            )
            if not is_cpu_ident:
                continue

            if "tctl" in name_low or "cpu package" in name_low or name_low == "package":
                tier = 1
            elif "tdie" in name_low or "core average" in name_low or "ccd1" in name_low or "core max" in name_low:
                tier = 2
            else:
                tier = 3

            if tier < best_tier:
                best_tier = tier
                best_val = val
                if tier == 1:
                    break

        return best_val

    def _connect_wmi(self):
        if not HAS_WIN32COM:
            return None
        now = time.monotonic()
        if now - self._last_wmi_probe < self._wmi_retry_interval:
            return None
        self._last_wmi_probe = now

        if not self._com_initialized:
            try:
                pythoncom.CoInitialize()
                self._com_initialized = True
            except Exception:
                pass

        for label, moniker in self.WMI_NAMESPACES:
            try:
                svc = win32com.client.GetObject(moniker)
                self._wmi_service = svc
                self._wmi_source_label = label
                return svc
            except Exception:
                continue
        return None

    def _read_wmi(self):
        """Lee temperatura del CPU desde LibreHardwareMonitor u OpenHardwareMonitor vía WMI."""
        if not HAS_WIN32COM:
            return None
        svc = self._wmi_service or self._connect_wmi()
        if svc is None:
            return None

        try:
            sensors = svc.ExecQuery(
                "SELECT Name, Identifier, Value FROM Sensor WHERE SensorType = 'Temperature'"
            )
            candidates = [(s.Name, getattr(s, "Identifier", ""), s.Value) for s in sensors]
            temp = self._pick_lhm_temp(candidates)
            if temp is None:
                # Si la app fue cerrada pero el namespace quedó vacío, reintentar más adelante
                self._wmi_service = None
                self._wmi_source_label = None
            return temp
        except Exception:
            self._wmi_service = None
            self._wmi_source_label = None
            return None

    def _read_hwmon(self):
        """Lee temperatura del CPU directamente con HardwareMonitor (LibreHardwareMonitorLib)."""
        if (
            self._hwmon_computer is None
            or self._hwmon_hw_type is None
            or self._hwmon_sensor_type is None
            or self._hwmon_failed
        ):
            return None
        try:
            candidates = []
            for hw in self._hwmon_computer.Hardware:
                if hw.HardwareType != self._hwmon_hw_type.Cpu:
                    continue
                hw.Update()
                for sensor in hw.Sensors:
                    if sensor.SensorType == self._hwmon_sensor_type.Temperature:
                        candidates.append((str(sensor.Name), str(sensor.Identifier), sensor.Value))
                for sub in hw.SubHardware:
                    sub.Update()
                    for sensor in sub.Sensors:
                        if sensor.SensorType == self._hwmon_sensor_type.Temperature:
                            candidates.append((str(sensor.Name), str(sensor.Identifier), sensor.Value))
            return self._pick_lhm_temp(candidates)
        except Exception:
            return None

    def read(self):
        """Devuelve la temperatura actual del CPU en °C (float) o None si no hay fuente activa."""
        # 1. HardwareMonitor integrado + PawnIO (independiente, cuando corre como Admin)
        temp = self._read_hwmon()
        if temp is not None:
            self._log_source("HardwareMonitor (PawnIO)")
            return temp

        # 2. AIDA64 Shared Memory (rápido, sin Admin)
        temp = self._read_aida64()
        if temp is not None:
            self._log_source("AIDA64")
            return temp

        # 3. LibreHardwareMonitor / OpenHardwareMonitor vía WMI (sin Admin)
        temp = self._read_wmi()
        if temp is not None:
            self._log_source(self._wmi_source_label)
            return temp

        self._log_source(None)
        return None

    def close(self):
        """Libera recursos de bajo nivel (HardwareMonitor y COM)."""
        if self._hwmon_computer is not None:
            try:
                self._hwmon_computer.Close()
            except Exception:
                pass
            self._hwmon_computer = None
        self._wmi_service = None
        if self._com_initialized and HAS_WIN32COM:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
            self._com_initialized = False


class SystemMonitorApp(ctk.CTk):
    """
    Aplicación de Monitor de Sistema usando CustomTkinter para un diseño minimalista y oscuro,
    con dos íconos independientes de temperatura (CPU y GPU) en la bandeja de Windows.
    """

    CPU_TAG_COLOR = "#4FC3F7"  # Celeste para distinguir CPU
    GPU_TAG_COLOR = "#C084FC"  # Lila para distinguir GPU

    def __init__(self):
        # 1. Inicialización de la ventana y Estilos Globales
        super().__init__()
        ctk.set_appearance_mode("Dark")
        self.configure(fg_color="#121212")

        self.title("System Monitor")
        # Eliminamos la barra de título estándar para un look widget flotante
        self.overrideredirect(True)
        self.geometry("450x360+50+50")
        self.resizable(False, False)
        # Sin barra de título, clic derecho cierra la ventana
        self.bind("<Button-3>", lambda event: self._on_closing())
        # Arrastre: el binding de la ventana alcanza también a los widgets hijos
        self._drag_offset = (0, 0)
        self.bind("<ButtonPress-1>", self._start_drag)
        self.bind("<B1-Motion>", self._do_drag)

        # Acciones pedidas por los hilos de los íconos de bandeja (se procesan en el hilo de Tk)
        self._tray_actions = []
        self.tray_icons = {}
        self._tray_render_cache = {}
        self._tray_title_cache = {}
        self._gpu_title_cache = None
        self._closing = False

        # --- Variables de Estado Globales para Rendimiento ---
        self.nvml_initialized = False
        self._init_gpu_resources()

        self.cpu_temp_reader = CpuTemperatureReader()
        atexit.register(self.cpu_temp_reader.close)

        # --- Estructura Principal (El Contenedor del Dashboard) ---
        self.main_frame = ctk.CTkFrame(self, corner_radius=12)
        self.main_frame.pack(padx=20, pady=20, fill="both", expand=True)

        # 2. Configuración de los Widgets (Vista: Creación y Layout)
        self._setup_ui()

        # 3. Limpieza al cerrar la aplicación (Robustez)
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

        # 4. Íconos de temperatura CPU y GPU en la bandeja del sistema
        self._init_tray_icons()

        # Iniciar el ciclo de actualización
        self.update_monitor()

    def _start_drag(self, event):
        self._drag_offset = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _do_drag(self, event):
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        self.geometry(f"+{x}+{y}")

    # ===============================================
    # ÍCONOS DE BANDEJA (CPU °C y GPU °C junto al reloj)
    # ===============================================

    def _build_tray_menu(self):
        return pystray.Menu(
            pystray.MenuItem(
                "Mostrar/Ocultar ventana",
                lambda icon, item: self._tray_actions.append("toggle"),
                default=True,
            ),
            pystray.MenuItem(
                "Salir",
                lambda icon, item: self._tray_actions.append("exit"),
            ),
        )

    def _init_tray_icons(self):
        if not HAS_TRAY:
            return

        cpu_img = self._render_temp_tray_image("CPU", None, self.CPU_TAG_COLOR, "#9E9E9E")
        gpu_img = self._render_temp_tray_image("GPU", None, self.GPU_TAG_COLOR, "#9E9E9E")

        self.tray_icons["cpu"] = pystray.Icon(
            "system_monitor_cpu_temp",
            cpu_img,
            "CPU Temp - System Monitor",
            self._build_tray_menu(),
        )
        self.tray_icons["gpu"] = pystray.Icon(
            "system_monitor_gpu_temp",
            gpu_img,
            "GPU Temp - System Monitor",
            self._build_tray_menu(),
        )

        for icon in self.tray_icons.values():
            icon.run_detached()

        # Windows 11 registra ambos íconos unos instantes después; luego se fijan junto al reloj
        self.after(3000, self._promote_tray_icons)
        self.after(7000, self._promote_tray_icons)

    def _promote_tray_icons(self):
        """Marca ambos íconos (CPU y GPU) como visibles en la barra (fuera del menú ^) en Windows 11."""
        if self._closing:
            return
        try:
            import winreg
            base = r"Control Panel\NotifyIconSettings"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    sub = winreg.EnumKey(root, i)
                    with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        f"{base}\\{sub}",
                        0,
                        winreg.KEY_READ | winreg.KEY_SET_VALUE,
                    ) as key:
                        try:
                            exe = winreg.QueryValueEx(key, "ExecutablePath")[0]
                            tip = winreg.QueryValueEx(key, "InitialTooltip")[0]
                        except FileNotFoundError:
                            continue
                        if os.path.basename(exe).lower().startswith("python") and tip.startswith(
                            ("CPU", "GPU", "System Monitor")
                        ):
                            winreg.SetValueEx(key, "IsPromoted", 0, winreg.REG_DWORD, 1)
        except Exception as e:
            print(f"No se pudo fijar los íconos en la barra: {e}")

    def _render_temp_tray_image(self, tag, temp, tag_color, value_color):
        """Dibuja un ícono de bandeja 64x64 legible con etiqueta superior (CPU/GPU) y temperatura."""
        size = 64
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([0, 0, size - 1, size - 1], radius=10, fill="#121212")

        if temp is None:
            text = "--"
            val_font_size = 38
        else:
            rounded = int(round(temp))
            if rounded >= 100:
                text = str(rounded)
                val_font_size = 34
            else:
                text = f"{rounded}°"
                val_font_size = 40

        try:
            tag_font = ImageFont.truetype("arialbd.ttf", 21)
            val_font = ImageFont.truetype("arialbd.ttf", val_font_size)
        except OSError:
            tag_font = val_font = ImageFont.load_default()

        draw.text((size / 2, 12), tag, fill=tag_color, font=tag_font, anchor="mm")
        draw.text((size / 2, 44), text, fill=value_color, font=val_font, anchor="mm")
        return img

    def _update_tray(self, data):
        if not self.tray_icons:
            return

        cpu_pct = data["cpu"]["percent"]
        cpu_temp = data["cpu"]["temp"]
        ram_pct = data["ram"]["percent"]
        gpu = data["gpu"]
        gpu_pct = gpu["gpu_percent"]
        gpu_temp = gpu["temp"]
        vram_pct = gpu["vram_percent"]

        cpu_temp_str = f"{cpu_temp:.0f}°C" if cpu_temp is not None else "--°C"
        gpu_temp_str = f"{gpu_temp:.0f}°C" if gpu_temp is not None else "--°C"

        # Actualizar ícono de temperatura CPU (solo redibuja si cambia el valor o color)
        cpu_color = self._determine_temp_color(cpu_temp)
        cpu_key = (None if cpu_temp is None else int(round(cpu_temp)), cpu_color)
        if self._tray_render_cache.get("cpu") != cpu_key:
            self.tray_icons["cpu"].icon = self._render_temp_tray_image(
                "CPU", cpu_temp, self.CPU_TAG_COLOR, cpu_color
            )
            self._tray_render_cache["cpu"] = cpu_key

        cpu_title = (
            f"CPU {cpu_temp_str} ({cpu_pct:.0f}%) | GPU {gpu_temp_str} ({gpu_pct:.0f}%) | "
            f"RAM {ram_pct:.0f}% | VRAM {vram_pct:.0f}%"
        )
        if self._tray_title_cache.get("cpu") != cpu_title:
            self.tray_icons["cpu"].title = cpu_title
            self._tray_title_cache["cpu"] = cpu_title

        # Actualizar ícono de temperatura GPU (solo redibuja si cambia el valor o color)
        gpu_color = self._determine_temp_color(gpu_temp)
        gpu_key = (None if gpu_temp is None else int(round(gpu_temp)), gpu_color)
        if self._tray_render_cache.get("gpu") != gpu_key:
            self.tray_icons["gpu"].icon = self._render_temp_tray_image(
                "GPU", gpu_temp, self.GPU_TAG_COLOR, gpu_color
            )
            self._tray_render_cache["gpu"] = gpu_key

        gpu_title = (
            f"GPU {gpu_temp_str} ({gpu_pct:.0f}%) | CPU {cpu_temp_str} ({cpu_pct:.0f}%) | "
            f"RAM {ram_pct:.0f}% | VRAM {vram_pct:.0f}%"
        )
        if self._tray_title_cache.get("gpu") != gpu_title:
            self.tray_icons["gpu"].title = gpu_title
            self._tray_title_cache["gpu"] = gpu_title

    def _process_tray_actions(self):
        while self._tray_actions:
            action = self._tray_actions.pop(0)
            if action == "toggle":
                if self.state() == "withdrawn":
                    self.deiconify()
                else:
                    self.withdraw()
            elif action == "exit":
                self._on_closing()
                return

    def _init_gpu_resources(self):
        """Inicializa pynvml una sola vez y registra la limpieza."""
        if HAS_NVML:
            try:
                pynvml.nvmlInit()
                self.nvml_initialized = True
                print("NVML Inicializado exitosamente.")
                atexit.register(self._cleanup_gpu_resources)
            except pynvml.NVMLError as e:
                print(f"Error al inicializar NVML (Puede ser un problema de driver): {e}")

    def _cleanup_gpu_resources(self):
        """Libera los recursos de bajo nivel de NVML al cerrar."""
        if HAS_NVML and self.nvml_initialized:
            try:
                pynvml.nvmlShutdown()
                self.nvml_initialized = False
                print("NVML Shutdown exitoso.")
            except Exception as e:
                print(f"Advertencia al cerrar NVML: {e}")

    def _setup_ui(self):
        """Configura todos los widgets siguiendo la estética minimalista."""
        self.info_widgets = {}

        def create_resource_block(parent, title_text):
            """Crea un bloque compacto: Título -> Etiqueta de valor -> Barra de progreso."""
            frame = ctk.CTkFrame(parent, fg_color="transparent")
            frame.pack(fill="x", padx=10, pady=(5, 0))
            frame.grid_columnconfigure(0, weight=1)

            title = ctk.CTkLabel(frame, text=f"{title_text}:", font=("Inter", 12), text_color="#A0A0A0")
            title.grid(row=0, column=0, padx=(5, 10), pady=(5, 0), sticky="w")

            status_label = ctk.CTkLabel(frame, text="---", font=("Inter", 14, "bold"), width=165, anchor="w")
            status_label.grid(row=0, column=1, rowspan=2, sticky="w", padx=(10, 0))

            progress_bar = ctk.CTkProgressBar(frame, orientation="horizontal", width=215, corner_radius=8)
            progress_bar.set(0)
            progress_bar.grid(row=1, column=0, padx=(5, 0), pady=(2, 10), sticky="w")

            return {
                "title": title,
                "label": status_label,
                "bar": progress_bar,
                "frame": frame,
            }

        cores = psutil.cpu_count(logical=False) or psutil.cpu_count()
        self.info_widgets["cpu"] = create_resource_block(self.main_frame, f"CPU ({cores} Núcleos)")
        self.info_widgets["ram"] = create_resource_block(self.main_frame, "Memoria RAM")
        self.info_widgets["gpu"] = create_resource_block(self.main_frame, "GPU (Core)")
        self.info_widgets["vram"] = create_resource_block(self.main_frame, "VRAM")

    # ===============================================
    # MODELO DE DATOS (Data Logic - No sabe nada de UI)
    # ===============================================

    def get_cpu_usage(self):
        """Mide el uso y temperatura del CPU. Retorna un diccionario de datos puros."""
        try:
            cpu_val = psutil.cpu_percent(interval=None)
            cpu_temp = self.cpu_temp_reader.read()
            return {
                "percent": cpu_val,
                "cores": psutil.cpu_count(logical=False) or psutil.cpu_count(),
                "temp": cpu_temp,
            }
        except Exception as e:
            print(f"Error CPU: {e}")
            return {"percent": 0, "cores": 1, "temp": None}

    def get_memory_usage(self):
        """Mide la RAM. Retorna un diccionario de datos puros."""
        mem = psutil.virtual_memory()
        used_gb = mem.used / (1024 ** 3)
        total_gb = mem.total / (1024 ** 3)
        return {"percent": mem.percent, "details": f"{used_gb:.2f} GB / {total_gb:.2f} GB"}

    def get_gpu_info(self):
        """Mide info de GPU NVIDIA (uso, temperatura y VRAM). Retorna un diccionario completo."""
        if not HAS_NVML or not self.nvml_initialized:
            return {
                "name": "GPU",
                "gpu_percent": 0,
                "temp": None,
                "details": "N/A",
                "vram_percent": 0,
                "vram_details": "N/A",
            }

        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes):
                name = name.decode("utf-8")
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)

            total_mb = float(mem_info.total) / (1024 * 1024)
            used_mb = float(mem_info.used) / (1024 * 1024)
            vram_percent = (used_mb / total_mb) * 100 if total_mb > 0 else 0

            short_name = name.replace("NVIDIA GeForce ", "").replace("NVIDIA ", "")
            return {
                "name": short_name,
                "gpu_percent": util.gpu,
                "temp": temp,
                "details": f"{util.gpu:.0f}% | {temp:.0f}°C",
                "vram_percent": vram_percent,
                "vram_details": f"{used_mb:.0f} MB / {total_mb:.0f} MB",
            }

        except pynvml.NVMLError as e:
            print(f"Advertencia GPU (pynvml): {e}")
            return {
                "name": "GPU",
                "gpu_percent": 0,
                "temp": None,
                "details": "Error NVML",
                "vram_percent": 0,
                "vram_details": "---",
            }
        except Exception as e:
            print(f"Advertencia GPU (General): {e}")
            return {
                "name": "GPU",
                "gpu_percent": 0,
                "temp": None,
                "details": "Error del sistema",
                "vram_percent": 0,
                "vram_details": "---",
            }

    # ===============================================
    # CONTROLADOR Y VISTA (El Orquestador)
    # ===============================================

    def _determine_color(self, value):
        """Determina el color de acento para porcentajes de uso."""
        if value < 50:
            return "#4CAF50"  # Verde suave (Normal)
        elif value < 85:
            return "#FFC107"  # Ámbar (Advertencia)
        else:
            return "#EF5350"  # Rojo (Crítico)

    def _determine_temp_color(self, temp):
        """Determina el color de acento para temperaturas en °C."""
        if temp is None:
            return "#9E9E9E"  # Gris (Sin lectura)
        if temp < 60:
            return "#4CAF50"  # Verde (Fresco)
        elif temp < 80:
            return "#FFC107"  # Ámbar (Tibio / Carga)
        else:
            return "#EF5350"  # Rojo (Caliente)

    def update_monitor(self):
        """Orquesta el ciclo: 1. Recolecta datos -> 2. Actualiza UI y bandeja -> 3. Reprograma."""
        try:
            data = {
                "cpu": self.get_cpu_usage(),
                "ram": self.get_memory_usage(),
                "gpu": self.get_gpu_info(),
            }
            self._update_ui_elements(data)
            self._update_tray(data)
        except Exception as e:
            print(f"Error al actualizar monitor: {e}")

        self._process_tray_actions()
        if self._closing:
            return

        self.after(1000, self.update_monitor)

    def _update_ui_elements(self, data):
        """Actualiza los widgets del dashboard flotante."""
        # --- CPU ---
        cpu_data = data["cpu"]
        cpu_temp = cpu_data["temp"]
        temp_text = f"{cpu_temp:.0f}°C" if cpu_temp is not None else "--°C"
        self.info_widgets["cpu"]["label"].configure(text=f"{cpu_data['percent']:.1f}% | {temp_text}")
        self.info_widgets["cpu"]["bar"].set(cpu_data["percent"] / 100)
        self.info_widgets["cpu"]["bar"].configure(progress_color=self._determine_color(cpu_data["percent"]))

        # --- RAM ---
        ram_data = data["ram"]
        self.info_widgets["ram"]["label"].configure(text=f"{ram_data['details']}")
        self.info_widgets["ram"]["bar"].set(float(ram_data["percent"]) / 100)
        self.info_widgets["ram"]["bar"].configure(progress_color=self._determine_color(int(ram_data["percent"])))

        # --- GPU (Core) ---
        gpu_data = data["gpu"]
        gpu_percent = gpu_data["gpu_percent"]
        gpu_title = f"GPU ({gpu_data['name']}):"
        if self._gpu_title_cache != gpu_title:
            self.info_widgets["gpu"]["title"].configure(text=gpu_title)
            self._gpu_title_cache = gpu_title
        self.info_widgets["gpu"]["label"].configure(text=f"{gpu_data['details']}")
        self.info_widgets["gpu"]["bar"].set(gpu_percent / 100)
        self.info_widgets["gpu"]["bar"].configure(progress_color=self._determine_color(gpu_percent))

        # --- VRAM ---
        vram_percent = gpu_data["vram_percent"]
        self.info_widgets["vram"]["label"].configure(text=f"{gpu_data['vram_details']}")
        self.info_widgets["vram"]["bar"].set(vram_percent / 100)
        self.info_widgets["vram"]["bar"].configure(progress_color=self._determine_color(int(vram_percent)))

    def _on_closing(self):
        """Maneja el evento de cierre, asegurando la limpieza de íconos y sensores."""
        self._closing = True
        for icon in list(self.tray_icons.values()):
            try:
                icon.stop()
            except Exception:
                pass
        self.tray_icons.clear()
        self.cpu_temp_reader.close()
        self._cleanup_gpu_resources()
        self.destroy()


if __name__ == "__main__":
    if _relaunch_elevated_if_needed():
        sys.exit(0)
    app = SystemMonitorApp()
    app.mainloop()
