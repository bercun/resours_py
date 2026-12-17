import customtkinter as ctk
import psutil
import atexit

# --- Gestión de Dependencias Opcionales ---
HAS_NVML = False
try:
    import pynvml
    HAS_NVML = True
except ImportError:
    print("ADVERTENCIA: pynvml no encontrado. El monitor GPU NVIDIA estará deshabilitado.")

HAS_TRAY = False
try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    HAS_TRAY = True
except ImportError:
    print("ADVERTENCIA: pystray/pillow no encontrados. El ícono de la bandeja estará deshabilitado.")


class SystemMonitorApp(ctk.CTk):
    """
    Aplicación de Monitor de Sistema reescrita usando CustomTkinter para un diseño minimalista y oscuro.
    Separa la lógica de datos (Model) de la presentación (View/Controller).
    """

    def __init__(self):
        # 1. Inicialización de la ventana y Estilos Globales
        super().__init__()
        ctk.set_appearance_mode("Dark") # Establece el tema a modo oscuro
        self.configure(fg_color="#121212") # Fondo principal muy oscuro (Deep Dark)

        self.title("System Monitor")
        # Eliminamos la barra de título estándar para un look widget flotante
        self.overrideredirect(True) 
        self.geometry("420x360+50+50")
        self.resizable(False, False)
        # Sin barra de título, clic derecho cierra la ventana
        self.bind("<Button-3>", lambda event: self._on_closing())
        # Arrastre: el binding de la ventana alcanza también a los widgets hijos
        self._drag_offset = (0, 0)
        self.bind("<ButtonPress-1>", self._start_drag)
        self.bind("<B1-Motion>", self._do_drag)

        # Acciones pedidas por el hilo del ícono de bandeja (se procesan en el hilo de Tk)
        self._tray_actions = []
        self.tray_icon = None
        self._closing = False

        # --- Variables de Estado Globales para Rendimiento ---
        self.nvml_initialized = False
        self._init_gpu_resources() # Inicializa NVML y limpia recursos

        # --- Estructura Principal (El Contenedor del Dashboard) ---
        self.main_frame = ctk.CTkFrame(self, corner_radius=12)
        self.main_frame.pack(padx=20, pady=20, fill="both", expand=True)

        # ---------------------------------------------
        # 2. Configuración de los Widgets (Vista: Creación y Layout)
        # ---------------------------------------------
        self._setup_ui()

        # 3. Limpieza al cerrar la aplicación (Robustez)
        self.protocol("WM_DELETE_WINDOW", self._on_closing)
        
        self._init_tray_icon()

        # Iniciar el ciclo de actualización
        self.update_monitor()

    def _start_drag(self, event):
        self._drag_offset = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def _do_drag(self, event):
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        self.geometry(f"+{x}+{y}")

    # ===============================================
    # ÍCONO DE BANDEJA (junto al reloj de Windows)
    # ===============================================

    def _init_tray_icon(self):
        if not HAS_TRAY:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Mostrar/Ocultar ventana", lambda icon, item: self._tray_actions.append("toggle"), default=True),
            pystray.MenuItem("Salir", lambda icon, item: self._tray_actions.append("exit")),
        )
        self.tray_icon = pystray.Icon("system_monitor", self._render_tray_image(0, "#4CAF50"), "System Monitor", menu)
        self.tray_icon.run_detached()
        # Windows 11 registra el ícono unos instantes después; luego se fija junto al reloj
        self.after(3000, self._promote_tray_icon)

    def _promote_tray_icon(self):
        """Marca el ícono como visible en la barra (fuera del menú ^) en Windows 11."""
        try:
            import os, winreg
            base = r"Control Panel\NotifyIconSettings"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base) as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    sub = winreg.EnumKey(root, i)
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{base}\\{sub}", 0,
                                        winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                        try:
                            exe = winreg.QueryValueEx(key, "ExecutablePath")[0]
                            tip = winreg.QueryValueEx(key, "InitialTooltip")[0]
                        except FileNotFoundError:
                            continue
                        if os.path.basename(exe).lower().startswith("python") and tip.startswith(("CPU", "System Monitor")):
                            winreg.SetValueEx(key, "IsPromoted", 0, winreg.REG_DWORD, 1)
        except Exception as e:
            print(f"No se pudo fijar el ícono en la barra: {e}")

    def _render_tray_image(self, percent, color):
        """Dibuja el % de CPU como número sobre fondo oscuro."""
        size = 64
        text = str(int(round(percent)))
        img = Image.new("RGBA", (size, size), "#121212")
        draw = ImageDraw.Draw(img)
        font_size = 52 if len(text) < 3 else 38
        try:
            font = ImageFont.truetype("arialbd.ttf", font_size)
        except OSError:
            font = ImageFont.load_default()
        draw.text((size / 2, size / 2), text, fill=color, font=font, anchor="mm")
        return img

    def _update_tray(self, data):
        if self.tray_icon is None:
            return
        cpu = data['cpu']['percent']
        gpu = data['gpu']
        self.tray_icon.icon = self._render_tray_image(cpu, self._determine_color(cpu))
        self.tray_icon.title = (
            f"CPU {cpu:.0f}% | RAM {data['ram']['percent']:.0f}% | "
            f"GPU {gpu['gpu_percent']:.0f}% | VRAM {gpu['vram_percent']:.0f}%"
        )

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
                # Registramos el apagado de nvml al cerrar la aplicación (Cleanup)
                atexit.register(self._cleanup_gpu_resources) 
            except pynvml.NVMLError as e:
                print(f"Error al inicializar NVML (Puede ser un problema de driver): {e}")
                pass

    def _cleanup_gpu_resources(self):
        """Función llamada cuando la aplicación se cierra para liberar los recursos de bajo nivel."""
        if HAS_NVML and self.nvml_initialized:
            try:
                pynvml.nvmlShutdown()
                self.nvml_initialized = False
                print("NVML Shutdown exitoso.")
            except Exception as e:
                print(f"Advertencia al cerrar NVML: {e}")


    def _setup_ui(self):
        """Configura todos los widgets siguiendo la estética minimalista."""
        
        # Helper para crear bloques de información compactos
        self.info_widgets = {}

        def create_resource_block(parent, title_text, label_key):
            """Crea un bloque compacto: Título -> Etiqueta de valor -> Barra de progreso."""
            frame = ctk.CTkFrame(parent, fg_color="transparent")
            frame.pack(fill="x", padx=10, pady=(5, 0))
            # Estilo Grid para asegurar alineación vertical en cada bloque
            frame.grid_columnconfigure(0, weight=1)

            # 1. Título (Etiqueta de Sección): Se elimina el emoji y se compacta el texto.
            title = ctk.CTkLabel(frame, text=f"{title_text}:", font=("Inter", 12), text_color="#A0A0A0")
            title.grid(row=0, column=0, padx=(0, 15), pady=(5, 0))

            # 2. Etiqueta de Estado (Donde va el valor numérico/texto)
            status_label = ctk.CTkLabel(frame, text="---", font=("Inter", 14, "bold"),             width=140)
            status_label.grid(row=0, column=1, rowspan=2, sticky="w", padx=(5, 0))

            # 3. Barra de Progreso (El elemento visual principal)
            progress_bar = ctk.CTkProgressBar(frame, orientation="horizontal", width=250, corner_radius=8)
            progress_bar.set(0) # Valor inicial en cero
            progress_bar.grid(row=1, column=0, padx=(5, 0), pady=(0, 10))

            # Almacenamos las referencias para poder actualizarlas después (Fixing the fragile reference)
            return {
                'title': title,
                'label': status_label,
                'bar': progress_bar,
                'frame': frame # Guardamos el contenedor completo
            }

        # --- Bloque 1: CPU ---
        self.info_widgets['cpu'] = create_resource_block(self.main_frame, "CPU", "cpu")
        
        # --- Bloque 2: RAM ---
        self.info_widgets['ram'] = create_resource_block(self.main_frame, "Memoria RAM", "mem")

        # --- Bloques GPU (Separación de Core y VRAM) ---
        self.info_widgets['gpu'] = create_resource_block(self.main_frame, "GPU (Core)", "gpu")
        self.info_widgets['vram'] = create_resource_block(self.main_frame, "VRAM", "vram")


    # ===============================================
    # MODELO DE DATOS (Data Logic - No sabe nada de UI)
    # ===============================================

    def get_cpu_usage(self):
        """Mide el uso de CPU. Retorna un diccionario de datos puros."""
        # Se llama con interval=0 para una medición más rápida en ciclos cortos
        try:
            cpu_val = psutil.cpu_percent(interval=None) 
            return {"percent": cpu_val, "cores": psutil.cpu_count(logical=False) or psutil.cpu_count()}
        except Exception as e:
            print(f"Error CPU: {e}")
            return {"percent": 0, "cores": 1}

    def get_memory_usage(self):
        """Mide la RAM. Retorna un diccionario de datos puros."""
        mem = psutil.virtual_memory()
        used_gb = mem.used / (1024**3)
        total_gb = mem.total / (1024**3)
        return {"percent": mem.percent, "details": f"{used_gb:.2f} GB / {total_gb:.2f} GB"}

    def get_gpu_info(self):
        """Mide info de GPU. Retorna un diccionario completo."""
        # Inicialización/Limpieza ya manejada en __init__ y atexit.
        if not HAS_NVML:
             return {"gpu_percent": 0, "details": "N/A", "vram_percent": 0, "vram_details": "N/A"}

        try:
            # Lógica de medición (se asume que nvmlInit ya se ejecutó)
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(handle)
            if isinstance(name, bytes): # pynvml antiguo devuelve bytes
                name = name.decode('utf-8')
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            util = pynvml.nvmlDeviceGetUtilizationRates(handle)
            temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
            
            # Calcular porcentaje y detalles de VRAM
            total_mb = mem_info.total / (1024 * 1024)
            used_mb = mem_info.used / (1024 * 1024)
            vram_percent = (used_mb / total_mb) * 100 if total_mb > 0 else 0
            
            return {
                "gpu_percent": util.gpu, 
                "details": f"{name} | {temp}°C", 
                "vram_percent": vram_percent, 
                "vram_details": f"{used_mb:.0f} MB / {total_mb:.0f} MB"
            }

        except pynvml.NVMLError as e:
            print(f"Advertencia GPU (pynvml): {e}")
            return {"gpu_percent": 0, "details": "Error NVML", "vram_percent": 0, "vram_details": "---"}
        except Exception as e:
             # Fallback de WMI/Otros errores si pynvml falla por otras razones
            print(f"Advertencia GPU (General): {e}")
            return {"gpu_percent": 0, "details": "Error del sistema", "vram_percent": 0, "vram_details": "---"}


    # ===============================================
    # CONTROLADOR Y VISTA (El Orquestador)
    # ===============================================

    def _determine_color(self, value):
        """Determina el color de acento basado en umbrales sutiles."""
        if value < 50:
            return "#4CAF50" # Teal / Verde suave (Normal)
        elif value < 85:
            return "#FFC107" # Amarillo/Ámbar (Advertencia)
        else:
            return "#EF5350" # Rojo apagado (Crítico)

    def update_monitor(self): # <-- ¡Asegúrate del dos puntos aquí!
        """Función que orquesta el ciclo: 1. Recolecta datos -> 2. Actualiza widgets -> 3. Programa siguiente."""
        try:
            # PASO 1: Obtener todos los datos del modelo en un solo ciclo (Llamando a los sensores)
            data = {
                'cpu': self.get_cpu_usage(),
                'ram': self.get_memory_usage(),
                'gpu': self.get_gpu_info()
            }

            # PASO 2: Actualizar la Vista con los datos (Pasando el diccionario completo)
            self._update_ui_elements(data)
            self._update_tray(data)

        except Exception as e:
            print(f"Error al actualizar monitor: {e}")

        self._process_tray_actions()
        if self._closing:
            return

        # ¡ESTA ES LA LÍNEA CRÍTICA! Debe ser la ÚLTIMA instrucción del método, bien indentada.
        # Programa el siguiente ciclo de actualización en 1000ms (1 segundo).
        self.after(1000, self.update_monitor)

    def _update_ui_elements(self, data):
        """Actualiza los widgets con los datos recibidos."""

        # --- CPU ---
        cpu_data = data['cpu']
        self.info_widgets['cpu']['label'].configure(text=f"{cpu_data['percent']:.1f}% ({cpu_data['cores']} Núcleos)")
        self.info_widgets['cpu']['bar'].set(cpu_data['percent'] / 100)
        color = self._determine_color(cpu_data['percent'])
        self.info_widgets['cpu']['bar'].configure(progress_color=color)

        # --- RAM ---
        ram_data = data['ram']
        self.info_widgets['ram']['label'].configure(text=f"{ram_data['details']}")
        self.info_widgets['ram']['bar'].set(float(ram_data['percent']) / 100)
        color = self._determine_color(int(ram_data['percent']))
        self.info_widgets['ram']['bar'].configure(progress_color=color)

        # --- GPU (Core) ---
        gpu_data = data['gpu']
        gpu_percent = gpu_data['gpu_percent']
        self.info_widgets['gpu']['label'].configure(text=f"{gpu_data['details']}")
        self.info_widgets['gpu']['bar'].set(gpu_percent / 100)
        color = self._determine_color(gpu_percent)
        self.info_widgets['gpu']['bar'].configure(progress_color=color)

        # --- VRAM (Diferenciación de elementos) ---
        vram_data = data['gpu'] # Usamos la misma fuente, pero datos específicos
        vram_percent = vram_data['vram_percent']
        
        self.info_widgets['vram']['label'].configure(text=f"{vram_data['vram_details']}")
        self.info_widgets['vram']['bar'].set(vram_percent / 100)
        color = self._determine_color(int(vram_percent))
        self.info_widgets['vram']['bar'].configure(progress_color=color)

    def _on_closing(self):
        """Maneja el evento de cierre, asegurando la limpieza de recursos."""
        # El atexit ya maneja el shutdown de pynvml, pero es buena práctica llamarlo explícitamente.
        self._closing = True
        if self.tray_icon is not None:
            self.tray_icon.stop()
            self.tray_icon = None
        self._cleanup_gpu_resources() # Idempotente: atexit no volverá a cerrar NVML
        self.destroy()


if __name__ == "__main__":
    # Es buena práctica usar la variable de entorno del sistema (ej. Inter) o dejar que ctk maneje una fuente moderna.
    app = SystemMonitorApp()
    app.mainloop()

