import tkinter as tk
from tkinter import ttk
import psutil
import time
import wmi # Importamos la librería de hardware

# ===============================================
# FUNCIONES DE MEDICIÓN
# ===============================================

def get_cpu_usage():
    """Mide el uso de CPU en porcentaje."""
    # El intervalo es importante para que la lectura sea precisa (0.1 segundos)
    return psutil.cpu_percent(interval=0.1) 

def get_memory_usage():
    """Mide y devuelve el uso total de memoria RAM (en GB)."""
    mem = psutil.virtual_memory()
    total_gb = mem.total / (1024**3)
    used_gb = mem.used / (1024**3)
    percent = mem.percent
    return f"{percent:.1f}% ({used_gb:.2f} GB de {total_gb:.2f} GB)"

def get_gpu_info():
    """Mide el nombre y driver de la GPU utilizando WMI (Windows Management Instrumentation)."""
    try:
        # Conectarse a la gestión de hardware de Windows
        c = wmi.WMI() 
        
        # Consultar la clase que funciona en Windows para controladores de video
        video_controllers = c.Win32_VideoController()
        
        if video_controllers:
            # Tomamos el primer resultado encontrado (el más relevante)
            first_gpu = video_controllers[0] 
            name = first_gpu.Name
            driver = getattr(first_gpu, 'DriverVersion', 'N/A') # Usar getattr para evitar fallos si el campo no existe

            return f"✅ {name} | Driver: {driver}"
        else:
            return "⚠️ No se encontró controlador de video mediante WMI."

    except wmi.x_wmi as e:
        # Captura errores específicos de la librería wmi (ej: permisos o hardware ausente)
        print(f"\n[ERROR WMI]: Falló obtener información de GPU. Asegúrate de ejecutar como Administrador. Detalle: {e}")
        return "❌ Error al acceder a la API del sistema. Ejecutar como Admin."
    except Exception as e:
         # Otros errores generales
        return f"❌ Error desconocido en GPU: {type(e).__name__}"

# ===============================================
# GUI DE TKINTER
# ===============================================

class SystemMonitorApp:
    def __init__(self, master):
        self.master = master
        master.title("💻 Monitor de Sistema Avanzado")
        
        style = ttk.Style()
        style.configure("TLabel", font=("Arial", 12))
        
        main_frame = ttk.Frame(master, padding="30")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

        # --- Widgets de Monitoreo ---
        ttk.Label(main_frame, text="🧠 Procesador (CPU):").grid(row=0, column=0, pady=10, padx=10, sticky=tk.W)
        self.cpu_label = ttk.Label(main_frame, text="Iniciando...", foreground="#007bff", font=("Arial", 12, "bold"))
        self.cpu_label.grid(row=0, column=1, pady=10, padx=10, sticky=tk.E)

        ttk.Label(main_frame, text="💾 Memoria RAM:").grid(row=1, column=0, pady=10, padx=10, sticky=tk.W)
        self.ram_label = ttk.Label(main_frame, text="Iniciando...", foreground="#28a745", font=("Arial", 12, "bold"))
        self.ram_label.grid(row=1, column=1, pady=10, padx=10, sticky=tk.E)

        ttk.Label(main_frame, text="🚀 Uso de GPU:").grid(row=2, column=0, pady=10, padx=10, sticky=tk.W)
        self.gpu_label = ttk.Label(main_frame, text="Iniciando...", foreground="#ffc107", font=("Arial", 12, "bold"))
        self.gpu_label.grid(row=2, column=1, pady=10, padx=10, sticky=tk.E)

        # Configurar el ancho de las columnas
        main_frame.columnconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)

        # Iniciar la actualización periódica (cada 1 segundo)
        self.update_monitor()


    def update_monitor(self):
        """Función principal que se ejecuta en un loop para actualizar los datos."""
        try:
            # 1. Actualizar CPU
            cpu = get_cpu_usage()
            self.cpu_label.config(text=f"{cpu:.1f}%")

            # 2. Actualizar RAM
            ram = get_memory_usage()
            self.ram_label.config(text=ram)

            # 3. Actualizar GPU
            gpu = get_gpu_info()
            self.gpu_label.config(text=gpu)

        except Exception as e:
            print(f"Error crítico al actualizar el monitor: {e}")
        
        # Llama a esta función de nuevo en 1000 milisegundos (1 segundo)
        self.master.after(1000, self.update_monitor)

if __name__ == "__main__":
    root = tk.Tk()
    app = SystemMonitorApp(root)
    root.mainloop()
